"""Administer offline PTC certificate authorities and provision credentials."""

import argparse
import getpass
import json
import sqlite3
import warnings
from pathlib import Path
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm

from tools import pki_lifecycle
from tools import pki_profiles as profiles
from tools import pki_store as pki


def secret(label, confirm=False):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = pki.password_bytes(getpass.getpass(f"{label}: ").encode())
        if confirm:
            profiles.require(
                password == getpass.getpass("Confirm password: ").encode(), "Passwords do not match"
            )
        return password


def csr_from(path):
    return x509.load_pem_x509_csr(path.read_bytes())


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Initialize a separate trust inventory")
    init.add_argument("store", type=Path)
    init.add_argument("environment", choices=("development", "production"))
    init.add_argument("--authorize-production", action="store_true")
    create = commands.add_parser("create-ca", help="Create one CA and external encrypted key")
    create.add_argument("store", type=Path)
    create.add_argument("role", choices=("root", "server-ca", "client-ca"))
    create.add_argument("custody", type=Path)
    create.add_argument("--root-key", type=Path)
    create.add_argument("--authorize-production", action="store_true")
    create.add_argument("--days", type=int)

    for command in ("issue-server", "issue-client", "sign-csr"):
        issue = commands.add_parser(command)
        issue.add_argument("store", type=Path)
        issue.add_argument("issuer_key", type=Path)
        issue.add_argument("output", type=Path)
        issue.add_argument("--approve", action="store_true", required=True)
        issue.add_argument("--days", type=int)
        if command == "issue-server":
            issue.add_argument("--san", action="append", required=True)
        else:
            identity = issue.add_mutually_exclusive_group(required=True)
            identity.add_argument("--principal")
            identity.add_argument("--new-principal", action="store_true")
            issue.add_argument("--identity-class", choices=profiles.CLASSES, required=True)
            if command == "sign-csr":
                issue.add_argument("csr", type=Path)
                issue.add_argument("--csr-sha256", required=True)

    csr = commands.add_parser("create-csr")
    csr.add_argument("output", type=Path)
    commands.add_parser("inspect-csr").add_argument("csr", type=Path)
    commands.add_parser("inspect-cert").add_argument("certificate", type=Path)
    commands.add_parser("inventory").add_argument("store", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("store", type=Path)
    verify.add_argument("certificate", type=Path)
    verify.add_argument("purpose", choices=tuple(profiles.PURPOSE))
    verify.add_argument("--name")
    export = commands.add_parser("export-client")
    export.add_argument("store", type=Path)
    export.add_argument("certificate", type=Path)
    export.add_argument("private_key", type=Path)
    export.add_argument("output", type=Path, help="New directory for the credential package")
    check = commands.add_parser("check-package")
    check.add_argument("store", type=Path)
    check.add_argument("package", type=Path)
    prepare = commands.add_parser("prepare-client", help="Convert a trusted PKCS#12 to runtime PEM")
    prepare.add_argument("store", type=Path)
    prepare.add_argument("package", type=Path)
    prepare.add_argument("output", type=Path)
    import_root = commands.add_parser("import-root", help="Stage an approved public root")
    import_root.add_argument("store", type=Path)
    import_root.add_argument("certificate", type=Path)
    import_root.add_argument("--sha256", required=True)
    import_root.add_argument("--approve", action="store_true", required=True)
    expiration = commands.add_parser("expiring")
    expiration.add_argument("store", type=Path)
    expiration.add_argument("--days", type=int, default=30)
    commands.add_parser("inspect-crl").add_argument("crl", type=Path)
    for command in ("renew", "retire", "revoke", "publish-crl"):
        op = commands.add_parser(command)
        op.add_argument("store", type=Path)
        op.add_argument("role", choices=("server", "client"))
        op.add_argument("--approve", action="store_true", required=True)
        if command != "publish-crl":
            op.add_argument("certificate", type=Path)
        if command in ("renew", "publish-crl"):
            op.add_argument("issuer_key", type=Path)
            op.add_argument("output", type=Path)
        if command == "renew":
            op.add_argument("--approve-overlap", action="store_true", required=True)
            op.add_argument("--overlap-seconds", type=int, required=True)
            op.add_argument("--days", type=int)
        elif command == "revoke":
            op.add_argument("--reason", required=True, choices=tuple(pki_lifecycle.REASONS))
        elif command == "publish-crl":
            op.add_argument("--seconds", type=int, default=86400)
    return cli


def run(args):
    command = args.command
    if command == "init":
        return pki.Store.initialize(
            args.store, args.environment, args.authorize_production
        ).inventory()
    if command == "create-csr":
        pki.create_csr(args.output, secret("New private key password", confirm=True))
        return {"status": "CSR created"}
    if command == "inspect-csr":
        csr = csr_from(args.csr)
        profiles.verify_csr(csr)
        return {
            "subject": csr.subject.rfc4514_string(),
            "sha256": pki.csr_fingerprint(csr),
            "proof_of_possession": "verified",
            "requested_extensions": [],
        }
    if command == "inspect-cert":
        return pki.summary(pki.certificate(args.certificate))

    if command == "inspect-crl":
        return pki_lifecycle.crl_summary(x509.load_pem_x509_crl(args.crl.read_bytes()))

    store = pki.Store(args.store)
    if command == "import-root":
        cert = pki.certificate(args.certificate)
        profiles.require(pki.fingerprint(cert) == args.sha256, "Root fingerprint mismatch")
        profiles.check_certificate(cert, cert, store.environment, "root")
        pki.write(store.path / "root.pem", cert.public_bytes(pki.PEM))
        return pki.summary(cert)
    if command == "expiring":
        return pki_lifecycle.upcoming(store, args.days)
    if command == "publish-crl":
        return pki_lifecycle.publish(
            store,
            args.role,
            args.issuer_key,
            secret("Issuing CA key password"),
            args.output,
            args.seconds,
        )
    if command in ("retire", "revoke"):
        reason = "cessation_of_operation" if command == "retire" else args.reason
        pki_lifecycle.revoke(
            store,
            pki.certificate(args.certificate),
            args.role,
            pki_lifecycle.REASONS[reason],
            retired=command == "retire",
        )
        return {"status": "permanently revoked; publish the complete CRL"}
    if command == "renew":
        return pki.summary(
            pki_lifecycle.renew(
                store,
                pki.certificate(args.certificate),
                args.role,
                args.output,
                args.issuer_key,
                secret("Issuing CA key password"),
                key_password=secret("New leaf key password", True),
                package_password=secret("New package password", True)
                if args.role == "client"
                else None,
                days=args.days,
                overlap_seconds=args.overlap_seconds,
            )
        )
    if command == "inventory":
        return store.inventory()
    if command == "create-ca":
        profiles.require(
            bool(args.root_key) == (args.role != "root"),
            "Specify --root-key only for an issuing CA",
        )
        profiles.require(
            store.environment != "production" or args.authorize_production,
            "Explicit production CA creation authorization is required",
        )
        return pki.summary(
            store.create_authority(
                args.role,
                args.custody,
                secret("New CA key password", confirm=True),
                root_key=args.root_key,
                root_password=secret("Offline root key password") if args.root_key else None,
                days=args.days,
                authorize_production=args.authorize_production,
            )
        )
    if command == "verify":
        cert = pki.certificate(args.certificate)
        store.verify(cert, args.purpose, args.name)
        return pki.summary(cert)
    if command == "check-package":
        return pki.summary(
            store.import_check(args.package.read_bytes(), secret("Package password"))
        )
    if command == "prepare-client":
        key, cert, issuer = store.read_package(
            args.package.read_bytes(),
            secret("Package password"),
        )
        password = secret("New PEM key password", confirm=True)
        with pki.output_directory(args.output) as folder:
            pki.write(
                folder / "leaf-chain.pem", cert.public_bytes(pki.PEM) + issuer.public_bytes(pki.PEM)
            )
            pki.write(folder / "private.key", pki.key_bytes(key, password))
        return pki.summary(cert)
    if command == "export-client":
        key = pki.read_key(args.private_key, secret("Leaf key password"))
        data = store.export(
            pki.certificate(args.certificate), key, secret("New package password", confirm=True)
        )
        with pki.output_directory(args.output) as folder:
            pki.write(folder / "credential.p12", data)
        return {"status": "Package exported"}

    server = command == "issue-server"
    csr = csr_from(args.csr) if command == "sign-csr" else None
    if csr is not None:
        profiles.verify_csr(csr)
        profiles.require(
            pki.csr_fingerprint(csr) == args.csr_sha256,
            "CSR fingerprint differs from the approved fingerprint",
        )
    cert = store.issue(
        "server" if server else "client",
        args.output,
        args.issuer_key,
        secret("Issuing CA key password"),
        approved=args.approve,
        endpoints=args.san if server else (),
        principal_id=None if server else (str(uuid4()) if args.new_principal else args.principal),
        identity_class=None if server else args.identity_class,
        csr=csr,
        days=args.days,
        key_password=None if csr is not None else secret("New leaf key password", confirm=True),
        package_password=None
        if server or csr is not None
        else secret("New package password", confirm=True),
    )
    return pki.summary(cert)


def main(argv=None):
    cli = parser()
    try:
        result = run(cli.parse_args(argv))
    except (
        ValueError,
        OSError,
        EOFError,
        TypeError,
        sqlite3.Error,
        getpass.GetPassWarning,
        InvalidSignature,
        UnsupportedAlgorithm,
        x509.ExtensionNotFound,
        x509.DuplicateExtension,
        x509.InvalidVersion,
    ) as error:
        cli.exit(1, f"PKI operation failed: {error or type(error).__name__}\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

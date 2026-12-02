"""Provision PTC principals and controller assignments on a trusted admin host."""

import argparse
import json
import sqlite3
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature

from distributed.access import ROLES, AccessStore, Denied
from distributed.tls import Credential, RuntimeTLS
from tools import pki_profiles as profiles
from tools import pki_store as pki


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("store", type=Path)
    cli.add_argument("environment", choices=("development", "production"))
    cli.add_argument("--approve-production", action="store_true")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("bootstrap").add_argument("--world", default="tango_charlie")
    provision = commands.add_parser("provision")
    provision.add_argument("alias")
    provision.add_argument("identity_class", choices=tuple(ROLES))
    provision.add_argument("role")
    provision.add_argument("--world")
    provision.add_argument("--principal")
    for command in ("assign", "remove", "suspend", "enable"):
        operation = commands.add_parser(command)
        operation.add_argument("principal")
        if command == "assign":
            operation.add_argument("character")
    bind = commands.add_parser("bind")
    bind.add_argument("trust_store", type=Path)
    bind.add_argument("certificate", type=Path)
    commands.add_parser("events")
    for command in ("grant-world", "remove-world"):
        op = commands.add_parser(command)
        op.add_argument("principal")
        op.add_argument("world")
    for command in ("suspend-credential", "retire-credential"):
        commands.add_parser(command).add_argument("fingerprint")
    reactivate = commands.add_parser("reactivate-credential")
    reactivate.add_argument("certificate", type=Path)
    reactivate.add_argument("tls_config", type=Path)
    commands.add_parser("revoke-grant").add_argument("grant")
    return cli


def run(args):
    if args.command == "init":
        AccessStore.initialize(
            args.store, args.environment, approve_production=args.approve_production
        )
        return {"environment": args.environment}
    access = AccessStore(args.store, args.environment, approve_production=args.approve_production)
    if args.command == "bootstrap":
        return access.bootstrap(args.world)
    if args.command == "provision":
        return {
            "principal": access.provision(
                args.alias, args.identity_class, args.role, args.world, principal=args.principal
            )
        }
    if args.command == "bind":
        trust = pki.Store(args.trust_store)
        if trust.environment != access.environment:
            raise Denied("credential_environment_mismatch")
        cert = pki.certificate(args.certificate)
        issuer, _ = trust.verify(cert, "client")
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        principal = san[0].value.removeprefix(profiles.PRINCIPAL_URI)
        access.bind(
            principal, pki.fingerprint(cert), pki.fingerprint(issuer), environment=trust.environment
        )
        return {"principal": principal, "fingerprint": pki.fingerprint(cert)}
    if args.command == "assign":
        access.assign(args.principal, args.character)
    elif args.command == "remove":
        access.remove(args.principal)
    elif args.command in ("suspend", "enable"):
        access.set_enabled(args.principal, args.command == "enable")
    elif args.command in ("grant-world", "remove-world"):
        access.change_world(args.principal, args.world, allowed=args.command == "grant-world")
    elif args.command in ("suspend-credential", "retire-credential"):
        status = "suspended" if args.command == "suspend-credential" else "retired"
        access.change_credential(args.fingerprint, status)
    elif args.command == "reactivate-credential":
        access.admin()
        tls = RuntimeTLS.load(args.tls_config, server=True)
        if tls.environment != access.environment:
            raise Denied("credential_environment_mismatch")
        cert = pki.certificate(args.certificate)
        cert.verify_directly_issued_by(tls.lifecycle.issuer)
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        checked = Credential(
            pki.fingerprint(cert),
            tls.issuer,
            tls.issuer_fingerprint,
            san[0].value.removeprefix(profiles.PRINCIPAL_URI),
            cert.serial_number,
            cert.not_valid_before_utc,
            cert.not_valid_after_utc,
        )
        tls.lifecycle.check(checked)
        access.change_credential(checked.fingerprint, "active", checked=checked)
    elif args.command == "revoke-grant":
        access.revoke_grant(args.grant)
    elif args.command == "events":
        return access.events()
    return {"status": "ok"}


def main():
    cli = parser()
    try:
        print(json.dumps(run(cli.parse_args()), indent=2))
    except (ValueError, OSError, sqlite3.Error, InvalidSignature, x509.ExtensionNotFound) as error:
        cli.exit(1, f"Identity operation failed: {error or type(error).__name__}\n")


if __name__ == "__main__":
    main()

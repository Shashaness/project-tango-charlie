"""Provision one launch's loopback-only TLS identity pair."""

import argparse
import json
import secrets
from pathlib import Path
from uuid import uuid4

from cryptography import x509

from distributed.access import AccessStore
from tools import pki_profiles as profiles
from tools import pki_store as pki
from tools.pki_lifecycle import build_crl


def provision(directory, characters=("CHAR-000",)):
    directory = pki.external(directory)
    pki.private_directory(directory)
    environment = "local"
    root_key = pki.new_key()
    root = profiles.build_certificate(
        environment,
        "root",
        root_key.public_key(),
        root_key,
        None,
        x509.random_serial_number(),
        days=1,
    )
    issuers = {}
    for role in ("server", "client"):
        key = pki.new_key()
        issuer = profiles.build_certificate(
            environment,
            f"{role}-ca",
            key.public_key(),
            root_key,
            root,
            x509.random_serial_number(),
            days=1,
        )
        issuers[role] = key, issuer
    access = AccessStore.initialize(directory / "identity.sqlite3", environment)
    entries = [("server", "server", None)]
    entries.extend(
        (("client" if index == 1 else f"client-{index}"), "client", code)
        for index, code in enumerate(characters, start=1)
    )
    for name, role, character in entries:
        signer, issuer = issuers[role]
        output = directory / name
        with pki.output_directory(output) as folder:
            key = pki.new_key()
            password = secrets.token_urlsafe(32).encode("ascii")
            principal = str(uuid4())
            names = (
                [profiles.endpoint("127.0.0.1")]
                if role == "server"
                else [x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + principal)]
            )
            leaf = profiles.build_certificate(
                environment,
                role,
                key.public_key(),
                signer,
                issuer,
                x509.random_serial_number(),
                names,
                days=1,
            )
            peer_key, peer = issuers["client" if role == "server" else "server"]
            pki.write(
                folder / "leaf-chain.pem", leaf.public_bytes(pki.PEM) + issuer.public_bytes(pki.PEM)
            )
            pki.write(folder / "peer-issuer.pem", peer.public_bytes(pki.PEM))
            pki.write(folder / "peer-crl.pem", build_crl(peer, peer_key, 1).public_bytes(pki.PEM))
            pki.write(folder / "private.key", pki.key_bytes(key, password))
            pki.write(folder / "password", password)
            config = {
                "environment": environment,
                "certificate_chain": "leaf-chain.pem",
                "private_key": "private.key",
                "password_file": "password",
                "peer_issuer": "peer-issuer.pem",
                "peer_issuer_sha256": pki.fingerprint(peer),
                "peer_crl": "peer-crl.pem",
                "crl_checkpoint": "crl-checkpoint.sqlite3",
            }
            if role == "client":
                kind = access.characters[character].kind if character else "service"
                role_name = {"human": "player", "ai": "ai_actor", "service": "observer"}[kind]
                access.provision(
                    name,
                    kind,
                    role_name,
                    "tango_charlie",
                    principal=principal,
                    character=character,
                )
                access.bind(
                    principal,
                    pki.fingerprint(leaf),
                    pki.fingerprint(issuer),
                    environment=environment,
                )
                config["server_name"] = "127.0.0.1"
            pki.write(folder / "tls.json", json.dumps(config).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--character", action="append", help="Character code, repeat for each client"
    )
    args = parser.parse_args()
    try:
        provision(args.directory, tuple(args.character or ("CHAR-000",)))
    except (OSError, ValueError):
        parser.exit(1, "Could not provision temporary local TLS credentials.\n")


if __name__ == "__main__":
    main()

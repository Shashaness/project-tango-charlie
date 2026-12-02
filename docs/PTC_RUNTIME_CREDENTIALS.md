# PTC runtime credentials

Game networking requires Python 3.13 or newer on a supported POSIX host, with TLS 1.3 and the verified-chain SSL API. Both game peers use standard-library SSL and asyncio and need `cryptography==50.0.2` for X.509 inspection. A minimal headless environment requires only the TLS package manifest. The normal graphical and developer requirement files include it. Local provisioning can run in the separate PKI administration environment.

```sh
python3.13 -m venv "$HOME/.ptc-headless-venv"
"$HOME/.ptc-headless-venv/bin/python" -m pip install -r requirements-tls.txt
```

The headless server requires site packages for certificate inspection. It does not load the PTC issuance utility, CA custody code, or graphics dependencies.

## Configuration

Pass `--tls-config PATH` to the dedicated server and graphical client. The file is JSON. Relative paths are interpreted from the configuration file's directory. Store it with its credential files outside the checkout in an owner-only directory. Example client configuration:

```json
{
  "environment": "development",
  "certificate_chain": "leaf-chain.pem",
  "private_key": "private.key",
  "password_file": "key-password",
  "peer_issuer": "server-ca.pem",
  "peer_issuer_sha256": "REPLACE_WITH_THE_APPROVED_64_CHARACTER_LOWERCASE_SHA256",
  "peer_crl": "server-issuer-crl.pem",
  "crl_checkpoint": "server-crl-checkpoint.sqlite3",
  "server_name": "ptc-dev.example.test"
}
```

On a server, omit `server_name` and use the approved client issuing CA and its fingerprint for `peer_issuer` and `peer_issuer_sha256`. The client server name is the expected DNS or IP SAN identity. The CLI host is the network address to dial and may differ from that identity. Common Name fallback is disabled.

| Field | Contract |
|---|---|
| `environment` | `development`, `production`, or `local`. Local credentials are reserved for loopback. Production deployment remains prohibited. |
| `certificate_chain` | PEM containing the local leaf first and its issuing certificate second. |
| `private_key` | Matching PEM private key. PTC supplies encrypted PKCS#8. Python SSL also accepts unencrypted owner-only PEM, used by disposable TLS tests. Use encrypted PKCS#8 for operational game identities. |
| `password_file` | Omit for unencrypted keys. An encrypted key requires a readable owner-only regular file containing the password, optionally followed by a line ending. Provision with the approved secret provider in a private directory or memory-backed mount. The value is read on demand, with no interactive runtime prompt. |
| `peer_issuer` | Exactly one approved issuing CA in PEM. Supply a client issuer to a server and a server issuer to a client. |
| `peer_issuer_sha256` | Lowercase hexadecimal SHA-256 of the issuer certificate's DER encoding. Obtain it over an authenticated administration channel. |
| `peer_crl` | Mandatory PEM CRL from the pinned peer issuer, delivered by the authenticated operational channel. |
| `crl_checkpoint` | Owner-only SQLite path in an owner-only directory. Keep the checkpoint across restarts and protect it against replacement. |
| `crl_refresh_seconds` | Optional string integer from 1 to 60. Defaults to 60. Shorter settings are useful in tests. |
| `server_name` | Client only. Expected DNS or IP SAN identity. |

The runtime uses TLS 1.3 for both minimum and maximum, requires peer certificates, enables strict X.509 validation and uses partial-chain trust anchored at the pinned issuer. It checks that the resulting validated chain is exactly leaf plus that issuer. OpenSSL checks the TLS role's effective certificate purpose. Before exchanging PTC frames, each peer also checks the verified leaf for the exact TLS role EKU, critical end-entity Basic Constraints, critical digital-signature-only Key Usage and allowed SANs. Clients present a canonical PTC UUID v4 URI SAN. Servers present DNS or IP SANs, and OpenSSL verifies the configured endpoint. See the [runtime policy and issuance-only checks](M26_S2_1_CERTIFICATE_POLICY.md) and [CRL enforcement contract](PTC_REVOCATION_POLICY.md).

For M26.S1 PEM output, combine the leaf and issuing chain in that order. Use the existing encrypted leaf key. Independently provision the peer issuer and its fingerprint, and build the runtime configuration. An issuing key or a root key is never part of this bundle.

```sh
umask 077
cat certificate.pem chain.pem > leaf-chain.pem
openssl x509 -in server-ca.pem -noout -fingerprint -sha256
```

Remove the separators and lowercase the displayed fingerprint when comparing it to the separately approved value. An observed fingerprint alone does not establish trust.

## PKCS#12 preparation

Python SSL consumes the PEM runtime format. Operators can verify and convert a PTC client PKCS#12 package using the administration utility:

```sh
/path/to/pki-python -m tools.ptc_pki prepare-client /private/ptc/trust \
  /private/ptc/credential.p12 /private/ptc/runtime-client
```

The store is the approved issuance and verification inventory for the package's client chain. The command validates the package against local trust and prompts for its password and a new PEM key password. It writes a leaf-plus-issuer chain and a re-encrypted private key into a new owner-only directory. The decrypted key is handled in memory. Install the separate peer server issuer and the runtime configuration afterward. Files use exclusive creation. The operator controls deletion and rotation of imported material.

## Launch

```sh
.venv/bin/python server.py --bind 127.0.0.1 --port 7766 \
  --tls-config /private/ptc/server/tls.json --identity-store /private/ptc/identity.sqlite3
.venv/bin/python client.py --host 127.0.0.1 --port 7766 --tls-config /private/ptc/client/tls.json
```

TLS startup errors identify invalid configuration, peer trust or credential loading. If the client reports an endpoint verification error, check the configured DNS or IP SAN and the approved issuer. If the server rejects before PTC startup, check the client certificate, validity, certificate purpose and principal SAN.

Set up the server identity database and bind authorized client certificates before startup. See the [identity bootstrap and provisioning procedure](PTC_CHARACTER_REGISTRY.md).

### Single-player

Install `requirements-pki.txt` in a dedicated administration environment. The launcher selects `PTC_PKI_PYTHON` when set to an absolute interpreter path, then the conventional `~/.ptc-pki-venv/bin/python` if present, then the game interpreter. The first two options keep PKI administration out of the game environment.

```sh
PTC_PKI_PYTHON=/absolute/path/to/admin/python .venv/bin/python main.py --single-player
```

The launcher generates fresh local-only trust per run in an owner-only temporary directory. The short-lived root and issuance keys remain in the provisioning subprocess memory. Encrypted leaf keys, owner-only random password files, and freshly signed local CRLs are written only to the temporary directory. The dedicated server chooses an ephemeral loopback port and the launcher supervises both children. On orderly exit the launcher stops the children and removes the temporary directory. A force-killed launcher can leave local files behind. Remove abandoned `ptc-local-tls-*` directories after verifying that their processes have stopped. Dedicated development and production peers trust different issuers and reject local credentials.

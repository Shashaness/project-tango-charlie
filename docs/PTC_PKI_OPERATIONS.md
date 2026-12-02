# PTC PKI operations

Use the utility on a trusted POSIX administration host. Keep the inventory, custody folders and output folders outside the checkout. Put the offline root custody on separate protected offline storage and make it available only during the root ceremony and issuer creation. Keep issuing custody separate from the game host. Use private administration directories on a trusted local filesystem and restrict operator access to the inventory.

## Setup and disposable development example

From the repository root, use a dedicated admin virtual environment. The CLI prompts on a terminal for passwords, and new secrets require confirmation. Use distinct strong passwords. Examples below contain no password values.

```sh
python3 -m venv "$HOME/.ptc-pki-venv"
"$HOME/.ptc-pki-venv/bin/python" -m pip install -r requirements-pki.txt
ptcpki() { "$HOME/.ptc-pki-venv/bin/python" -m tools.ptc_pki "$@"; }

PTC_DEMO="$(mktemp -d)"
ptcpki init "$PTC_DEMO/trust" development
ptcpki create-ca "$PTC_DEMO/trust" root "$PTC_DEMO/offline-root"
ptcpki create-ca "$PTC_DEMO/trust" server-ca "$PTC_DEMO/server-issuer" \
  --root-key "$PTC_DEMO/offline-root/private.key"
ptcpki create-ca "$PTC_DEMO/trust" client-ca "$PTC_DEMO/client-issuer" \
  --root-key "$PTC_DEMO/offline-root/private.key"
```

Remove root custody from the issuance workstation after the ceremony. The next commands use only the online issuer keys and public trust state.

```sh
ptcpki issue-server "$PTC_DEMO/trust" "$PTC_DEMO/server-issuer/private.key" \
  "$PTC_DEMO/server" --approve --san localhost --san 127.0.0.1
ptcpki verify "$PTC_DEMO/trust" "$PTC_DEMO/server/certificate.pem" server --name localhost

ptcpki issue-client "$PTC_DEMO/trust" "$PTC_DEMO/client-issuer/private.key" \
  "$PTC_DEMO/player" --approve --new-principal --identity-class human
ptcpki check-package "$PTC_DEMO/trust" "$PTC_DEMO/player/credential.p12"

ptcpki create-csr "$PTC_DEMO/request"
ptcpki inspect-csr "$PTC_DEMO/request/request.csr"
```

The client retains `request/private.key`. Transfer only `request.csr` to the administrator. Check the enrollment request and proof of identity via the authorized channel and record the inspected fingerprint and approved UUID or new-principal decision. Set `PTC_APPROVED_CSR_SHA256` to the fingerprint from that approved inspection.

```sh
ptcpki sign-csr "$PTC_DEMO/trust" "$PTC_DEMO/client-issuer/private.key" \
  "$PTC_DEMO/agent" "$PTC_DEMO/request/request.csr" --approve \
  --csr-sha256 "${PTC_APPROVED_CSR_SHA256:?Set the approved fingerprint}" \
  --new-principal --identity-class ai
ptcpki verify "$PTC_DEMO/trust" "$PTC_DEMO/agent/certificate.pem" client
ptcpki inventory "$PTC_DEMO/trust"
```

## Command reference

| Command | Behavior |
|---|---|
| `init STORE development\|production` | Create a new inventory. Production initialization requires `--authorize-production`. |
| `create-ca STORE ROLE CUSTODY` | Create `root`, `server-ca` or `client-ca`. Issuers require `--root-key PATH`. Production CA creation requires `--authorize-production`. Optional `--days` shortens validity. |
| `issue-server STORE ISSUER_KEY OUTPUT --approve --san NAME` | Issue a server certificate and encrypted PKCS#8 leaf key. Repeat `--san` as needed. |
| `issue-client STORE ISSUER_KEY OUTPUT --approve` | Generate a client key, certificate, chain, PKCS#12 and connection profile. Requires `--principal UUID` or `--new-principal`, and `--identity-class human\|ai\|service`. |
| `create-csr OUTPUT` and `inspect-csr CSR` | Generate an encrypted local key and signed CSR, or verify proof of possession and report the fingerprint. |
| `sign-csr STORE ISSUER_KEY OUTPUT CSR --approve --csr-sha256 HEX` | Issue a client certificate after CSR and approval checks. Uses the same principal and class arguments as `issue-client`. All three leaf issuance commands accept `--days`. |
| `inspect-cert CERTIFICATE` and `verify STORE CERTIFICATE server\|client` | Inspect certificate metadata or validate the selected environment, full chain and purpose. For endpoint verification use `--name DNS_OR_IP` with server purpose. |
| `export-client STORE CERTIFICATE PRIVATE_KEY OUTPUT` | Repackage a verified client certificate and matching private key into a protected PKCS#12 file in a new output directory. |
| `check-package STORE PACKAGE` | Validate a package password, leaf/key match, client profile and chain against local trust. Prints certificate metadata and does not extract the key. |
| `inventory STORE` | Report environment, authority metadata and reserved serials. A reservation can exist for a failed issuance. |

The connection profile JSON records the format version, environment, principal, identity class, root fingerprint and relative credential paths. CSR enrollment leaves private-key and package fields empty because the private key stays with the requester. Provision the approved server endpoint and public trust material through the authenticated onboarding channel. The profile carries neither passwords nor runtime authorization.

## Lifecycle, custody and recovery

1. Initialize each environment separately. Create independent CAs under that environment's approved ceremony. Record and independently verify its root fingerprint. Preserve a single authoritative inventory for each trust hierarchy.
2. Authenticate the requester and verify authorized endpoint or principal details before using `--approve`. Record the human approver, identity class, requested scope, credential fingerprint, and for CSR enrollment the inspected CSR fingerprint. The CLI assumes that access to issuer key custody, its password and the explicit approval step is restricted to authorized administrators.
3. Deliver signed certificates and public chains via the approved channel. For central generation, distribute the password-protected package separately from its password through authenticated channels. Authenticate the recipient and deliver the minimum credential files required. Verify trust against the pre-established fingerprint.
4. Track validity in the inventory and operating records. To replace a leaf, issue with a fresh key and the existing approved principal UUID where applicable. Verify the replacement before distributing it. Escalate suspected compromise immediately. Lifecycle enforcement and revocation distribution belong to M26.S4.
5. Back up encrypted CA keys and the inventory to separately controlled storage. Pause issuance while taking a consistent custody and inventory backup. Test restore and verify key/certificate correspondence, serial history, and environment fingerprints before issuing. Preserve issuance records made after the backup and reconcile the authoritative inventory before reopening issuance. If continuity cannot be established, quarantine the issuer and follow an approved trust replacement procedure.

New output directories and files use owner-only permissions. Private key reads require owner-only custody and encryption at rest. Files are created exclusively. If an operation fails, check its inventory reservation and output directory before retrying. An interrupted process can leave partial output or orphaned reservations; quarantine incomplete output and retain serial reservations. The utility assumes trusted custody directories and does not provide an HSM interface, multi-party approval, an enrollment service, automatic CA replacement, or revocation enforcement. Package import validation verifies the credential contents and password through the library. Only packages exported through the utility are covered by its private-key encryption policy.

## Expiration, renewal and CRLs

Use `inspect-cert CERTIFICATE` for validity endpoints and `expiring STORE --days DAYS` for tracked leaf expirations. The report includes expired leaves for investigation. Leaves issued before lifecycle inventory support may require direct inspection from their archived public copies. Their original issuance serial reservations remain available for renewal and revocation operations.

Lifecycle commands use `python -m tools.ptc_pki`:

- `renew STORE ROLE OLD_CERT ISSUER_KEY OUTPUT --approve --approve-overlap --overlap-seconds SECONDS` issues a fresh key and leaf. Server SANs and the approved client UUID are preserved. Add `--days` to shorten the new validity. Renewal records the approved deadline and does not bind the credential in the runtime store. CRL publication permanently retires any leaf whose overlap deadline has elapsed. Schedule a publication at that deadline and retire the old leaf sooner after a successful cutover.
- `retire STORE ROLE CERTIFICATE --approve` permanently records retirement. `revoke STORE ROLE CERTIFICATE --approve --reason key_compromise` records permanent revocation with an X.509 reason.
- `publish-crl STORE ROLE ISSUER_KEY OUTPUT_PEM --approve` commits the signed complete CRL and its sequence number, then atomically writes the current list into a protected output directory. Defaults to 24 hours. Use `--seconds` to shorten it in a test.
- `inspect-crl CRL_PEM` prints issuer, number, dates and revoked entries. Runtime validates the signature and policy when accepting the list.

`ROLE` is `server` or `client`. Each branch publishes to its own distribution path. Monitor publication and issue a new list after any permanent status change. See the [revocation policy](PTC_REVOCATION_POLICY.md) and [issuer recovery](PTC_ISSUER_RECOVERY.md).

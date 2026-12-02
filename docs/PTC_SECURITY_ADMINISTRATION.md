# PTC security administration

Use a trusted OS administrator and an owner-only, environment-specific database directory outside the checkout. The identity utility is a local administrative interface. The gameplay protocol carries no administration commands.

## Identity operations

Run `python -m tools.ptc_identity STORE ENV COMMAND`. The CLI accepts a production approval flag before the subcommand. All production mutations require it. Keep development, production and disposable launcher stores separate.

| Command | Effect |
|---|---|
| `init`, `bootstrap [--world WORLD]`, `provision ALIAS CLASS ROLE` | Initialize a store, explicitly provision canonical development assignments, or provision one principal. Bootstrap skips prior explicit withdrawals. |
| `bind TRUST_STORE CERTIFICATE` | Verify the client leaf and issuer against approved PKI and explicitly bind its fingerprint to the existing principal. An existing terminal retirement is preserved. |
| `grant-world PRINCIPAL WORLD`, `remove-world PRINCIPAL WORLD` | Restore or remove a world's access explicitly. |
| `assign PRINCIPAL CHARACTER_CODE`, `remove PRINCIPAL` | Restore or remove controller assignment while keeping the authored character intact. |
| `suspend PRINCIPAL`, `enable PRINCIPAL` | Change principal state independently of credential state. |
| `suspend-credential FINGERPRINT`, `retire-credential FINGERPRINT` | Block the credential independently. Retirement is terminal. |
| `reactivate-credential CERTIFICATE SERVER_TLS_CONFIG` | Use the controlled live server TLS config and its protected checkpoint. Verify certificate validity, issuer, CRL status and binding. A revoked, expired or retired certificate cannot be reactivated. |
| `revoke-grant GRANT_ID` | Invalidate a presently recorded simulation grant and terminate its session at the next check. Find its ID in the accounting event. This is distinct from removing an assignment. |
| `events` | Inspect structured attributed records. |

Store schema v1 upgrades in place transactionally when opened. Take a consistent backup before cutover. The upgrade cannot reconstruct past world or character withdrawals from versions that did not persist a withdrawal marker. Review any prior removals explicitly before rerunning development bootstrap.

## Rotation and incident response

For normal client rotation, obtain a new leaf with a fresh key and the same approved UUID, explicitly bind it, and test the new connection. Schedule CRL publication by the approved overlap deadline. Retire the old local credential and initiate PKI retirement as soon as cutover succeeds. For a suspected compromise, suspend locally immediately, permanently revoke at the issuer, publish the new CRL, and verify session and grant termination. Restoring principal access never restores a retired certificate or an independently removed world or character permission.

Use the [PKI operations guide](PTC_PKI_OPERATIONS.md) for issuer work and the [revocation policy](PTC_REVOCATION_POLICY.md) for publication and refresh deadlines. Export accounting records only to an approved destination. Protect IDs and metadata alongside the database. Principal and character identifiers are durable, and certificate and session evidence is separately attributable.

# PTC revocation policy

Both game peers require a current, complete X.509 CRL from their explicitly pinned peer issuer. The dedicated server consumes the client issuer's CRL, and the client consumes the server issuer's CRL. Development, production and local launcher trust remain independent.

## Publication and distribution

- An authorized operator permanently revokes or retires the affected leaf in its issuing inventory. The inventory stores the issuer fingerprint, serial, leaf fingerprint, revocation time, and X.509 reason. Retirement uses `cessation_of_operation`. Neither operation removes the serial from later complete lists.
- Publish an empty list for a new issuer before deploying it. Generate and publish a replacement promptly after revocation. Schedule periodic republication well before `nextUpdate`, even when there are no new revocations.
- Transfer the signed PEM CRL over the approved authenticated administrative channel, such as an authenticated configuration delivery service or a controlled local transfer. Authenticate the publisher and target, enforce role and environment-specific routing and file ownership, stage the file in the target directory, and atomically replace the configured source. Peer traffic has no ability to specify the source, issuer or checkpoint.
- Issuance and runtime key custody are separate. The host receives public issuer and revocation material and its own leaf private key.

Each CRL includes the direct issuer name, its authority key identifier, an increasing CRL number, signed validity bounds and revoked serials with timestamps and reasons. Validity is at most 24 hours and is bounded by issuer expiry. Runtime rejects invalid signatures, unexpected issuers, unsupported CRL shapes, future and stale windows, number rollback, conflicting signatures at the same number, and removal of previously accepted permanent revocations.

The runtime writes the accepted CRL and time watermark to a protected SQLite checkpoint before using it. A missing or malformed replacement does not overwrite that state. A valid cached CRL stays usable only through its original signed deadline. Once that deadline passes, admission and active use fail closed. Preserve the checkpoint across restarts and upgrades. Restoring it from an old backup can undo rollback evidence and requires an independently verified current list and a controlled recovery decision.

## Enforcement and scope

The runtime rechecks admission, character/grant policy and certificate time on active traffic and on a half-second idle poll. It refreshes the CRL from its configured file every 60 seconds by default. A shorter interval is available for testing. On character withdrawal, the current implementation closes the whole affected session and destroys its transient pilot. Registry cleanup advances affected shared authority-group epochs. A replacement pilot is assigned a new object and grant identity. The permanent character record survives.

Use trustworthy UTC and monitor the host's clock. The runtime rejects backward movement below its highest observed whole-second time and persists a watermark for restart checks. Quarantine a host with a suspected time jump. Correct time through the approved clock service and preserve the checkpoint. Large forward jumps can cause expiry and an outage. Limit access to clock and checkpoint administration.

Publication latency starts with recording the revocation and ends when the issuer signs and publishes. Distribution latency ends when the consumer's configured file is atomically replaced. Refresh latency ends when the peer accepts the new list. Enforcement latency ends when the connection and any active grant are invalidated. The 65-second target starts at file availability, so it excludes publication and delivery. M26.S5 and M26.S7 must qualify production scheduling, load, audit retention and failure monitoring.

The pinned partial-chain trust boundary requires an explicit response to issuer or root compromise. See [issuer recovery](PTC_ISSUER_RECOVERY.md).

M26.S5 keeps signed refresh and local authorization checks on the live path and tests them alongside bounded ordinary replication. See the [S5 measurements](M26_S5_PROTOCOL_HARDENING.md). Target-host qualification and failure exercises remain open.

# M26.S2 — TLS 1.3 mutual authentication

Engineering accepted M26.S1 for development and authorized M26.S2. The initial checkpoint was `main` at `a6c82d542896c3ad4146ae45acd53790c0f044b8`, matching the local tracking ref. Accepted M26.S0 and M26.S1 files and the existing `.gitignore` changes were present in the working tree. They were preserved, with additive operational changes for M26.S2. M26.3.1 remains suspended and public deployment remains prohibited.

The dedicated listener, graphical client worker and supervised single-player processes require TLS 1.3 mTLS. Protocol v2, the compatibility exchange, replication and simulation grants are preserved. The original M26.S2 headless server ran without site packages. M26.S2.1 adds X.509 inspection and changes that deployment contract. The [runtime credential contract](PTC_RUNTIME_CREDENTIALS.md) documents configuration and operations.

## Verification boundary

1. The server and client use separate TLS contexts, each with one explicitly configured PTC peer issuer. The trust file and independently configured SHA-256 fingerprint identify the issuer. The OpenSSL strict and partial-chain flags use it as the trust anchor, with no operating-system roots or common-root fallback. TLS session tickets are disabled on the listener.
2. OpenSSL verifies the chain, peer key possession, validity and effective TLS certificate purpose. The client verifies the expected DNS or IP SAN with Common Name fallback disabled. Each side checks the verified chain again for exactly two certificates and the intended issuing fingerprint before reading or sending PTC frames.
3. The server validates the client's sole SAN as a canonical `urn:ptc:principal:<uuid-v4>` URI before reading `hello`. A peer carries the verified leaf fingerprint, issuer identity and issuer fingerprint, and principal UUID. Server logs link verified credentials to admitted sessions without logging keys or passwords. A transport certificate establishes a credential identity, and existing gameplay grants remain scoped to the session. Persistent principal resolution and authorization are M26.S3.
4. The handshake deadline is five seconds on the listener and no greater than five seconds on the client. TLS shutdown has a one-second deadline. Existing frame and application timeouts still apply. Connection failures before the asyncio stream callback reach the TLS layer without app-level logging or unverified identity attribution. Post-TLS identity failures are logged before application admission.

Engineering accepted the M26.S2 development evidence. [M26.S2.1](M26_S2_1_CERTIFICATE_POLICY.md) adds exact leaf profile inspection before PTC admission. OpenSSL continues to verify the TLS connection and chain. Credential status checking and active-session termination belong to M26.S4. Pre-admission capacity controls and handshake failure telemetry are mandatory M26.S5 work.

## Functional and security evidence

Security fixtures used disposable trust domains, including an isolated domain labeled production for negative tests. No operational production authority was initialized. The rejection assertions check zero parsed PTC frames, zero cumulative sessions, zero sent application frames and zero avatars. They cover plaintext, TLS 1.2, absent and untrusted certificates, mismatched private keys, invalid certificate periods, DNS and IP name errors, wrong purposes, an invalid chain, same-root sibling issuers on both sides, cross-environment trust, missing and malformed SANs, and missing or invalid runtime configuration. The suite also exercises stalled handshakes, clean disconnect and client error propagation.

Existing network regressions run over TLS and cover world compatibility, authority epochs and sequences, late snapshots, reconnect, groups, and child process supervision. A native graphical smoke test ran two clients against one dedicated server. Both registered pilots and received 109 motion updates each. The server returned to zero sessions and the 50 authored registry objects. Standalone sandbox and Arrival also opened and rendered, with Arrival using a disposable save. The launcher regression supervised real authenticated server and client processes using a headless client fixture.

## Performance evidence

A five-second headless workload used the same two connection workers, two seconds of active motion and three seconds of settling and sleeping. Three trials per transport ran on loopback on an Apple M3 Pro, with Python 3.14.10 and OpenSSL 4.1.0. The plaintext server and client code came from an isolated archive of `a6c82d5`. A byte-counting relay forwarded each TCP stream unchanged in both trials. These small-sample medians describe the local workload.

| Metric | Archived plaintext | TLS 1.3 mTLS |
|---|---:|---:|
| Connection establishment, TCP or TCP plus TLS | 0.344 ms | 2.407 ms |
| PTC application handshake | 2.434 ms | 2.576 ms |
| Application heartbeat RTT | 1.881 ms | 1.882 ms |
| Active publication | 19.48 Hz | 19.45 Hz |
| Sleeping publication | 0.98 Hz | 0.98 Hz |
| Server CPU time over process lifetime | 152.69 ms | 168.06 ms |
| Server CPU time as share of one core | 2.95% | 3.23% |
| Server peak RSS | 32.41 MiB | 34.83 MiB |
| Framed application bytes | 111,338 | 111,322 |
| Total relayed TCP stream bytes including TLS records and handshake where applicable | 111,338 | 126,838 |

Relayed bytes exclude IP and TCP segment headers and acknowledgments. The client-observed connection timing includes loopback TCP setup. Two concurrent native windows rendered at 31.12 and 31.16 FPS on the archived plaintext baseline, and 33.68 and 33.69 FPS with TLS, in one eight-second run per transport. The headless test isolates transport from graphics. The graphical observations are machine-specific and do not qualify performance for EC2.

## Commands and results

| Command or probe | Result |
|---|---|
| `/opt/homebrew/bin/python3.14 -m unittest discover -s tests -p test_mutual_tls.py` | 10 passed on Python 3.14.10 and OpenSSL 4.1.0 with disposable fixtures. |
| `PTC_PKI_PYTHON=/opt/homebrew/bin/python3.14 .venv/bin/python -m unittest discover -s tests -p test_distributed_world.py` | 10 passed on the game runtime. The dedicated server also started with `-S` and accepted authenticated traffic. |
| `python3 -m unittest discover -s tests -p test_ptc_pki.py` | 11 passed, including encrypted PKCS#12 preparation and OpenSSL strict validation. |
| `.venv/bin/python -m unittest discover -s tests -p test_shared_registry.py` | 7 passed. |
| `.venv/bin/python /tmp/ptc-m26-benchmark.py compare /tmp/ptc-m26-plaintext-a6c82d5 "$PWD"` | Six loopback trials. The archived code was extracted with `git archive a6c82d5 server.py distributed assets/worlds/arrival`. |
| `.venv/bin/python /tmp/ptc-m26-graphics.py` | Two dedicated-server graphical clients and standalone sandbox and Arrival passed. The archived graphical workload used the same runner from the scratch baseline with `PTC_ARCHIVED_GRAPH_BASELINE=1`. |
| `PTC_PKI_PYTHON=/opt/homebrew/bin/python3.14 .venv/bin/python main.py --single-player` | Native single-player launch and shutdown are exercised separately from the headless launcher regression. |

Network runs used ephemeral loopback ports and the administrative interpreter selected by `PTC_PKI_PYTHON`. Initial rejection tests printed expected asyncio handshake diagnostics when the test loop ran in debug mode. The final rejection suite suppresses those debug tracebacks and asserts protocol counters. The benchmark and graphical probes used scratch scripts outside the checkout. Capacity, WAN behavior, and production infrastructure remain untested.

## Remaining acceptance work

M26.S1 production custody, dependency qualification, issuer recovery and release artifact inspection remain open. Runtime production validation, revocation, capacity and security acceptance remain on the approved track. Operational secret-provider integration and issuer rollover remain open for production review. M26.S3 has not started.

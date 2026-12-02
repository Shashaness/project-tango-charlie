# M26.S2.1 — Runtime certificate policy enforcement

M26.S2 and its 38 focused tests, functional verification and benchmark are accepted as development evidence. The M26.S2.1 checkpoint was `main` at `a6c82d542896c3ad4146ae45acd53790c0f044b8`, matching the local `origin/main` ref. The working tree contained the accepted unstaged M26.S1–S2 edits and untracked M26.S0–S2 source, tests and reports. No changes were staged. This follow-up preserves the accepted work. M26.S3 remains pending, M26.3.1 remains suspended, and public deployment remains prohibited.

## Independent peer checks

OpenSSL still handles TLS 1.3, key possession, trust, chain building, signatures, certificate validity, effective purpose and server DNS or IP endpoint matching. Runtime policy runs on the verified leaf DER after the TLS handshake and before the client sends a PTC hello or the server reads one. Protocol v2, issuer-specific trust, the environment labels and session authority behavior are preserved.

| [Issued profile](PTC_CERTIFICATE_PROFILES.md) | Independent runtime policy |
|---|---|
| X.509 v3, ECDSA P-256 leaf key and SHA-256 certificate signature | Require v3, a P-256 EC public key, and the ECDSA-with-SHA-256 certificate signature OID. OpenSSL verifies the signature and key possession. |
| Extended Key Usage | Require one explicit EKU. A server peer must have exactly server authentication and a client peer must have exactly client authentication. |
| Basic Constraints | Require critical end-entity constraints with no path-length value. |
| Key Usage | Require critical digital-signature-only usage. Additional usages, missing signature usage or omission fail policy. |
| SAN and identity | Require a single canonical UUID v4 principal URI from clients. Require DNS or IP SANs from servers and reject wildcards. OpenSSL verifies the configured endpoint with Common Name fallback disabled. |
| Issuer trust | Retain strict partial-chain OpenSSL verification and require a two-certificate verified chain with the exact configured issuer fingerprint. |

The issuance utility continues to enforce the complete extension allowlist, noncritical EKU and SAN encoding, SKI and AKI generation, CA profile shape, subject labels, serial uniqueness, independent key generation and maximum issued lifetimes. Runtime consumes the security-relevant leaf extension values directly, regardless of EKU or SAN criticality. SKI and AKI aid chain selection, while the runtime relies on OpenSSL verification and the pinned issuer fingerprint for issuer identity. CA profile shape belongs to the approved anchor ceremony since runtime trust stops at that approved certificate. Leaf subject labels carry no authority, and an individual peer cannot demonstrate issuer-wide serial uniqueness or key nonreuse. OpenSSL validates dates for each connection. Maximum issuance windows and lifecycle auditing remain issuer policy and lifecycle work. OpenSSL rejects unsupported critical extensions through its normal verification.

## Dependency decision

Python SSL exposes the verified DER chain but its decoded peer metadata does not expose the exact EKU, Basic Constraints and Key Usage values needed here. `cryptography==50.0.2`, already selected for administration, is the one direct runtime package added. It parses verified DER using established X.509 APIs. No PTC administration modules, signing keys or custom ASN.1 or cryptographic code enter the game processes.

The supported runtime requires Python 3.13+ with TLS 1.3 and the verified-chain API on a supported POSIX platform. This milestone was tested on Python 3.14.10 with OpenSSL 4.1.0. Install [requirements-tls.txt](../requirements-tls.txt) for headless execution. The graphical and development manifests include the same pin. The historical standard-library-only and `-S` headless deployment contract ends here. The replacement process test verifies authenticated operation without importing the PTC administration modules.

API references are available in the [Python SSL reference](https://docs.python.org/3/library/ssl.html#ssl.SSLSocket.get_verified_chain) and [cryptography X.509 reference](https://cryptography.io/en/latest/x509/reference/).

## Verification

The bidirectional TLS tests use disposable trust and ephemeral loopback listeners. They check missing, wrong, dual, any-purpose and additional EKUs, missing or invalid Key Usage, CA-shaped or omitted Basic Constraints, invalid SANs and wrong branches. For fixtures accepted by OpenSSL, the test verifies that the PTC peer policy rejects the connection. Rejections produce zero parsed frames, allocated sessions, delivered snapshots and grants. A separate test confirms that an OpenSSL-matched wildcard is outside the PTC server SAN policy.

All 40 focused tests passed. The native graphical probe ran two clients against one authenticated dedicated server. Each received 109 motion updates, and the server returned to zero sessions and 50 authored registry objects. Native authenticated single-player started, rendered and shut down cleanly on SIGTERM. Standalone sandbox and Arrival also passed the smoke probe.

| Command or probe | Result |
|---|---|
| `.venv/bin/python -m unittest discover -s tests -p test_mutual_tls.py` | 12 passed on actual runtime Python and OpenSSL. |
| `.venv/bin/python -m unittest discover -s tests -p test_distributed_world.py` | 10 passed, including the headless process from which PTC PKI modules are absent. |
| `.venv/bin/python -m unittest discover -s tests -p test_shared_registry.py` | 7 passed. |
| `.venv/bin/python -m unittest discover -s tests -p test_ptc_pki.py` | 11 passed, including independent OpenSSL checks. |
| `.venv/bin/python /tmp/ptc-m26-graphics.py` | Native two-client replication and standalone smoke checks passed. |
| `.venv/bin/python main.py --single-player` | Native startup and supervised SIGTERM cleanup passed. |
| `.venv/bin/ruff check distributed/tls.py tests/test_mutual_tls.py tests/test_distributed_world.py` | Passed. |

The commands used the workspace Python 3.14.10 with `PYTHONPATH=/opt/homebrew/lib/python3.14/site-packages` for the already-installed pinned package and `PTC_PKI_PYTHON=/opt/homebrew/bin/python3.14` for disposable provisioning. No fresh package installation or production host qualification was part of this run.

## Representative transport benchmark

The same five-second headless motion workload used two clients, three trials per revision, a loopback TCP byte-counting relay and the same disposable trust. The comparison used a scratch copy of the M26.S2 runtime with the original OpenSSL-only leaf verification. Command used `.venv/bin/python /tmp/ptc-s2-1-benchmark.py compare "$(cat /tmp/ptc-s2-1-baseline-path)" "$PWD"` under the verification environment above.

| Median metric | M26.S2 | M26.S2.1 |
|---|---:|---:|
| TCP plus TLS setup | 1.97 ms | 2.17 ms |
| PTC application handshake | 2.22 ms | 2.24 ms |
| Application heartbeat RTT | 2.54 ms | 1.46 ms |
| Active and sleeping motion publication | 19.42 / 0.98 Hz | 19.43 / 0.98 Hz |
| Server CPU time and share of one core | 146.39 ms / 2.83% | 181.58 ms / 3.50% |
| Server peak RSS | 34.89 MiB | 42.73 MiB |
| Framed application bytes | 111,326 | 111,328 |
| Relayed TCP stream bytes | 126,838 | 126,838 |

Connection setup ends when the SSL stream opens, and the application timer starts after the client-side leaf check. Server process CPU and peak RSS include import and inspection. TCP stream bytes include TLS records and exclude IP and TCP segment headers. This sample includes Python startup and scheduler variation. In particular, the lower heartbeat sample does not establish a latency improvement. It does not qualify WAN, sustained-load or EC2 behavior.

## Production requirements

Production PKI custody, runtime dependency qualification and locking, issuer recovery, release artifact inspection and deployment acceptance remain open. M26.S5 must evaluate failed handshake counters, authentication failure categories, timeout metrics, pre-admission limits, aggregate abuse detection, rate-limited logging and compatibility with external monitoring including Wazuh. Logs and metrics must never attribute unverified certificates to authenticated principals. This milestone does not implement the deferred telemetry, production revocation or persistent principal authorization.

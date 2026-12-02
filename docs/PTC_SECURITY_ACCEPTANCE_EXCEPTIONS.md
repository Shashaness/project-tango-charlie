# PTC production security acceptance exceptions

All entries below remain open. M26.S5 engineering acceptance covers development evidence. The production gate includes application and infrastructure acceptance and a separately recorded deployment authorization. AAA applies throughout.

| ID | Open requirement | Milestone | Closure evidence |
|---|---|---|---|
| P01 | Full multi-source pending connection saturation | M26.S7 | Isolated test with distinct approved sources reaches the configured global cap, measures memory and descriptors, and confirms rejection and timely recovery without disrupting established authorized peers. |
| P02 | Live slow-reader stress | M26.S7 | Bounded test on the target runtime verifies in-flight and queued bytes, bounded teardown, no dropped consequential updates for healthy peers, and observed replication and latency back to baseline. |
| P03 | Prolonged mixed adverse workloads | M26.S7 | Isolated, time-bounded run at reviewed rates validates the admission, ingress, storage and logging envelopes while authorized traffic continues within the agreed service levels. |
| P04 | Sustained-load lifecycle enforcement | M26.S7 | Representative extended operation on the production-equivalent runtime demonstrates local invalidation within two seconds and signed revocation enforcement within 65 seconds of file availability. Include scheduler and storage variance. |
| P05 | EC2 target-host capacity | M26.S7 | Reviewed private qualification on the intended instance class confirms CPU credit behavior, memory, descriptors, TLS, lifecycle latency and storage headroom. |
| P06 | Linux and production dependency qualification | M26.S7 | Build and run a reproducible Linux artifact with a locked dependency resolution. Record Python, OpenSSL, package provenance and compatibility results. |
| P07 | Production PKI custody | M26.S7 | Approve root and issuing authority custody, administrative roles, offline storage, access controls, artifact separation and an observed test ceremony. |
| P08 | Authenticated CRL distribution and publication | M26.S7 | Test approved distribution, atomically staged publication, delivery monitoring, sequence durability and fail-closed response through missed-publish and recovery scenarios. |
| P09 | Issuer compromise recovery | M26.S7 | Exercise independent issuer rollover, issuer removal and simulated root and issuer compromise. Verify old pins are rejected, unaffected branches remain healthy where applicable, and restored checkpoints resist rollback. |
| P10 | Accounting archival and retention | M26.S7 | Approve retention and access policy, and demonstrate protected archival, attributable restore, queryability and evidence-preserving rotation. |
| P11 | Accounting storage exhaustion monitoring | M26.S7 | Fill a disposable store to its approved quota and observe alerts, fail-closed accounting, resource cleanup, restoration and resumed authorized operation. |
| P12 | Wazuh manager rule evaluation | M26.S7 | Run candidate rules in an isolated Wazuh manager and record matched and excluded fixtures, rule IDs, frequency behavior and tuning decisions. |
| P13 | Wazuh rotation and aggregate-count correlation | M26.S7 | Demonstrate collection across actual rotations and alert correlation that handles aggregated occurrence counts independently of line frequency. |
| P14 | Operational security event retention | M26.S7 | Approve storage, retention, access, rotation, sink-drop monitoring and export. Demonstrate records available through the required investigation window. |
| P15 | Production release artifact inspection | M26.S7 | Inspect and attest an exact release artifact for credential absence, dependency contents, security configuration, authored catalog and release integrity. |
| P16 | Infrastructure hardening | M26.S7 | Review private reachability, management access, host privileges, network rules, monitoring, backups, recovery and rollout isolation. |
| P17 | Explicit deployment authorization | M26.S7 | Record separate application security and infrastructure approvals, accepted residual risks and explicit authorization for the requested public exposure. |

The M26.S6 gameplay authority milestone remains distinct. It may start only after checkpoint review disposition. M26.3.1 remains suspended and public deployment remains prohibited. See the [security roadmap](M26_SECURITY_ROADMAP.md).

# M26.S6 gameplay authority

Engineering authorized M26.S6 after publication of M26.S5.1. Work began with an empty working tree on `main` at `04ad38792cda3f42e3a81106bd3a001a0844068c`, the commit referenced by annotated tag `m26.s5-security-foundation`. The baseline recorded 621 full regression tests, 69 focused tests and 39 Ruff diagnostics. The seven canonical characters retain their original SHA-256 `2b545541bb989fd5e0d9566d1688ab593e6c93b4e137d9664050a86a8c5546d7`. [Checkpoint](M26_S5_1_SECURITY_CHECKPOINT.md) · [Authority audit](PTC_SIMULATION_AUTHORITY.md) · [Validation design](PTC_WORLD_STATE_VALIDATION.md)

## Protocol v2 reconciliation decision

The `state` schema contains accepted pose, sequence, epoch and revision, but dispatch excludes the origin. `registered` supplies the initial state. The existing `error` schema carries only code and detail. It cannot correlate a rejection to an in-flight update or provide correction state. The latest-state sender can skip frames. Remote interpolation consumes accepted remote samples and provides no local reconciliation.

The client continues local prediction after an isolated `invalid_motion` rejection and records a count. The coordinator retains the last accepted state. Eight consecutive physical-envelope failures within two seconds terminate the session and its transient grant. An accepted proposal clears the streak. The server uses bounded denial accounting with verified identity and available grant context. This rule treats repeated rejection as grounds to end a transient grant, including when unresolved divergence is responsible. A principal can reconnect and receive a fresh grant. [Client transport](../distributed/connection.py) · [Wire schemas](../distributed/protocol.py) · [Coordinator](../distributed/server.py)

Engineering approval is required for a negotiated origin-only response that identifies the world instance, object, epoch, submitted sequence, disposition, accepted revision and accepted tick. Rejections need a correlated authoritative checkpoint with position, orientation, linear and angular velocity and any required controller state, including grounded or attachment state when authoritative data supports it. Approved design should use bounded acknowledgments, discard responses from superseded epochs, retire acknowledged predictions and reapply subsequent local input. Small errors should converge via a bounded presentation correction. Large errors should immediately restore the accepted simulation checkpoint, then resume local input. Review thresholds against measured divergence, define behavior for missing history, and test correction under latency and head-of-line delays. Protocol v2 is unchanged. Correction effectiveness and prediction divergence after rejection remain unmeasured. [Remote interpolation](../distributed/interpolation.py)

## Verification

The full regression passed all 627 tests with zero failures, errors or skips. The independent security and networking run passed 75 tests, including the 69 baseline tests and six new gameplay authority regressions. Repository-wide Ruff reported the same 39 diagnostics as the checkpoint, with zero diagnostics in changed Python files. The focused lifecycle run observed active expiration in 0.226 seconds, explicit grant invalidation in 0.012 seconds and signed certificate revocation in 0.957 seconds. These short local runs retain the existing production lifecycle exceptions. Use the full regression command `python -m unittest discover -s tests -q` with the development and PKI dependencies available. Socket suites require an environment that permits ephemeral loopback listeners.

The authenticated routing regression verifies that a rejected pose causes no registry change, never reaches an observer and leaves its sequence available for a corrected subsequent proposal. Tests exercise motion bounds, client tick lead, bounded idle time credit, stale sequence and epoch, unauthorized object targets, lifecycle invalidation, group conflicts, incomplete batches, stale transactions, relationship validation and atomic rollback. Persistent invalid motion ends the transient grant and the same principal can reconnect. [Routing and grant tests](../tests/test_distributed_world.py) · [Motion and transaction fixtures](../tests/test_gameplay_authority.py) · [Lifecycle tests](../tests/test_lifecycle.py) · [Registry tests](../tests/test_shared_registry.py)

Run the impairment probe with `python -m tools.check_movement_acceptance`. It runs the actual Pilot controller on a flat fixture, with walk, run, turn, jump and stop inputs. The deterministic ordered-delivery model adds latency, jitter and a delivery hold followed by burst delivery. It does not model TCP retransmission, TLS throughput or local reconciliation. All three profiles accepted 100 of 100 proposals at about 20 Hz. Flat-fixture client physics took approximately 5.7–7.0 µs per 120 Hz step. Registry acceptance took approximately 9.8–11.0 µs per 20 Hz proposal, including schema checks and commitment, excluding wire parsing, AAA database access, replication and accounting.

| Nominal one-way delay | Jitter range | Delivery hold target | Accepted |
|---:|---:|---:|---:|
| 0 ms | 0 ms | 0 ms | 100/100 |
| 65 ms | ±35 ms | 180 ms | 100/100 |
| 120 ms | ±55 ms | 240 ms | 100/100 |

An 800 ms hold with 65 ms nominal delay and ±35 ms jitter accepted 45 proposals and rejected 55 on yaw displacement. Delays beyond the bounded credit can leave a client predicting from a pose it cannot recover from without a checkpoint. Completion of that recovery path depends on the approved reconciliation design. [Impairment probe](../tools/check_movement_acceptance.py)

Authenticated native OpenGL clients routed 108 and 109 accepted samples with zero motion rejections. The server passed its headless import checks and returned to 50 authored objects, zero sessions and an empty replication queue. Native single-player authenticated and reaped both child processes on SIGTERM. Standalone sandbox and Arrival rendered, with a disposable Arrival save.

## Local capacity

Run `python -m tools.check_network_capacity --sessions 1 2 7 16 --seconds 12`. The workload uses disposable identities and fixed ephemeral loopback listeners. The 16-session trial uses seven controllers and nine observers. Heartbeat latency includes scheduling, transport and access checks. Validation time brackets the registry call including commitment and excludes TLS, AAA database operations and outgoing replication.

| Sessions | Accepted / rejected server updates | Heartbeat p50 / p95 (ms) | Active / asleep (Hz) | CPU (% of one core) | Sample / peak RSS (MiB) | Mean registry update (µs) | DB growth (KiB) / log lines | Peak queue (bytes) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 152 / 0 | 2.96 / 3.61 | 19.54 / 0.98 | 3.21 | 44.64 / 44.66 | 58.2 | 8 / 7 | 23,192 |
| 2 | 304 / 0 | 1.87 / 3.22 | 19.50 / 0.98 | 5.28 | 44.86 / 44.91 | 41.4 | 12 / 12 | 23,816 |
| 7 | 1,069 / 1 | 3.71 / 10.82 | 19.61 / 0.98 | 17.85 | 46.86 / 46.92 | 24.6 | 20 / 33 | 27,044 |
| 16 | 1,071 / 0 | 3.77 / 11.42 | 19.60 / 0.98 | 28.00 | 50.00 / 50.09 | 24.2 | 28 / 39 | 30,045 |

All four runs reported zero movement-policy denials. The seven-session trial included deliberate principal suspension, detected in 0.108 seconds. The 16-session result compares with M26.S5's 19.61 / 0.98 Hz active/sleeping, 4.06 / 16.21 ms heartbeat p50/p95, 31.78% CPU, 51.61 MiB peak RSS and 33,780 peak queue bytes. The seven-session baseline was 25.58% CPU and 13.15 ms p95 heartbeat. These runs shared the development machine with verification jobs. CPU comparisons are observational. The results characterize local macOS loopback, and production Linux, EC2 and sustained lifecycle qualification remain open. [Capacity probe](../tools/check_network_capacity.py) · [M26.S5 measurements](M26_S5_PROTOCOL_HARDENING.md) · [Production acceptance exceptions](PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md)

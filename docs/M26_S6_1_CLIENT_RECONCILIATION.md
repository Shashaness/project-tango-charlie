# M26.S6.1 authoritative client reconciliation

Engineering accepted M26.S6 for development after 627 full regression and 75 focused tests and native graphical verification. The published baseline remains the annotated `m26.s5-security-foundation` tag at `04ad38792cda3f42e3a81106bd3a001a0844068c` on `main`. M26.S6 implementation changes were present in the working tree and carried forward. The canonical character file retains SHA-256 `2b545541bb989fd5e0d9566d1688ab593e6c93b4e137d9664050a86a8c5546d7`.

| Engineering finding | Disposition |
|---|---|
| S6-01 reliable local reconciliation | Implemented and verified for the networked pilot. Ready for engineering review. |
| S6-02 authoritative terrain and collision validation | Open. The coordinator still validates movement plausibility and lacks authoritative grounded state and swept terrain/contact checks. |

[Previous milestone evidence](M26_S6_GAMEPLAY_AUTHORITY.md) · [Protocol v3 contract](PTC_PROTOCOL_V3.md) · [Production exceptions](PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md)

## Prediction and recovery policy

The client retains up to 128 submitted samples, including sequence, fixed tick, predicted state and the input sample associated with its render update, within the active authority binding. A cumulative ACK retires submitted samples through its accepted sequence. The bounded history supports correlation and diagnostics, while the full checkpoint allows recovery even when an older sample has been evicted. The TLS-backed TCP stream orders responses, and the client rejects superseded bindings, duplicate corrections, stale revisions and mismatched retained ticks.

On correction, the pilot's position, orientation, linear velocity and fixed-step simulation time are restored immediately. The authoritative angular velocity remains part of the received pose. The pedestrian controller derives turning from input each fixed step, so it has no persistent angular integrator to restore. The controller clears its accumulator and jump latch. Local mechanics infer ground contact against the current scene at the restored position. The server makes no contact claim.

The resume fence invalidates all sampled input before the checkpoint is installed, including inputs captured while correction was in flight. The controller samples current input again on the next frame. No earlier input span is replayed or converted into movement time. This intentionally discards some input during a long hold and prevents replay from restoring the rejected displacement. For translation discrepancies up to 0.25 m, only the displayed pilot position blends out the old offset over 150 ms. Larger offsets snap. Orientation, camera collision and simulation use the corrected pose immediately. [Prediction history](../distributed/reconciliation.py) · [Graphical adapter](../distributed/graphical.py) · [Pilot controller](../game/player_control.py)

The server allows six corrections per live session in a rolling ten-second window. The seventh ends the transient grant. Each checkpoint has a five-second deadline covering delivery, restoration, the ordered resume marker and a subsequent valid update. These bounds accommodate the tested 800 ms hold and normal heartbeat cadence, cap retry traffic and let a client recover after a single interruption without attributing discarded in-flight poses as separate violations. The five-second window remains well below the general session idle timeout. Explicit grant or credential invalidation takes precedence over recovery, and permanent principal status remains an administrative decision.

The coordinator emits attributed movement rejection, correction issuance, resume confirmation and successful recovery records through existing bounded telemetry and durable accounting. Deadline or retry exhaustion is reflected in the grant and session termination reason. Invalid markers use the stale-correction denial code. The client reports stale responses and history evictions as bounded aggregate metrics; the server cannot independently attest to those local events. Successful ACKs are counted without per-ACK durable audit entries. [Coordinator](../distributed/server.py) · [AAA architecture](PTC_AAA_ARCHITECTURE.md)

## Verification

Run `python -m tools.check_reconciliation` for the deterministic ordered-delivery model. It uses the production Pilot and registry on a flat fixture. It schedules both directions, including delayed acknowledgments and delivery holds. The model does not simulate TCP retransmission or OS packet shaping.

| One-way delay | Jitter | Delivery hold | Accepted | Rejected | Discarded in flight | Recovery |
|---:|---:|---:|---:|---:|---:|---|
| 0 ms | 0 ms | 0 ms | 139 | 0 | 0 | Synchronized |
| 65 ms | ±35 ms | 180 ms | 138 | 0 | 0 | Synchronized |
| 120 ms | ±55 ms | 240 ms | 138 | 0 | 0 | Synchronized |
| 65 ms | ±35 ms | 800 ms | 126 | 1 | 11 | Synchronized in 191.67 ms after rejection |

In the 800 ms profile the correction reached the client 83.33 ms after rejection and corrected 3.488 m of local divergence. The rejected pose and the discard window left the accepted registry and its movement budget unchanged. The real authenticated loopback regression holds client publication for 800 ms twice, restores through the actual transport and verifies resumed authoritative acceptance. A separate loopback TCP relay paused encrypted upstream bytes for approximately 800 ms. The client recovered in 97.09 ms after rejection, with 1.56 m of prediction divergence and ten discarded in-flight proposals. Other loopback tests check absent resume timeout, queued pose discard, rejection isolation from observers, forged client ACK rejection, stale marker rejection, reconnect and revocation of a grant or credential while a correction is outstanding. History eviction and superseded responses are covered by deterministic tests. [Impairment probe](../tools/check_reconciliation.py) · [Authenticated socket tests](../tests/test_distributed_world.py) · [Reconciliation tests](../tests/test_reconciliation.py)

Native two-client OpenGL replication passed without impairment. A separate native probe held publication for 800 ms while turning. Each client applied one correction, measuring 2.18 m and 2.29 m of prediction divergence. Application took 8.91 ms and 16.31 ms after receipt, and both clients continued remote replication. From issuing a correction to accepting the first recovered pose, the coordinator observed a 106.84 ms maximum across the two clients. The headless coordinator passed its graphics-import check. Authenticated single-player reaped both child processes on SIGTERM. Standalone sandbox and Arrival rendered with a disposable Arrival save.

The focused regression passed 82 tests against the 75-test M26.S6 baseline. The full working-tree run executed 634 tests with one failure. The asset inventory test flagged the unrelated untracked `assets/blender/environment/AGU-243.blend`. The verification copy excluded that file and passed all 634 tests with zero failures, errors or skips, up from the 627-test M26.S6 baseline. The working-tree asset was preserved. Ruff reported the same 39 repository-wide diagnostics and zero in changed Python files.

The 12-second capacity probe runs disposable authenticated loopback sessions with 1, 2 and 7 controllers and a 16-session case with 7 controllers and 9 observers. ACK bytes include frame headers. The client retained at most four outstanding samples in these healthy runs. A separate `tracemalloc` measurement of 128 representative captured pose/input entries allocated about 83 KiB. Python allocator behavior and sample contents influence the measurement.

| Sessions | ACK frames / bytes | Active / asleep Hz | Heartbeat p50 / p95 ms | Server CPU (% of one core) | Peak RSS MiB |
|---:|---:|---:|---:|---:|---:|
| 1 | 41 / 12,340 | 19.55 / 0.98 | 1.68 / 2.38 | 2.62 | 44.44 |
| 2 | 84 / 25,311 | 19.59 / 0.98 | 1.39 / 1.71 | 3.42 | 44.50 |
| 7 | 290 / 87,484 | 19.59 / 0.98 | 2.05 / 7.64 | 17.28 | 46.94 |
| 16 | 294 / 88,696 | 19.63 / 0.98 | 3.64 / 14.28 | 27.12 | 52.59 |

The 16-session M26.S6 reference measured 19.60 / 0.98 Hz, 3.77 / 11.42 ms heartbeat, 28.00% CPU and 50.09 MiB peak RSS. These are observational macOS loopback runs. In the seven-session capacity run the induced suspension was enforced in 0.107 seconds. During a pending correction, a private loopback probe measured 1.10 ms from grant withdrawal to rejection of the resume marker and 1.41 ms from credential suspension to rejection. This does not qualify sustained or production lifecycle performance. [Capacity tool](../tools/check_network_capacity.py) · [M26.S6 reference](M26_S6_GAMEPLAY_AUTHORITY.md)

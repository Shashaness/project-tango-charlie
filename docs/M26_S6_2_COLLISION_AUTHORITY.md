# M26.S6.2 authoritative terrain and collision

Engineering accepted M26.S6.1 for development and closed S6-01 in its verified pilot scope. M26.S6.2 began on `main` at `04ad38792cda3f42e3a81106bd3a001a0844068c`, with the accepted M26.S6 and M26.S6.1 changes in the working tree. The published annotated tag remains `m26.s5-security-foundation`. The unrelated untracked `assets/blender/environment/AGU-243.blend` is an existing workspace asset-inventory exception. The run used an isolated verification copy for the full suite and retained the original asset. The canonical character file retains SHA-256 `2b545541bb989fd5e0d9566d1688ab593e6c93b4e137d9664050a86a8c5546d7`.

The coordinator independently checks terrain support and collision for networked pedestrian poses within the versioned Arrival patch. It validates the swept capsule against exported world geometry before committing pose and movement budget. Authored wall, gate and personnel-door verification, controller routes, and protocol v3 correction evidence support development review for the covered slice of S6-02. Production qualification and broader geometry coverage remain open. [Headless collision contract](PTC_HEADLESS_COLLISION.md) · [Spatial queries](PTC_SPATIAL_QUERY_ARCHITECTURE.md)

## Verification

Run `python -m tools.check_collision_acceptance --authored-controller` for source geometry and acceptance measurements. The tool loads the actual Arrival scene and native pedestrian physics, issues 20 Hz samples from the 120 Hz controller, and validates them against the headless export. Trusted start locations and door states are isolated verification fixtures. A fixture initializes heading consistently with each scripted route.

| Authored route | Accepted / proposed | Observed outcome |
|---|---:|---|
| Walk, run, turn, jump and fall | 40 / 40 | Jump apex 1.36 m, followed by terrain landing |
| Closed gate approach | 40 / 40 | Pilot stopped at X 254.47 m before the gate at X 255 m |
| Open gate | 40 / 40 | Pilot crossed the plane and reached X 258.85 m |
| Narrow open personnel door | 40 / 40 | Pilot crossed the 2 m authored opening |
| Wall slide and turn away | 40 / 40 | Parallel travel followed by movement away from the wall |
| Authored curb | 40 / 40 | Pilot mounted a 0.22 m step and descended |
| Authored slope | 40 / 40 | Pilot gained 2.15 m elevation over 5.85 m horizontal travel |

The modeled ordered-delivery probe also uses the authored collision projection. The zero-delay, 65 ±35 ms with 180 ms hold, and 120 ±55 ms with 240 ms hold profiles accepted all delivered proposals. With 65 ±35 ms and an 800 ms hold, the client recovered 191.67 ms after the first rejection, discarding 11 queued poses. The registry check preserved the accepted pose and credit. The encrypted TCP relay repeat recovered in 94.05 ms after rejection, with ten in-flight proposals discarded and 1.56 m of local divergence. [Impairment tool](../tools/check_reconciliation.py)

The authenticated gate test sends a geometrically invalid proposal whose endpoints are clear. The origin receives a v3 correction with its last accepted pose, and an observer receives no rejected state. An authorized test fixture opens the gate and a subsequent valid proposal succeeds. Additional tests exercise a thin wall across a partition boundary, mismatch and missing-export failures, invalid spawns, terrain penetration, unsupported hovering, stale authority, repeated collision corrections, bounded dense cells, step, slope, tangent wall movement and a curved route around a corner. An airborne publication timeout prevents an unsupported accepted pose from persisting solely on heartbeats. [Collision tests](../tests/test_collision_authority.py) · [TLS socket tests](../tests/test_distributed_world.py)

Native two-client OpenGL replication passed with 109 and 110 routed samples and zero ordinary-play corrections. Native sandbox and Arrival rendered. Authenticated single-player exited under SIGTERM and reaped both children. A separate native 800 ms publication hold during a turn induced one correction per client. Both resumed replication, and the coordinator accepted the recovered poses within a maximum of 54.02 ms after issuing correction. The headless server passed its graphics-import check.

## Local performance

The projection file is 27,903 bytes. A representative run loaded and verified it in 0.99 ms and constructed the index in 0.46 ms. Python allocations retained by the measured collision construction were about 139 KiB, peaking at about 227 KiB during load. Four representative sweep probes averaged 0.25 post-filter candidates and had at most one. The capsule-to-box test measured 0.08 µs median and 2.71 µs p95 across those samples, including clear queries with no candidates. Registry acceptance for the scripted authored routes averaged 52.8–66.4 µs per proposal. The separate dense fixture fails closed at the candidate cap.

Run `python -m tools.check_network_capacity --sessions 1 2 7 16 --seconds 12` for disposable authenticated loopback measurements. The 16-session workload uses seven active controllers and nine observers. Registry time includes commitment. CPU is reported as a share of one core.

| Sessions | Accepted / denied | Heartbeat p50 / p95 ms | Active / asleep Hz | CPU % | Peak RSS MiB | Mean registry µs | Motion corrections |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 152 / 0 | 1.88 / 4.87 | 19.55 / 0.98 | 2.65 | 44.83 | 100.2 | 0 |
| 2 | 304 / 0 | 1.64 / 3.25 | 19.54 / 0.98 | 4.25 | 45.20 | 80.2 | 0 |
| 7 | 1,071 / 1 | 1.90 / 7.36 | 19.61 / 0.98 | 17.34 | 46.70 | 52.4 | 0 |
| 16 | 1,072 / 0 | 3.80 / 9.88 | 19.59 / 0.98 | 26.88 | 50.47 | 52.4 | 0 |

The one denial in the seven-session run was the induced principal suspension, detected in 0.089 seconds. The 16-session M26.S6.1 run measured 19.63 / 0.98 Hz, 3.64 / 14.28 ms heartbeat, 27.12% CPU and 52.59 MiB peak RSS. These are short macOS loopback measurements. Production qualification remains open. [Capacity harness](../tools/check_network_capacity.py) · [M26.S6.1 reference](M26_S6_1_CLIENT_RECONCILIATION.md)

The final isolated full regression passed all 643 tests, up from the 634-test baseline, with zero failures, errors or skips. The focused suites passed all 91 tests against the 82-test baseline. Repository-wide Ruff retained 39 diagnostics, with zero in changed Python files. The workspace asset-inventory check independently reproduced the known untracked Blender exception.

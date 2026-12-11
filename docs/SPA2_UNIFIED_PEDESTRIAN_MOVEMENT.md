# SPA2 — Unified pedestrian movement

SPA2 replaces the networked room's separate human and NPC displacement code with one headless pedestrian kernel. Kara predicts her own room movement locally. Bob still uses remote interpolation. The coordinator remains authoritative for collision, input application, conversation admission and task execution. [SPA0 audit](SPA0_UNIVERSAL_SPATIAL_ARCHITECTURE.md) · [SPA1 frame and pose contract](SPA1_SPATIAL_REFERENCE_FRAMES_AND_POSE.md)

## Workspace baseline

The primary workspace remained on `local-work/building-arch-original` at `db2685a5d6f3779b4ce92c74ce8f0006d4767a56`. The starting inventory had 43 tracked modifications and 131 untracked paths, including SPA1, BOB2 and owner-local authoring and M26 work. The before/after fingerprint comparison covers the full assets, terrain and campaign-save trees and LFS configuration. Verification uses the existing owner-local hangar and terrain. No production asset was generated or modified.

## Shared model and collision space

[game/pedestrian.py](../game/pedestrian.py) owns model version 1, explicit position, heading, linear velocity and grounded state, bounded intent and the fixed 1/120 s step. It uses Python scalar operations and imports no rendering, graphics, movement mode, network or cognition code. Drive intent provides forward/reverse, steering and lateral axes, plus policy-controlled run and jump. The route intent can request a precise waypoint. The kernel caps travel at the waypoint and checks the entire final segment before committing the placement.

- [game/player_control.py](../game/player_control.py) `Pilot` adapts the shared state and existing exterior `PedestrianSpace` queries. It retains accumulated fractional steps, jump latching, existing walk/run speeds, support, gravity, step height and monotonic elapsed time. Exterior idle/forward heading remains unchanged unless steering. Animation remains a presentation decision. Exterior local prediction uses the same kernel and the existing M26 motion proposals, envelope checks, swept validation and checkpoint/resume path.
- [distributed/interior.py](../distributed/interior.py) uses `LevelSpace` backed by the approved room navigation projection. The identical floor height, inset boundaries and capsule-expanded furnishing footprints govern server locomotion and client prediction. Human axes slide along valid boundaries. NPC waypoint increments use direct planar sweeps so the turn around a furnishing keeps the route's clearance. Route search, physical collision, conversation reach, and camera boom obstruction remain distinct queries.
- [game/building_mode.py](../game/building_mode.py) uses the same step for the standalone room and its local activity preview. The standalone collision preview retains its existing authored floor semantics. Networked collision uses the approved projection, including furnishing footprints. Exterior collision still uses terrain and 3D capsule support. The networked indoor policy is level walking with neither run nor jump. Bob's policy caps walking at 1.3 m/s. His executive supplies waypoints, task state and exact arrival events, while the kernel changes the pose. Disconnect and reservation fence his motion immediately. The room renderer remains separate and continues suspending the exterior draw path.

Q/E provides lateral strafe on foot in both modes. W/S remains forward and reverse, A/D turns, and flight Q/E bindings retain their existing context.

## Cadence, applied input and correction

```mermaid
flowchart LR
    K[Frame input samples] --> P[120 Hz local prediction]
    P --> R[Local presented pose and camera]
    P --> Q[Bounded numbered step window]
    Q --> S[Coordinator fixed substeps]
    S --> A[Canonical pose and applied-step acknowledgment]
    A --> P
    A --> H[Scoped interpolated remote pose]
    H --> D[Remote model and target prompt]
```

[distributed/server.py](../distributed/server.py) schedules indoor work on a monotonic nominal 20 Hz wakeup. A normal wake applies six 120 Hz substeps. Scheduling drift can add catch-up steps, capped at twelve per wake. Excess elapsed time is dropped after a stall. Room replication remains nominally 20 Hz, with existing immediate lifecycle publications for binding, admission and task changes. The scheduler and input bounds limit work independently of graphical cadence and cognitive inference. Coordinator and predictor validate against the same room clearance. Bob's runtime still selects approved activities and never publishes physical positions.

[distributed/protocol.py](../distributed/protocol.py) retains M26 framing and moves the negotiated runtime contract to 7. Steps carry a world instance, room and frame, epoch, grant, request, control generation, first step number and a contiguous window of up to 60 axis triplets. The connection may coalesce pending writes. The next packet includes all still-unacknowledged steps, so it can replace an earlier unsent window. The server accepts only a contiguous suffix in the correct binding, ignores previously received steps and never runs the same step twice. It rejects gaps and oversized windows. A scoped snapshot identifies the actor, frame, epoch, revision and generation, and includes the highest applied step and the simulation tick at which it was applied. Receiving a packet alone does not acknowledge physical application. All commands remain under the existing TLS, AAA and scope policies.

[distributed/reconciliation.py](../distributed/reconciliation.py) restores the position, heading and velocity of an accepted room acknowledgment, then replays eligible unacknowledged steps in order. Stale revisions, impossible acknowledgments and wrong bindings are fenced. A new epoch, generation or activation discards incompatible history. The presentation consumes the resolved local pose immediately. Under measured clear-floor conditions matching replay required zero corrections. Genuine divergence snaps to the corrected, collision-checked result in that frame. No collision-crossing interpolation is applied to local corrections. After 60 outstanding steps, nominally 500 ms, prediction stops extending its window until authoritative progress is received. There is no excess extrapolation. A long stall can still deliver up to that bounded window of old intents under the same valid binding; conversation, exit, grant loss and reconnect fence the window independently. Existing transport timeout closes a dead connection.

## Conversation targeting

The talk prompt now uses Bob's actual interpolated render sample and Kara's current predicted pose. The same room sample supplies the target ID and epoch. The coordinator still checks canonical range, aligned frame and collision clearance. If the visual and canonical samples straddle 2 m, the prompt can appear and the coordinator can still deny admission. The HUD shows a timed instruction to move closer or find clear reach. Interaction distance did not change.

Acceptance reserves both participants, purges queued motion by rotating control generation, stops Bob on his last collision-valid pose, and turns him toward Kara on the normal authoritative tick. Stale movement and activity cannot resume while the hold is active. The conversation panel is driven by the private session state independently of the prompt. Bob replans his interrupted route or reassesses after close. Client and server maintain small diagnostic rings for target changes and requests, visible/latest pose, predicted/canonical pose, sample age, reach, clearance, reservation, activation and close. The rings exclude text, credentials and grants.

The SPA0 boundary case was reproduced in the updated tests. Presented Bob at 1.99 m supplies the prompt even when the latest point at 2.12 m is outside it. Actual authoritative out-of-range and blocked-reach admissions are separately exercised over loopback. Both native approach directions successfully admitted the walking Bob and sustained two conversation turns. The owner's original disappearing panel was not observed after successful activation in these runs. A prior reach denial remains a plausible explanation, rather than a verified cause of that specific report.

## Measurements

A controlled clear-room fixture started at 3 m/s. It used actual room geometry and the same predictor and coordinator state path, with 100 ms ordered acknowledgment delay. The SPA0 comparison used raw room snapshots and steady exterior movement.

| Condition | Frame displacement | Correction |
| --- | --- | --- |
| SPA0 raw indoor at 120 Hz | 19 unchanged intervals and four 0.150 m jumps | Raw last-snapshot presentation |
| SPA0 exterior at 120 Hz | 23 intervals of 0.025 m | Local movement baseline |
| SPA2 predicted indoor at 120 Hz | 24 intervals of 0.025 m | 0 |
| SPA2 predicted indoor at 60 Hz | 12 intervals of 0.050 m | 0 |

The 120 and 60 Hz sample distances match the exterior reference to 10 micrometers at the reported precision. Input starts moving within the first 8.33 ms physics step in the controlled fixture, independently of acknowledgment delay. Native input-to-display latency depends on frame pacing and was not measured with a display sensor. Automated ordered-delay, variable snapshot and stall cases exercise coalescing, resume, replay and the 60-step cap. An injected 0.100 m correction restored and replayed in one presentation update, with no second correction after the outstanding suffix was acknowledged. Exact stationary frames remain expected during braking, holds and blocked movement.

Native macOS Apple M3 Pro results are mixed walk, turn, stop, wall and conversation frames, with the initial load excluded. Time columns give median / p95 / p99. GPU results are asynchronous OpenGL elapsed queries sampled on the right-approach run.

| Measure | Left approach | Right approach |
| --- | --- | --- |
| Interior frame wall time, ms | 8.44 / 10.15 / 14.64 | 16.69 / 18.00 / 22.58 |
| Room render submission thread CPU, ms | 7.60 / 8.10 / 10.54 | 7.67 / 8.12 / 12.29 |
| GPU elapsed, ms | Not sampled | 0.84 / 0.91 / 1.06 (44 samples) |
| Active snapshot arrival interval, ms | 50.32 / 60.20 / 78.03 | 49.97 / 60.73 / 83.41 |
| Active acknowledged tick delta | 6 / 6 / 12 | 6 / 6 / 6 |
| Target sample age, selection / request, ms | 3.48 / 15.44 | 13.33 / 46.52 |
| Presented displacement, m/frame | 0.000 / 0.024 / 0.046 | 0.000 / 0.049 / 0.069 |
| Presented heading delta, degrees/frame | 0 / 1 / 2 | 0 / 2 / 3 |
| Camera displacement, m/frame | 0.006 / 0.079 / 0.152 | 0.009 / 0.072 / 0.121 |
| Ordinary bound reconciliation corrections | 0 | 0 |

A 120,000-step clear-floor headless sample used about 2.26 μs process CPU per step on this machine, without collision candidates. The native coordinator consumed 0.325 s and 0.313 s process CPU over 13.01 s, about 2.50% and 2.41% of one core. The shorter SPA1 native run used 0.194 s over 7.01 s, about 2.76%. Coordinator traffic was 17.2 kB in and 96.2 kB out in SPA1, and 52.8/164.7 kB and 55.8/167.2 kB for the two longer SPA2 runs. The expanded input-window traces and durations differ, so the totals are observations rather than a like-for-like capacity benchmark. SPA1 did not capture GPU or comparable frame-percentile samples. Future larger-room profiling should include candidate density and bounded queue cost as occupant count grows.

## Owner acceptance

Use the primary workspace and the stable external runtime directory from the [BOB2.3 launch instructions](BOB2_3_IN_GAME_CONVERSATION.md#exact-owner-launch-commands). Start matched SPA2 coordinator, deterministic Bob and Kara for a free rehearsal. From a clear exterior and then interior path, use W/S, Q/E and A/D for walking, strafing and turning. Release each input and check that Kara and the camera settle together. Walk toward a wall and the preparation table and verify the collision boundary. The interior still disallows run and jump. Check an exterior Jeep station and use its existing controls.

Approach moving Bob from each side. If a visible prompt is denied near the boundary, check the HUD feedback, move closer to a clear spot and try again. Use T to talk, exchange two turns, and hold W while the panel is active to check input isolation. End the conversation, release held keys, confirm Kara can walk and Bob resumes or reassesses, then exit normally. Only the owner should select OpenAI after the deterministic review. The deterministic walkthrough is not live acceptance. Preserve the external credential configuration.

## Verification results

All 90 focused SPA1, SPA2, BOB2 and M26 tests passed, including the existing exterior control and Jeep station groups. The full offline Python suite ran 739 tests in 70 modules on macOS. 736 passed. The three existing owner-local fixture exceptions remain the undeclared AGU-243 model and the Arrival map and ceiling mesh assertions against the modified local hangar. The assets and expectations were retained.

Native input exercised forward and reverse, lateral movement in both directions, both turn directions, release and braking in exterior and interior modes. The right-offset run also drove Kara toward the room boundary and verified that the predicted pose stayed within the approved wall limit. Furnishing sweeps were verified in the deterministic collision test. Both approach runs entered and exited normally, kept the exterior counters unchanged while inside, saw walking Bob stop and face Kara, held Kara in place through two attributed deterministic turns and saw locomotion resume. Ordinary disconnect completed. Captures are under `/tmp/ptc-spa2/native-left` and `/tmp/ptc-spa2/native-right`.

All 112 protected fingerprints matched. The index remained empty. No OpenAI credential was accessed and no live inference was used.

SPA2.1 separates camera obstruction from foot collision and brings indoor animation playback into parity with exterior movement. It records the proposed floor naming convention and prerequisites for vertical indoor movement. [SPA2.1 handoff](SPA2_1_CAMERA_AND_ANIMATION_PARITY.md)

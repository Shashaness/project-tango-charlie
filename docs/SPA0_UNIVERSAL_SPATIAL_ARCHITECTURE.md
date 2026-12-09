# SPA0 — Universal spatial and gameplay architecture audit

## Findings and baseline

Kara's networked indoor controller copies the most recent server pose directly into the render and camera subject. On a clear floor this changes her position by 15 cm on each nominal 20 Hz movement update at walking speed. The exterior client advances a local 120 Hz pedestrian model instead. Bob's indoor presentation already samples delayed remote history. The observed asymmetry comes from these different local presentation paths. SPA1 should define the common state boundary and SPA2 should reuse the pedestrian model and prediction lifecycle across it.

Walking Bob can look reachable while the talk prompt disappears. The prompt tests his latest replicated pose, while his rendered model uses delayed interpolation. The coordinator independently checks collision clearance and reach at receipt. The audit reproduced the boundary discrepancy but did not reproduce an active conversation dropping solely because Bob was walking before admission.

Audit baseline is the primary workspace at `~/Desktop/Project Tango Charlie`, branch `local-work/building-arch-original`, HEAD `db2685a5d6f3779b4ce92c74ce8f0006d4767a56`. The index was empty. The starting inventory had 40 modified tracked paths and 127 untracked paths, including the consolidated BOB2 source and docs, owner art and exports, and unrelated M26 records. A working-tree status and source search found the BOB2.3 conversation implementation and no separately identified BOB2.3A or BOB2.3B work. Existing ignored local terrain and saves were outside the audit's write scope.

## Current implementation

| Concern | Existing source and behavior | Reuse opportunity or duplication |
| --- | --- | --- |
| Exterior pedestrian | [game/player_control.py:40](../game/player_control.py#L40) `PedestrianSpace` provides support, obstruction and camera-distance queries. [game/player_control.py:136](../game/player_control.py#L136) `Pilot` owns capsule and velocity state, fixed 120 Hz steps, run, jump, gravity, and step height. [distributed/graphical.py:305](../distributed/graphical.py#L305) `NetworkGame.predict` runs that model locally, advancing pose and producing a bound motion proposal. | Keep the fixed-step pedestrian kernel and the existing authority boundary. Separate kernel state from animation and camera. |
| Interior pedestrian | [distributed/interior.py:133](../distributed/interior.py#L133) `Pedestrian` carries XZ, scalar yaw, activity, grant and epoch. [distributed/interior.py:280](../distributed/interior.py#L280) `tick`, `step_actor` and `step_person` implement NPC route following and human movement. [game/building_mode.py:221](../game/building_mode.py#L221) mirrors indoor snapshots for Kara and interpolates other occupants. [game/building_mode.py:270](../game/building_mode.py#L270) uses the shared `Pilot` directly for standalone interiors. | Networked indoors duplicates displacement, yaw and collision stepping. NPC route selection is an intent source and can remain independent of physics. |
| Ground vehicle and stations | [game/ground_vehicle.py:258](../game/ground_vehicle.py#L258) `GroundVehicle.update` substeps wheel/steering/contact dynamics. [distributed/graphical.py:234](../distributed/graphical.py#L234) predicts Jeep input. [distributed/world.py:467](../distributed/world.py#L467) prepares station transitions, and [distributed/world.py:552](../distributed/world.py#L552) validates vehicle updates. | Keep the wheel model, coupled station grant, asset anchors and atomic registry commit. The vehicle's local prediction and acknowledgment path is already distinct from walking. |
| Flight, VTOL and battledroid | [engine/flight_controller.py:26](../engine/flight_controller.py#L26) `FlightController` bounds steps to 1/120 s and dispatches atmosphere, vector and space behavior. [game/flight_control_computer.py:33](../game/flight_control_computer.py#L33) translates pilot intent; [game/flight_state.py:7](../game/flight_state.py#L7) defines environment/vehicle modes. `game/battledroid_locomotion.py` handles articulated support and locomotion. | This is chiefly local flight simulation. The distributed pilot/Jeep authority path is the starting contract for later flight authority, with separate model-specific equations. |
| Entity identity, pose and transforms | [distributed/world.py:40](../distributed/world.py#L40) `WorldObject` carries stable ID, scope, authority epoch, revision, time and state; `initial_kinematics` uses position, XYZW quaternion and velocities. [game/world_manifest.py:65](../game/world_manifest.py#L65) declares assets/entities and [game/world_loader.py:18](../game/world_loader.py#L18) constructs transform and anchor data. Indoor pose has a separate wire shape and implicit frame. | Preserve IDs and use the existing kinematics representation as the seed of one explicit frame-aware contract. |
| Collision and partitions | [distributed/collision.py:91](../distributed/collision.py#L91) `CollisionWorld` uses a checked exterior projection, partitioned candidates, swept bounds and support. [game/collision.py:17](../game/collision.py#L17) supplies box contact and sweep sampling for vehicle physics. [distributed/interior.py:73](../distributed/interior.py#L73) `Navigation` supplies inset footprint tests and routes. [game/building_mode.py:24](../game/building_mode.py#L24) `Floor` provides the local floor contract and reuses the pedestrian camera-distance method. | Preserve swept authority validation. Use collision adapters over compatible geometry, keeping route planning, capsule queries, camera occlusion and interaction reach as distinct operations. The graphical floor's obstruction query lacks the indoor coordinator's obstacle footprints. |
| Prediction, acknowledgments and reconciliation | [distributed/server.py:434](../distributed/server.py#L434) issues/coalesces motion acknowledgments and manages correction/resume; [distributed/validation.py:44](../distributed/validation.py#L44) checks kinematic envelopes. [distributed/reconciliation.py:14](../distributed/reconciliation.py#L14) `PredictionHistory` checks bound responses against history. [distributed/connection.py:254](../distributed/connection.py#L254) restores the canonical checkpoint and sends a resume handshake. Indoor input uses a coalesced latest-value outbox and server expiry, with no per-input applied-tick acknowledgment or local input replay. | Keep M26 correction and stale-response fences. Verify existing checkpoint/resume semantics before adding deterministic replay. Do not infer a replay algorithm from the presence of history. |
| Replication and presentation | [distributed/replica.py:9](../distributed/replica.py#L9) `Replica` validates canonical registry updates; `ServerClock` estimates server time. [distributed/interpolation.py:9](../distributed/interpolation.py#L9) `MotionHistory` samples remote positions and quaternions, resetting across discontinuities. [distributed/server.py:617](../distributed/server.py#L617) separately publishes scoped room occupants; exterior replicas retain a membership row. | Reuse timestamps, revisions, epoch fences and interpolation. Replace parallel pose vocabularies through format adapters. The exterior collision partition and terrain quadtree are useful spatial indexes, separate from interest policy. |
| Building membership and mode | [distributed/world.py:413](../distributed/world.py#L413) `prepare_building` checks scope, reach and collision, parks exterior state while inside, and rotates epoch. [distributed/server.py:655](../distributed/server.py#L655) binds the same player ID to a separate room row. [game/gameplay_modes.py:184](../game/gameplay_modes.py#L184) switches presentation after the server outcome. | The two rows represent one character, but each stores a pose-like record. Make the parked exterior record transition metadata. Preserve the existing portal transaction and independent interior presentation. |
| Camera, scene traversal and relevance | [engine/pedestrian_camera.py:56](../engine/pedestrian_camera.py#L56) `observe` attaches to the subject eye and smooths boom distance. [engine/driving_camera.py:11](../engine/driving_camera.py#L11) specializes that camera. [game/gameplay_modes.py:289](../game/gameplay_modes.py#L289) selects the room renderer or exterior pass; [engine/building_renderer.py:207](../engine/building_renderer.py#L207) owns room drawing. [engine/renderer.py:380](../engine/renderer.py#L380) handles exterior traversal. | Keep exterior rendering suspended indoors. Feed cameras a resolved presentation pose once per render. Rendering relevance remains independent of authoritative simulation and network interest. |
| World, terrain and persistence | [game/world_manifest.py:173](../game/world_manifest.py#L173) parses manifests; [distributed/catalog.py:314](../distributed/catalog.py#L314) checks descriptor compatibility. [game/terrain.py:101](../game/terrain.py#L101) already uses geographic source lookup and local quadtree terrain. [game/campaign.py:96](../game/campaign.py#L96) migrates campaign saves and `payload` serializes them. [distributed/checkpoints.py:172](../distributed/checkpoints.py#L172) fingerprints indoor scope; `load_indoor` and `flush` keep the physical pose separate from ephemeral authority. | Keep authored anchors, terrain source interfaces and checkpoint generation rules. Version the spatial record independently of presentation state. |
| TLS, AAA and binding | [distributed/tls.py:90](../distributed/tls.py#L90) `RuntimeTLS`, [distributed/access.py:578](../distributed/access.py#L578) `authorize_character`, grant validation and [distributed/server.py:377](../distributed/server.py#L377) `check_live` enforce identity, exclusive control and revocation. | Reuse the existing admission, accounting, exclusive leases and revision/epoch fencing. Frame membership adds a spatial eligibility condition. |

## Kara jitter investigation

```mermaid
flowchart LR
    I[Input polling] --> E[Exterior local Pilot at 120 Hz]
    E --> P[Predicted pose and camera]
    E --> A[M26 motion proposal and correction]
    I --> O[Indoor latest input]
    O --> S[Coordinator indoor step at nominal 20 Hz]
    S --> K[Kara latest pose copied to camera and model]
    S --> H[Bob delayed MotionHistory]
    H --> B[Interpolated Bob model]
```

A headless probe used the installed environment, the real `Interior.tick`, `Pilot.update` and `MotionHistory`. It stepped 24 presentation samples at 120 Hz and used a clear indoor segment from XZ (1.0, −0.7) toward (1.6, −0.7). The comparison pilot was already at steady walking speed on a flat unobstructed adapter. No graphics, clock jitter, TCP delay or live runtime were injected.

| Observed across 23 successive samples | Displacement |
| --- | --- |
| Kara's indoor raw pose consumed by the presentation branch | 19 unchanged frames and four 0.150 m jumps |
| Exterior pedestrian kernel at steady speed | 23 steps of 0.025 m |
| Remote-history sampling at the default 100 ms delay, including cold start | 11 unchanged frames and 12 steps of 0.025 m |

The coordinator uses relative `asyncio.sleep(0.05)` and a constant step. Scheduling delay can widen the gaps. The test demonstrates stair-stepping even with ideal timing, while live frame pacing and camera collision may amplify individual jumps. Steering alone changes yaw by up to 6° per indoor tick at the current cap, and the shared camera derives its heading directly from that yaw each render. Camera boom smoothing operates on distance to an obstacle, leaving the eye's positional step intact.

The authenticated local client uses the snapshot assignment branch in `BuildingMode.update_authoritative`; the standalone integration branch is mutually exclusive. There is no second integration of Kara's indoor movement or correction replay in this path. Snapshot replacement and timing explain the measured result. XZ-to-XYZ conversion uses a fixed room floor height and gives no evidence of conversion jitter in the clear-floor probe. Collision differences remain important near walls and corners. Measure authoritative tick spacing, snapshot gaps, presented displacement/yaw and camera motion during owner reproduction before setting tolerances. SPA2 should fix the shared local-control/state path; a room-only camera filter would leave movement responsiveness and targeting inconsistent.

## Conversation investigation

[game/gameplay_modes.py:115](../game/gameplay_modes.py#L115) `choose_talk_target` uses Bob's raw latest snapshot and Kara's locally held pilot pose. [game/gameplay_modes.py:238](../game/gameplay_modes.py#L238) selects before `BuildingMode.update` copies Kara's newest sample. The candidate uses range and facing, with no indoor clearance adapter passed to the prompt helper. Bob's visible pose comes from `MotionHistory` with 100 ms default delay. Server admission uses the current collision-validated points, a clear segment, exclusive leases and target epoch. There can be further movement between selection and receipt. Door and Bob also share T with an explicit O selection preference.

A clear-segment probe at the default 2 m reach placed Kara at XZ (2.09, −0.67), facing Bob. A presented Bob at (0.10, −0.67) is 1.99 m away. A newer Bob at (−0.03, −0.67) is 2.12 m away. The real prompt helper returned eligible then ineligible, and the real coordinator reach helper accepted then rejected while the projection reported clear segments at both poses. The 13 cm sample difference matches 100 ms at Bob's 1.3 m/s nominal walk speed. This demonstrates a flickering prompt or denial near the threshold, with or without additional transport delay.

[distributed/conversation.py:143](../distributed/conversation.py#L143) reserves both actors synchronously after successful admission, zeros movement and Kara's held input, and clears Bob's route before the next tick. [distributed/interior.py:242](../distributed/interior.py#L242) consumes request order and ignores indoor inputs/intents while reserved. [distributed/conversation.py:221](../distributed/conversation.py#L221) rechecks proximity, grant and scope before activation, faces Bob, and closes if scope/reach changes. [distributed/autonomous.py](../distributed/autonomous.py) binds asynchronous activity decisions to actor revision, and [distributed/connection.py:136](../distributed/connection.py#L136) rechecks that binding before queueing. This provides no ordinary locomotion path for either participant during an accepted session. A late activity proposal cannot move Bob while held. Bob's interpolation can visually finish his previous walk after authority stops him.

A stable admitted session dropping was not reproduced in this audit. Capture bounded metadata for prompt visibility, selection time, sample age, authority distance/clearance result, hold state, request/epoch and closure reason in SPA2 verification. Treat credential expiry, bound-room changes, provider timeout and UI state as separate possible explanations. Keep server reach and clearance intact. Use a coherent presentation sample for target indication, canonical feasibility for eligibility feedback, and retain the authenticated denial explanation long enough to handle an edge-of-range miss.

## SPA1 spatial contract

```mermaid
flowchart TD
    U[Universe namespace]
    U --> S[Stellar system]
    S --> I[Planet-centered inertial]
    I --> F[Planet-fixed]
    F --> T[Local tangent or existing regional metric frame]
    T --> B[Building interior]
    B --> W[Workstation frame]
    T --> V[Vehicle or moving transit frame]
    V --> C[Vehicle interior]
    C --> A[Attachment anchor]
    S --> O[Orbital vehicle frame]
```

Use stable frame IDs scoped to a world definition, with a parent ID, optional associated entity/anchor, representation, unit and orientation convention, transform source, sample time, and revision. An associated object may own a child frame without being part of that frame itself. Validate no cycles, valid parents and bounded depth. Resolve transforms between frames through their common ancestor at the same simulation time. Static frames can cache transforms by manifest revision. Moving frames supply time-stamped rigid transforms and velocities. Treat the universe root initially as a namespace. Inter-system transformations must declare an appropriate representation and an error bound before numerical composition.

The entity contract reuses existing `id`, position, XYZW quaternion, velocities, tick, time, revision and epoch. The proposed additions are `frame_id`, stable movement-model identifier and optional attachment record. Keep the connection session and grant in authority binding. Physical state can exist for disconnected NPCs and unoccupied objects. A typical versioned record is:

| Field | Meaning |
| --- | --- |
| `entity_id`, `frame_id` | Existing stable entity ID and validated frame in the active definition. |
| `position_m`, `orientation_xyzw` | Local position and normalized rotation from body axes into frame axes for metric Cartesian frames. |
| `linear_velocity_mps`, `angular_velocity_radps` | Frame-relative velocities with angular velocity components expressed in frame axes. |
| `model_id`, `attachment` | Registered physics model and optional parent entity/anchor, local constraint and attachment revision. |
| `tick`, `time_ms`, `revision`, `authority_epoch` | Simulation ordering, world clock sample time, canonical state ordering and stale-authority fence. |
| `model_state` | Versioned model data needed to restore/predict, such as grounded status or suspension state. Camera and gameplay mode are separate. |

Coordinate values should carry their frame through parsing, storage and network boundaries. Preserve Arrival's existing meters, Y-up, +Z forward and authored XYZ-degree rotations. Convert authored rotations at load to normalized quaternions and use radians in the model. Freeze handedness and yaw parity with basis and round-trip fixtures. Use double precision for authoritative metric poses and CPU composition. Compose camera-relative matrices before float32 GPU upload as render distances grow. At about 1 km, float32 spacing is about 0.06 mm, at 1,000 km about 6 cm, and near 1 AU about 16 km. Rebase presentation without changing replicated or persisted pose. Keep latitude/longitude/elevation and later orbital elements as indexing, interchange or display forms where appropriate. Use state vectors in well-defined inertial frames for future orbital dynamics, and hierarchical coordinates or sector-and-offset representations for stellar scales. mm, cm, m, km, GPS-style coordinates, AU, light-years and parsecs are presentation choices. The existing geographic terrain adapter is reusable; SPA0 adds no conversion.

For a moving parent with origin translation `t`, rotation `R`, velocity `v_f` and angular velocity `ω_f` in parent axes, compose `p = t + R r`, `v = v_f + R v_rel + ω_f × (R r)` and `ω = ω_f + R ω_rel`. Compose orientation with the same rotation and sample time. Kara walking inside a subway pill advances only her pill-relative pedestrian state. Boarding and alighting require coincident transform samples plus collision and grant checks at an authorized portal. Policies specify whether to preserve world-relative velocity, match a deck or reset velocity at an authored spawn. Cabin accelerations and inertial forces are later model policy, not a requirement for ordinary deck-relative walking. Attachments use a named anchor and a server-owned constraint. On detachment derive pose and velocity from the attachment at the transition time.

## SPA2 movement and gameplay boundaries

Use a model interface with `step(state, input, fixed_dt, collision_space)`, `restore(snapshot)` and a versioned snapshot/proposal codec. Keep scheduling, queues, clock sync, authority and correction outside the model. A collision adapter provides support, capsule clearance and swept motion in the bound frame. Where a server verifies a client proposal, keep explicit motion-envelope and path validation. Clients use the same approved projection and compatible tolerances when predicting. The walk kernel should be headless so the coordinator can use it without renderer, asset or OpenGL imports.

- Extract pedestrian kinematics from `Pilot` with exterior parity tests first. Retain separate rules for allowable inputs in each scope. Indoor jumping or running requires an explicit policy decision. Drive Bob's routes via a waypoint-to-intent adapter with the configured speed and existing arrival semantics.
- Apply the shared fixed-step lifecycle indoors with bounded catch-up. Separate input application cadence, authoritative simulation, replication cadence and render time. Keep the existing outdoor proposal validation while introducing the shared lifecycle. Indoor applied-input acknowledgments must include frame, epoch and applied tick/request. Restore canonical model state before any bounded replay. If uncertainty or backlog exceeds the budget, use the existing correction/resume policy and clear stale history. Never replay a command across a frame or grant change.
- Separate authoritative, local predicted, remote interpolated, and presented poses. The local camera follows the resolved presented local pose. Visual correction offsets may soften small reconciliation errors while authoritative interactions continue to use canonical reach and geometry. Remote interpolators reset across frame/epoch changes.
- Keep gameplay modes as configuration of input, camera, HUD, interaction rules, collision adapter, audio, and render relevance. A mode requests a movement model and frame binding through the executive. It does not own canonical pose. Workbench, terminal and subway passenger modes can request authorized holds or attachments with their own HUD and camera. Walking, wheeled/tracked vehicles, articulated droids, atmospheric flight, VTOL, orbital mechanics and propulsion use independent equations behind the common state boundary.

```mermaid
flowchart LR
    G[Gameplay input configuration] --> Q[Bound intent and prediction history]
    Q --> M[Registered movement model]
    M <--> X[Frame collision adapter]
    Q --> A[Coordinator authority and canonical state]
    A --> K[Bound acknowledgment or correction]
    K --> Q
    A --> R[Scoped replicas]
    R --> H[Remote history]
    M --> P[Local presentation]
    H --> D[Remote presentation]
    P --> C[Camera and rendering]
    D --> C
```

## Replication, spatial transitions and persistence

The coordinator owns one active physical pose per entity. A transfer transaction validates source grant, frame, target portal/anchor and swept or destination clearance, samples both transforms, computes target pose and velocity, updates frame membership and increments the epoch atomically. An authorized spawn-style discontinuity uses a declared placement policy. Commit target binding before accepting new input. Release obsolete scoped presentation state, acknowledge or reject pending requests deterministically, and invalidate existing conversations when membership no longer permits them. Use the same transaction for building portals, station leases, subway and spacecraft boarding, and later planetary/inertial transitions. Keep existing building entry spawn and exit heading by encoding them as explicit portal placement policies.

Interest management derives scoped subscriptions from frame/neighborhood, distance, authorization, gameplay and visibility policy. Baseline for SPA1 is the existing room/exterior authorization behavior, with frame definitions available only as needed to decode authorized state. Publish frame binding and an initial revision before deltas. Use reliable detach/removal, bounded queues and a full resync path. Private conversation and control details stay in participant-specific messages. Network interest is distinct from local draw lists and simulation existence. Preserve the room renderer and exterior traversal suspension.

Use compatibility readers for campaign saves and world checkpoints. Resolve legacy exterior records to the existing regional frame and indoor records to the approved Bob's Oven frame, using current fingerprints and load-time clearance validation. Map existing manifest/GLB anchors to stable frame declarations without changing authored placement. For vehicles preserve orientation, placement, stable identity and checkpoint policies. Persist canonical bound physical state and reference frame ID with schema and projection version; regenerate leases, authority epochs and connection state on recovery. Keep render history, model dialogue and camera state out of canonical checkpoints. Initially derive new frame fields in readers, then write the versioned record only after round-trip and rollback validation. Negotiate descriptor capability before introducing new wire representations. Reject stale or unknown frame IDs fail-closed. Preserve legacy character/object IDs throughout.

## Roadmap and engineering decisions

| Stage | Scope and dependency |
| --- | --- |
| SPA1 — Frames and pose | Add versioned frame and pose contracts, adapters for existing Arrival/building state, and parity fixtures. Reuse M26 descriptors, registry, epochs and checkpoint policies plus WCR authored anchors. |
| SPA2 — Shared pedestrian | Extract the headless fixed-step model, reconcile indoor/exterior through common prediction and restore logic, measure jitter and verify conversational targeting. Reuse WCR room rendering and BOB2 room, route and conversation authorities. |
| SPA2.1 — Camera and animation parity | Implemented. Separate open-cutaway and geometry-aware boom policies, and use persistent indoor locomotion playback. |
| SPA2.2 — Indoor vertical locomotion | Proposed. Validate shared 3D capsule sweeps, multi-elevation support, ceilings, falling and landing before enabling indoor run or jump. |
| SPA3 — Mode and rendering scope | Promote configuration of controls, camera, HUD and render relevance. Retain building suspension and existing mode lifecycle order through adapters. |
| SPA4 — Moving frames and attachment | Time-sampled pose/velocity composition, station/attachment constraints and authorized frame transfers. Use existing Jeep station grants and anchors as a first adoption case. |
| SPA5 — Geodetic and tangent frames | Reuse terrain geographic inputs and establish geodetic datum, axis convention, local projection error budgets and origin rules. |
| SPA6 — Atmospheric flight and VTOL | Split model-specific behavior behind the common interfaces while retaining flight control and existing airframe behavior. |
| SPA7 — Orbital frames and mechanics | Add defined inertial/fixed transforms and orbital dynamics after time reference and precision standards are agreed. |
| SPA8 — Interplanetary and interstellar | Introduce system-relative ephemerides and scale-aware composition without a universal floating-point Cartesian pose. |

Review decisions before implementation include client/server collision parity tolerance, authoritative step cadence and CPU budget, which indoor motion inputs to expose, authoritative handling of model state that clients cannot safely predict, frame ID namespace, and how to coordinate persistence writer upgrades with backward-read support. Other risks include aliasing velocities across a frame change, visible camera jumps from failed rebasing, delayed or out-of-order frame definitions, input replay that spans a grant loss, and widening network interest accidentally. Instrument positions, tick/revision/epoch and timing with bounded samples; keep dialogue and credentials out of diagnostics.

### SPA1 acceptance

- Document and test identity, frame/axis convention, orientation and velocity round-trips. Include nested static frames, cycle rejection, unknown-frame rejection and affected frame revisions.
- Legacy Arrival, bakery and station placement resolve to the same poses and world anchors, with compatible saves/checkpoints and explicit wire compatibility. No asset coordinate migration.
- Entry, exit, station and reconnect tests prove one canonical pose and reject stale commands across authority and frame changes. Existing TLS/AAA, collision, recovery and exterior suspension remain verified.

### SPA2 acceptance

- On a clear path run identical recorded input through exterior and indoor implementations under matched policy. Compare per-tick pose, yaw and acknowledgment/replay outcomes. On collision fixtures compare expectations for wall, corner, door, support and rejected motion.
- Record server intervals, snapshot age, frame time, input-to-motion delay and frame-to-frame position/yaw at 60 and 120 Hz, including injected latency and packet stalls. Stable walking no longer holds for six frames then jumps 15 cm at 120 Hz. Set numerical tolerances from the exterior baseline and test correction settling after loss rather than assuming perfect networks.
- Verify a walking Bob with short and long approach angles, reach-boundary oscillation, blocked reach, and open/close or scope invalidation while Kara is moving. Record prompt state, canonical admission result and hold/resume. Accepted sessions stop both actors under the same binding; out-of-range/obstructed sessions still fail authority validation.
- Verify indoor/exterior transitions, stale or reordered input, grant loss, reconnect and authoritative collision without duplicate steps, unsmoothed scope snaps at ordinary continuous movement, or exterior rendering indoors. Compare exterior running and jumping to their existing behavior.

## Implementation status

SPA1 implements the static Arrival and Bob's Oven frame registry, a common pose adapter, frame-bound indoor replication and authoritative portal transitions. Moving-frame evaluation remains deferred. SPA2 remains the next stage for common pedestrian kinematics, prediction and the indoor presentation defect. [SPA1 implementation and verification](SPA1_SPATIAL_REFERENCE_FRAMES_AND_POSE.md)

SPA2 now shares the pedestrian kernel, applies bound 120 Hz input steps on the room coordinator, predicts Kara locally and uses the rendered Bob sample for the talk prompt. Native deterministic and numerical verification are recorded separately from owner acceptance. [SPA2 implementation and verification](SPA2_UNIFIED_PEDESTRIAN_MOVEMENT.md)

SPA2.1 adds an explicit open-cutaway camera policy and shared local locomotion presentation. SPA2.2 should validate vertical capsule collision and multi-elevation support before enabling running and jumping in larger interiors. Interior spaces can encompass rooms, stacked floors, stairs, ramps, basements and elevators within the existing frame model. The proposed Blender convention uses `floor` for primary support and `floor.*` for additional surfaces, with elevation derived from authored geometry and transforms. [SPA2.1 camera and interior roadmap](SPA2_1_CAMERA_AND_ANIMATION_PARITY.md)

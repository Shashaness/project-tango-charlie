# SPA1 — Spatial reference frames and entity pose

SPA1 establishes versioned spatial contracts over the existing Arrival and Bob's Oven movement paths. The coordinator resolves one active pose per entity and exposes the indoor frame identity to its authorized occupants. Existing movement equations, portal placement, station behavior and rendering scope remain in use. [SPA0 baseline](SPA0_UNIVERSAL_SPATIAL_ARCHITECTURE.md)

## Baseline and preservation

Work was performed in `~/Desktop/Project Tango Charlie` on `local-work/building-arch-original` at `db2685a5d6f3779b4ce92c74ce8f0006d4767a56`. The index was empty. The starting inventory contained 40 modified tracked paths and 128 untracked paths. It included the consolidated BOB2 work, the SPA0 audit, owner assets and unrelated M26 records. A private starting status inventory and SHA-256 manifest were taken before source edits. The manifest covers the entire assets, terrain and campaign saves trees and `.gitattributes`. The temporary publication worktree was not used for implementation.

## Frame definitions and transforms

[FrameRegistry and RigidTransform](../game/spatial.py) implement schema 1. A definition names its world namespace, stable ID, parent, representation, computational units, axes, transform source, authored entity/anchor when applicable, revision, time reference and classification. The registry rejects duplicate IDs, unknown parents, cycles, mixed namespaces, unsupported representation and invalid static edges. The maximum chain depth is 16, including the namespace root. Physical pose validation rejects unknown frames, namespace poses and an entity depending on a frame owned by that same entity. Associations on static edges describe provenance. Future moving-edge resolution must also validate indirect dependencies between entities.

| Frame | Parent | Current source and behavior |
| --- | --- | --- |
| `arrival` | Root | Arrival manifest namespace. It has no metric transform. A universe-level namespace can organize future worlds without a numerical universal origin. |
| `arrival:regional` | `arrival` | Existing Arrival regional meters. There is no newly defined geodetic origin. |
| `arrival:bobs-oven:shop-floor` | `arrival:regional` | Approved building model placement and room projection. The model transform is (386, 0, 4475) m with authored yaw 0°. The interior door maps to its known exterior anchor. Physical portal spawn and exit remain the explicit current placement policies. |
| `arrival:hangar-jeep` | `arrival:regional` | Reserved moving edge associated with the existing vehicle entity. Static composition rejects crossing it. |
| `arrival:hangar-jeep:driver` | `arrival:hangar-jeep` | Static driver anchor in vehicle coordinates from the approved station projection. Its local transform is available independently of the reserved moving edge. |

Rigid transforms are expressed child to parent. Common-ancestor traversal composes rotations and translations, then inverts the target edge path. Direction, linear velocity and angular velocity rotate without translation on supported static edges. Orientation is composed as a normalized quaternion. Unsupported or unsampled edges fail without synthesizing a transform. A namespace can group independently placed regions without supplying a numerical conversion between them.

The implementation uses double-precision Python floats and the existing right-handed, Y-up local axes. Body +Z is neutral forward, positive yaw about +Y rotates +Z toward +X, and pilot steering keeps its existing sign. The quaternion order is XYZW. Angular velocity vector components refer to axes of the bound frame and use rad/s. Blender authoring uses Z-up. The existing export and GLB loader handle the asset basis and approved model transforms. Arrival placements remain Y-up and use authored XYZ degrees before conversion to the runtime orientation. Camera state keeps its own view basis and never defines the physical axes. The camera derives its own forward/up/right basis from the subject, while model and authored node bases retain the existing loader conventions. Future camera-relative float32 GPU matrices should be formed after double-precision composition, with a presentation-only floating origin.

Future planetary or orbital frame edges need a defined datum, simulation time and sampled transforms; they are not accepted as schema-1 Cartesian conversions. For a future moving parent, compose velocity as parent translation velocity plus rotated relative velocity plus parent angular velocity crossed with the transformed offset. The same sampled transform must be used for attachment and transfer. Current Jeep seat projection uses the existing M26 implementation and stays in regional pose coordinates.

## Pose ownership and wire contract

`EntityPose` schema 1 includes ID, frame ID, position in meters, orientation quaternion, frame-relative linear and angular velocities, model ID, tick, monotonic world-clock sample time in ms, revision, epoch and versioned model-state fields. `record()` serializes the common data to plain Python containers. Rotation adapters normalize within the existing wire quaternion envelope. Attachment is reserved and rejects nonempty values. Model data is produced by the corresponding backing adapter. Gameplay mode, renderer state, camera, transcript and authority credentials remain outside it.

```mermaid
flowchart LR
    V[Regional WorldObject state] --> P[Coordinator active EntityPose]
    I[Indoor executive state] --> P
    W[Parked exterior return metadata] -. portal only .-> V
    P --> S[Authorized scope and wire projection]
    S --> R[Replica or room snapshot]
    R --> H[Frame and epoch bounded MotionHistory]
    H --> D[Remote presentation]
    R --> L[Existing local presentation or prediction]
    D --> C[Renderer and camera]
    L --> C
```

[WorldServer.entity_pose](../distributed/server.py) is the coordinator lookup across the two backing stores. [WorldObject.regional_pose](../distributed/world.py) adapts regional state unless the row represents a character inside a building. For that case, the regional row carries membership and parked return metadata, and only the matching indoor actor and epoch supply the active pose. Disconnected Bob retains a stopped room pose independently of a graphical client. Existing station authority continues projecting the seated pilot into regional coordinates from the accepted Jeep state. This is the legacy seat projection, not support for arbitrary moving attachments.

Building admission prepares the validated indoor spawn and matching pose before committing the existing registry transaction. Bind or release the indoor executive in the same synchronous server turn. Queue changes before the scoped binding and snapshot. Exit still restores the existing approved destination and heading, rotates authority epoch, terminates conversation scope, and resumes ordinary exterior publication. Indoor movement must match its explicit room frame, world instance, room and zone, grant and epoch. Old-frame and old-epoch commands cannot move the new occupant. Existing station and exterior movement validation remain in force.

M26 wire envelope version 4 is retained. The negotiated runtime contract advances to 6 and the catalog fingerprint incorporates the static frame descriptor. Both peers install the same approved registry from catalog inputs before the first snapshot, and incompatible clients fail the existing hello check. A room binding and subsequent snapshots identify the frame explicitly; snapshots add indoor tick and velocities. Scalar indoor yaw is a compact adapter to the common XYZW quaternion. Legacy exterior wire poses imply the regional frame. A parked exterior row remains a visible membership projection under the existing policy. No new per-entity frame visibility is granted. The client rejects unknown or scope-inconsistent indoor frames and snapshots outside the active binding. [Protocol](../distributed/protocol.py) · [Connection](../distributed/connection.py) · [Catalog](../distributed/catalog.py)

[MotionHistory](../distributed/interpolation.py) uses frame and epoch as discontinuity boundaries. Older epochs and incompatible same-epoch frame samples are rejected. A new epoch resets history even when its revision counter belongs to a different domain. Existing prediction, reconciliation and ServerClock remain separate from interpolated and rendered state. Kara still receives the latest canonical indoor sample without SPA2 prediction. The separate room renderer continues suspending exterior traversal.

## Persistence

Legacy campaign pilots derive the regional frame while preserving serialized position and forward vector. Grounded pilot checkpoints derive the same regional frame after existing validation. Legacy Bob pose records derive the room frame only after verifying their policy, projection compatibility and collision clearance. Parked vehicles remain regional and use the existing restoration and station policies. Recovery and checkpoint scopes retain their legacy versioning, independently of the negotiated wire contract. The campaign and SQLite formats and writers are unchanged. No migration of owner files was performed. Existing checkpoint and campaign fixtures exercise reads and round trips using disposable state. [Campaign adapter](../game/campaign.py) · [Checkpoint adapters](../distributed/checkpoints.py)

## SPA2 prerequisites

1. Extract the headless pedestrian state and fixed-step kernel from `Pilot`. Supply current exterior collision and indoor projection adapters that agree on coordinate frame, support and swept clearance semantics.
2. Drive Kara and Bob with that kernel and convert Bob's route waypoints to bounded intent. Preserve existing scoped authorizations and separately decide which inputs are supported indoors.
3. Bind prediction history and applied-input acknowledgments to frame, epoch and tick. Reuse M26 restore, timeout and resync. Establish compatibility for additional input/ack fields before changing the wire contract.
4. Feed the camera a resolved local presentation pose and retain remote interpolation. Measure input latency, displacement, yaw and correction behavior around boundaries before deciding numerical tolerances.
5. Collect prompt sample age and server reach/clearance results on walking-Bob approaches. Retain authoritative proximity and collision. SPA1 does not resolve the known indoor stair-stepping or establish that the owner-reported moving-Bob interaction is fixed.

Moving-frame sampling, attachment transactions, a general interest manager and planetary or astronomical conversions are future milestones. The current static transforms close only the Arrival, building, and vehicle-local anchor cases.

## Verification

The 112 protected paths matched the starting SHA-256 manifest after implementation. This includes Blender, GLBs, hangar assets, terrain, campaign saves and LFS attributes. The existing owner work and branch were retained. The index remains empty.

The offline regression run executed 730 tests in 69 modules on macOS. 727 passed. The three existing primary-workspace fixture exceptions were the undeclared owner-local AGU-243 GLB, the generated Arrival map using the local hangar, and the local hangar ceiling mesh assertion. The assets and the fixture assertions were preserved. Focused verification included frame validation, transforms, portal placement, stale-frame and epoch rejection, revoked/closed runtime behavior, station transfers, disposable checkpoint recovery, private conversation and interpolation. The full suite also exercised campaign load behavior.

```sh
cd "$HOME/Desktop/Project Tango Charlie"
env -u OPENAI_API_KEY PYTHONPATH=tests .venv/bin/python -B -m unittest \
  test_spatial test_autonomous_interior test_conversation \
  test_world_checkpoints test_stations test_shared_registry
```

The native Apple M3 Pro / OpenGL 4.1 walkthrough used the primary workspace, existing owner-local fixtures, disposable loopback TLS, and the deterministic provider. Scripted input exercised exterior walking before building entry, approaching a walking Bob, two attributed conversation turns, held-input suppression, continued heartbeats, activity resumption and building exit. The coordinator recorded ordinary client disconnects. Exterior traversal stayed at eight submissions while Kara was inside. There was no change to the collision or compatibility gates. Captures are in `/tmp/ptc-spa1/native-final`. No live provider calls or credential reads were involved.

SPA2 adopted the common frame and pose bindings for exact indoor applied-step acknowledgments and local pedestrian prediction. [SPA2 handoff](SPA2_UNIFIED_PEDESTRIAN_MOVEMENT.md)

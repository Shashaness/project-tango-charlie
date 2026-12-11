# BOB2.1 — Independent authenticated autonomous runtime

**Status** — Implemented in an isolated local worktree for engineering review.

## Baseline and identity

Work started from a clean `local-review/building-arch-clean` worktree at published `building-arch` commit `b4e6ea79175b381865e1f86a5707e202c287b5e8`. The owner's original workspace was checked out on `local-work/building-arch-original` at `db2685a5d6f3779b4ce92c74ce8f0006d4767a56`, with modified and untracked Blender, runtime, SDK and engineering files. The approved BOB2.0 document was copied into the implementation worktree. No production assets were edited.

Bob the Baker is `NPC-007`, permanent character UUID `b3f88755-b0e8-40f9-83b9-f9e1708d5b1b`, class `ai`, role `ai_actor`. The persistent room entity is `npc:baker-bob`, catalog asset `baker_bob`. Kara and all six expedition characters retain their original IDs.

## Components

| Module | Responsibility |
| --- | --- |
| [Character registry](../assets/worlds/arrival/characters.json) and [autonomous character catalog](../distributed/autonomous_characters.json) | Bind the canonical ID to an approved named avatar, indoor spawn marker and walking speed. Registration selects the catalog entry under AAA and exclusive lease checks. |
| [Headless runtime](../distributed/autonomous.py) | Launch a configured character with the existing network connection. Build a bounded observation, run a deterministic cognition provider and submit symbolic intentions. Imports neither the renderer nor graphical dependencies. |
| [Indoor authority](../distributed/interior.py) and [projection](../distributed/interior_projection.json) | Own room-local pose, activity, task and grant binding. Apply human movement intent and advance the autonomous executive on a 50 ms step. Keep visibility routes and collision checks on the coordinator. |
| [Coordinator](../distributed/server.py), [transport](../distributed/connection.py), [protocol](../distributed/protocol.py) and [compatibility](../distributed/catalog.py) | Reuse TLS, lifecycle, character access, grants, heartbeat, framed JSON, ingress and egress limits. Bind indoor proposals to the authenticated world instance, room, zone, grant, epoch and increasing request sequence. |
| [Building mode](../game/building_mode.py), [mode dispatch](../game/gameplay_modes.py) and [interior renderer](../engine/building_renderer.py) | Draw the canonical Bob and other occupants with the existing model cache and Idle/Walk animation. Use existing motion history for remote interpolation and apply canonical snapshots to local indoor pose. Exterior updates and rendering stay suspended. Standalone local/offline Bob and network Bob are mutually exclusive. |
| [Checkpoints](../distributed/checkpoints.py) | Store the last valid autonomous pose in the existing bounded SQLite object records. Restore an unavailable Bob with no session, grant, or live task. |
| [Geometry exporter](../tools/export_interior_projection.py) | Derive the reviewed projection from the approved GLB. Check that the axis-aligned floor and wall triangles leave the protected navigation volume clear. The coordinator requires the projection and catalog, with no GLB decoding or GPU initialization. |

### Movement, task and observation contracts

- `bobs-oven/shop-floor` uses room-local meters, Y up and +Z forward. Y is the authored floor surface, and heading is yaw in radians around +Y. An indoor row records stable entity/asset IDs, position, heading, moving flag, activity, authority epoch, revision and sequence. Each transition leaves exterior coordinates under the existing world authority. Exit checks server-side indoor reach and uses the authored exterior return point with a new exterior epoch.
- The reviewed walkable rectangle is inset 0.45 m from the floor edges to protect against the perimeter walls. Furniture and door footprints are conservative world-space rectangles enlarged by the 0.30 m pedestrian radius. Bob uses a visibility graph over clear obstacle corners and validates every movement segment, with no assumed direct path. The supported destinations are `counter`, `ingredients`, `table` and `water`. The authored `oven` marker lies inside the oven's expanded footprint and is withheld. The renderer verifies that its building GLB has the recorded SHA-256. Regenerate and review the projection when the building asset changes.
- Bob walks at 1.3 m/s. Server steps cap movement even if a client transmits ahead or the coordinator falls behind. Human indoor controls accept bounded forward and turn intent. The coordinator resolves it at up to 3 m/s, expires stale input in 250 ms, and checks each movement segment. This flat-ground slice has no networked indoor jump, sprint, player prediction or dynamic person-to-person collision. Online clients use canonical correction on the next snapshot and buffered remote interpolation. Exterior prediction and reconciliation retain their existing path.
- The executive tracks task number, activity, target and outcome in the authoritative row. Admission enters `reassessing`, a destination proposal starts `planning`, and execution advances through `moving` to `arrived` or `failed`. `wait` enters `waiting`. Runtime loss produces `stopped`. A duplicate sequence is ignored and a busy actor cannot start another task. The runtime pauses after arrival before selecting the next eligible marker in a stable round. Arrival is a physical position result only. The task boundary can support a future safe interruption, but there is no conversation handler yet.
- `CognitionProvider.decide(Observation) -> Intention` receives self position, yaw, building/zone, activity, target, outcome, reachable symbolic destinations and authorized occupants within four meters. The provider never receives a TLS key, AAA record, grant, quest state or unrestricted world manifest. It returns a target or `wait`; no pose is supplied by the provider. Cognition runs independently from the connection's socket worker. The only provider in this milestone is deterministic.
- `interior_binding` is unicast to the controller. `interior_snapshot` is sent only to registered occupants of that zone. `interior_input` and `interior_intent` are typed client frames with existing limits and bound request IDs. Bob's dedicated admission receives an empty exterior snapshot and receives no exterior broadcasts. Normal clients retain exterior world replication and receive no indoor spatial state until admitted to the room. Protocol framing is v4 with runtime compatibility contract 4 and a fingerprint covering projection and actor configuration. An older contract cannot complete hello.

### Recovery and operations

When the runtime disconnects or is revoked, the coordinator stops accepting proposals, clears the route, rotates the epoch and retains the last canonical pose. No graphical or random runtime takes over. Reconnect acquires a new grant and epoch and reassesses from that retained pose. On coordinator restart, the optional checkpoint store restores only a compatible, finite pose that still clears the current geometry. The existing SQLite schema remains at v2. The new `autonomous_indoor_pose` record has policy version 1 and a scope fingerprint covering world, geometry and actor configuration. Periodic, disconnect and orderly final checkpoints use the existing transaction and generation rules. A crash can lose motion since the last successful checkpoint. Task decisions, grants and epochs are not persisted across coordinator restart. A new world-instance token fences all old proposals.

## Owner-operated launch

Use the primary workspace at `~/Desktop/Project Tango Charlie` and the existing `.venv`.
The BOB2.3 handoff has the consolidated launch, local AAA provisioning, checkpoint
and restart commands. The primary workspace already contains the matching Arrival
hangar and terrain inputs. The BOB2.1 verification below records the earlier
isolated demonstration. [Current owner launch commands](BOB2_3_IN_GAME_CONVERSATION.md#exact-owner-launch-commands)

## Verification status

The isolated native OpenGL demo used a real loopback coordinator, an independent Bob process and separate graphical clients. Two viewers received identical Bob rows at 55 shared revisions. The harness sent ordinary UI doorway input, observed canonical indoor movement and Bob's replicated animation, disconnected both viewers, and confirmed additional activity on re-entry. A runtime stop retained a stationary Bob. Runtime restart resumed from the existing pose under a new epoch. A separate coordinator restart restored the checkpointed stopped pose. The harness used an ephemeral port and an approved test spawn near the door. It left projection verification enabled. No manual owner acceptance was performed.

The complete Python regression set passed across isolated module runs and focused reruns, totaling **699 tests in 65 modules**. The final focused BOB2.1, building and identity run passed 13 tests, including the existing 20 networked doorway round trips. The separate lifecycle rerun passed all 12 tests. Initial failures exposed the old seven-character assertions, a restart fixture that reused an attached database connection, an asset inventory that required protected Blender originals, and mock renderer tests that called native OpenGL without a context. The fixtures and inventory were corrected and rerun. Blender's separate female-pilot fingerprint assertion was outside the Python suite and remains a known exception.

| Metric | Targeted native sample |
| --- | --- |
| Bob CPU and peak memory | 0.159 CPU seconds over 23.922 elapsed seconds, about 0.67% of one core. Peak RSS 48,283,648 bytes on macOS, about 46.0 MiB. |
| Indoor movement and snapshots | 20 Hz server step. Bob received 347 snapshots, averaging 14.5 Hz including stationary intervals. Seven arrivals. |
| Bob transport traffic | 213,035 framed bytes received, 3,123 sent over the sample, about 8.9 kB/s inbound and 0.13 kB/s outbound. This includes handshake and shared-room snapshots, excludes transport overhead. |
| Heartbeat | Bob averaged 0.62 ms round trip over 24 replies. The first two graphical clients averaged 1.02 and 0.78 ms. |
| Reconciliation | Kara's indoor movement changed the server-confirmed local pose while the exterior coordinates stayed fixed in the network regression. Remote rendering used delayed interpolation. Both viewers had zero exterior motion rejections, zero measured exterior correction in the short demo, and flat exterior counters during the interior visits. |
| Interior rendering | About 11.96 and 11.97 ms median per viewer after warm-up, with 299 and 297 drawn frames on Apple M3 Pro. The earlier single-window textured interior smoke sample was 7.70 ms. Different viewer counts and load preclude a controlled performance comparison. |

Owner review should verify regular graphical launch in a workspace with matching Arrival assets, visual turning and foot placement around the conservative routes, and the behavior of standstill and reconnect while another observer remains in the room. The owner has not performed that acceptance during this milestone.

## BOB2.2 handoff

Authoritative pose, available destination observations, scoped state and the cognition provider boundary are ready for engineering review. BOB2.2 can add a declarative persona and provider adapter without changing which process owns movement. The existing Arrival fixture mismatch needs resolution for a self-contained graphical checkout. Production access, conversation, OpenAI, voice, family and simulated baking are outside this milestone.

## Changed files

- Authority and transport — `assets/worlds/arrival/characters.json`, `distributed/autonomous.py`, `distributed/autonomous_characters.json`, `distributed/interior.py`, `distributed/interior_projection.json`, `distributed/catalog.py`, `distributed/checkpoints.py`, `distributed/connection.py`, `distributed/protocol.py`, `distributed/server.py`.
- Presentation — `engine/building_renderer.py`, `game/building_mode.py`, `game/gameplay_modes.py`.
- Tooling — `tools/export_interior_projection.py`, `tools/ptc_local_tls.py`, `tools/validate_asset_references.py`.
- Verification — `tests/test_asset_references.py`, `tests/test_autonomous_interior.py`, `tests/test_building_mode.py`, `tests/test_identity.py`, `tests/test_lifecycle.py`, `tests/test_prototype.py`, `tests/test_transformation.py`.
- Documentation — `docs/BOB2_0_COGNITION_AND_CONVERSATION_ARCHITECTURE.md`, `docs/BOB2_1_HEADLESS_AUTONOMOUS_RUNTIME.md`.

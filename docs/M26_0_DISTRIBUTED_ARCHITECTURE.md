# M26.0 Distributed world architecture

This audit uses published PTC commit `c5fe2b3848a6d1e2b6a11e518e10a5fa7b35de66`.
The original workspace, campaign schema 6, and runtime asset contract 1 are the compatibility baseline. The implementation and verification are recorded in the [M26.1 foundation report](M26_1_CLIENT_SERVER_FOUNDATION.md).

## Current ownership and execution

| Area | Current dependency and coupling | Extraction boundary |
| --- | --- | --- |
| Startup and shutdown | `main.py` parses scenario flags and loads the manifest or opens Arrival, then creates `engine.game.Game`. `Game.run` owns GLFW, input, `Renderer`, frame timing, draw/swap and campaign save on shutdown. | Keep legacy initialization and add a dedicated graphical entry point. Launch the server as an independent process. |
| Local simulation | `Game.update` coordinates control mode, cameras, ground vehicles, aircraft and combat. Aircraft and combat share frame subdivision; `Pilot` and `GroundVehicle` own 120 Hz accumulators. `Input.poll` samples GLFW and mixes gameplay and UI commands in one object. | Reuse `Pilot.update`, existing collision queries and camera/input adapters for the network demonstration. Route only pedestrian commands in that mode. |
| Aircraft | Flight controller, FCC, animation and authored transformation share the vehicle model. Renderer consumes the same posed hierarchy. | A future adapter needs explicit kinematic and transformation state boundaries. The pilot slice has no aircraft control. |
| World construction | `game.world_manifest` validates asset paths and authored IDs, then constructs a definition with terrain configuration. `SceneRegistry` resolves parent anchors through GLB reads. `World` adds terrain, scenery, ground vehicles and mutable live entities. | Use lightweight coordinates and IDs on the wire. Keep manifest parsing and asset-anchor resolution local to the graphical client in this milestone. |
| Terrain and collision | `GroundEnvironment` indexes static obstacle boxes in 128 m X/Z cells independently of the renderer. `PlayerSpace` also queries registered carriers, interactives and towables. `RecoveryScene` maintains moving proxies and `MagneticCoupling` coordinates Jeep and trolley contact proposals. | Keep support and collisions client-side. Future connected machinery needs a single simulation authority for the whole constraint group. |
| Rendering | `Renderer` owns OpenGL resources, draws mutable vehicle poses, pilots, and interactive-scene visuals. `terrain_renderer` and terrain streaming perform camera-frustum selection and patch LOD. Static obstacle indexing serves contact queries, not visual visibility. | Add read-only remote render views. Their pose comes from the network and they are never registered for local input or physics. |
| Items and persistence | `ExpandedArrival.bind` adds recovery objects to `World.live_entities`, registers collision callbacks and restores coupling. `RecoveryScene` wraps `ItemRegistry` products, items, locations and containers. Campaign payload includes actor/occupancy state, object state, cargo and towing. | Keep existing schema 6 and standalone campaign code. Future server commands must transactionally validate access and move an item between authoritative locations. |

Existing registries have different lifetimes. Manifest identifiers describe authored placements, `World.live_entities` holds mutable runtime representations, `InteractiveScene.objects` describes Arrival interactives, and `ItemRegistry` tracks portable items and containment. The server registry is a session projection of network objects only. It does not clone the local world or become a parallel inventory registry.

## Classification and authority

Mobility and replication are separate. Hangars and inert site structures are static and can be described by a compatible manifest. Doors and service panels are stateful static and would replicate state changes. The pilot, TC167, Jeep and ATAT are kinetic even when sleeping or parked. Batteries and access cards are portable. A battery installed in the trolley or stored in the Jeep keeps its item ID while its world pose is derived from its location and parent. CRN-329 is currently authored scenery and inspection state. Future operable machinery will need an articulated representation. Quest records, permissions and product definitions are logical objects.

Persistent ownership, possession, occupancy and simulation authority require separate records. An occupied vehicle can have a different legal owner, and a battery in its cargo can belong to someone else. This milestone gives a connection exclusive simulation authority for its demo avatar. Future Jeep and connected trolley updates must be committed against the same authority group and authority epoch. Latching should atomically establish group membership, and release should atomically dissolve it at a known state. Multi-object transfer and collision arbitration are deferred.

Coordinates are world meters, Y up, +Z forward at heading zero. `Pilot.heading` is `atan2(forward.x, forward.z)`. Existing `engine.quaternion` uses XYZW and column-vector rotations. The wire quaternion follows that convention. Velocities use meters per second and radians per second. Layout coordinates are shared by the peers, with camera and render pose owned locally.

## Spatial routing and future participants

Broadcast is appropriate for the small pilot registry. Later, a sparse uniform 3D grid keyed by integer cells can reuse the general idea of the ground collision index without reusing its X/Z-only database. A spatial hash is useful for open airspace, while hierarchical grids or a bounds tree can help with mixed aircraft, large structures and varying subscription ranges. Start with a measurable grid and add complexity when query fan-out or object size warrants it. Keep oversized bounds explicit, and union visual and radar radii with subscriptions, ownership, containment, interactions and mechanical dependencies. Camera frustum and terrain LOD are client render decisions.

The connection identifies a session. The server issues a distinct object ID and a routable authority record. A future AI host can use the same headless transport and manage several authorized inhabitants without GLFW. Future persistent inhabitants need separate permanent IDs, spawn records, workplace and role assignments, skills, schedules and transactional item and manufacturing APIs. There is no AI execution in this slice.

## Risks and package boundary

`distributed.protocol` handles validation and JSON framing. `distributed.world` owns the small independent state projection. `distributed.server` owns async TCP sessions. `distributed.connection` marshals client updates off the render thread. `distributed.graphical` projects shared pose into the existing client. The launcher starts separate processes.

Client ownership is not anti-cheat. A valid owner still controls its reported pose. Other risks include stale disconnects, slow consumers, mismatched world layouts, authority changes across coupled objects, and inconsistent save/transaction semantics if inventory were made writable before moving it to the server. Keep the demo local or on an approved LAN. Future production work should use standard encrypted transport, authenticated server and client identities, signed invitations, grants and revocation. It should define an asset/layout compatibility manifest before supporting multiple playable worlds.

## M26.2 shared world boundary

Protocol 2 adds the Arrival compatibility descriptor and a single authoritative
registry initialized before the server listens. The catalog is derived from
Arrival JSON and a deterministic client-side export of simulation-relevant
placements, bounds and collision inputs. The server verifies client descriptors
using JSON and the standard library. The graphical client verifies the export
against its local scene before joining and reuses authored world representations.

Registry membership tracks existence. Subscription currently covers the whole
session, client rendering chooses visibility, and authority grants govern writes.
A future selective subscription needs an initial revisioned snapshot followed by
ordered changes from that revision. It must include or safely defer unresolved
parents and preserve whole-group state and grant transactions across subscription
boundaries. See the [M26.2 report](M26_2_SHARED_WORLD_REGISTRY.md).

M26.2 engineering verification and all 12 user manual acceptance checks passed.

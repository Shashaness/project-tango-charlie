# PTC simulation authority

The coordinator owns accepted world state. The graphical client runs the existing pedestrian controller and submits samples. Server-monotonic time, the accepted state and the current grant determine whether the coordinator commits each sample. The server computes a movement envelope and runs without graphics or the pedestrian physics controller.

| Authority | Current boundary |
|---|---|
| Simulation execution | The graphical client runs fixed-step pedestrian physics and predicts locally. |
| Simulation control | A registered session controls a transient pilot object. Internal group assignments grant exclusive control over the full server-defined membership. |
| World-state acceptance | The coordinator checks session, object, epoch, sequence, movement policy and transaction preconditions, then commits and replicates accepted state. |
| Character control authorization | AAA checks the principal, world grant and canonical character assignment. The coordinator holds an exclusive character lease for the active session. |
| Persistent world ownership | The authored Arrival catalog defines world objects and relationships. Live revisions and grants reside in coordinator memory. Canonical character UUIDs live in the authored character registry independently of credentials and transient objects. |

[AAA implementation](../distributed/access.py) · [Session and grant lifecycle](../distributed/server.py) · [World registry](../distributed/world.py) · [Canonical characters](../assets/worlds/arrival/characters.json)

## Gameplay audit

| Subsystem | Classification and source |
|---|---|
| Pedestrian ground movement | Walk, run, turning and jumping are client-predicted. The coordinator validates upright on-foot motion and authoritatively accepts the resulting pose. The controller uses a 120 Hz fixed step. The network bridge samples at up to 20 Hz, with default stationary refresh near 1 Hz. [Pilot and support](../game/player_control.py) · [Graphical adapter](../distributed/graphical.py) · [Transport](../distributed/connection.py) · [Publisher](../distributed/replica.py) |
| Collision and terrain | Capsule, prop, hull, ground-normal and floor queries run locally. The headless coordinator uses the authored terrain and capsule sweep for the supported Arrival patch. [Pedestrian space](../game/player_control.py) · [Terrain](../game/ground_environment.py) · [Projection](../distributed/arrival_view.py) |
| Coordinates and replication | Arrival uses meter-space, +Y up and +Z pilot forward with XYZW quaternions. Compatibility includes authored layout and collision fingerprint. The catalog defines manifest, continuous, on-change and derived replication. Session avatars use continuous replication. [World manifest](../assets/worlds/arrival/world.json) · [Catalog](../distributed/catalog.py) · [Replica](../distributed/replica.py) |
| Vehicle physics and occupancy | Client-local in standalone gameplay. Ground vehicles and aircraft have distinct control modes, seat transitions and collision behavior. Distributed vehicle operation remains unimplemented. [Controls and occupancy](../game/player_control.py) · [Ground vehicle](../game/ground_vehicle.py) · [VTOL physics](../game/vtol_physics.py) |
| Towing and recovery | Magnetic coupling, attachment geometry and equipment state transitions run in standalone gameplay. The distributed catalog exposes authored and fixture state. Distributed coupling and recovery remain unimplemented. [Towing](../game/towing.py) · [Equipment](../game/equipment.py) · [Catalog](../distributed/catalog.py) |
| Coupled groups | Server-authoritative internal assignment and complete-batch publication with epoch and revision checks. Trusted policies can validate relationships between staged objects. No v3 client command invokes these operations. [Registry group API](../distributed/world.py) |
| Items and equipment | Standalone item registry owns local containment, unique slots and transfers. Equipment state transitions run in the local recovery scene. Distributed ownership, inventory and access transactions remain unimplemented. [Items](../game/items.py) · [Equipment](../game/equipment.py) |
| Quests | Standalone prerequisite evaluation and progression run in the local quest manager. Distributed quest progression remains unimplemented. [Quest manager](../game/quests/manager.py) · [Quest definitions](../game/quests/definitions.py) |

For future Jeep, ATAT-773 and TC167 integration, a server-defined relationship must specify occupants, seats, tow anchors, cargo and each member's replication policy. The coordinator must derive occupied character transforms from the authorized vehicle and seat transform. Entry, exit, attach, detach and control transfer require a versioned transaction, exclusivity checks and a common epoch. A partial group sample must fail before any member changes. Disconnect and revocation release authority for the complete group.

Future AI and simulation nodes must receive explicit, revocable grants scoped to authenticated identity, world instance, object or complete group, permitted actions and epoch. Their results enter the same acceptance boundary. Multi-host operation would additionally need a fenced authority owner per instance or partition, durable handoff ordering, revocation propagation, duplicate suppression and audited ownership transfer.


Protocol v3 allows an origin client to resume from an authoritative accepted pose after a correction. The coordinator owns the resume barrier and movement budget. Clients continue to execute pedestrian physics and use their local contact queries during recovery. [Protocol v3](PTC_PROTOCOL_V3.md)

M26.S6.2 adds an independent server collision check for networked pedestrians in the bounded Arrival patch. The graphical client continues native controller execution. Fixed parked vehicle proxies define current pedestrian obstacles. Moving vehicles, occupancy and dynamic support remain future coupled authority policies. [Headless collision](PTC_HEADLESS_COLLISION.md)

# M26.3.1A Generalized world objects and simulation authority

Isolated networked gameplay development resumes from canonical commit `a5b8e2394960a0871b1a494c953607827c46518a` and annotated tag `m26.s7.2-runtime-persistence-candidate`. This architecture review defines the next Jeep slices. It retains the accepted protocol v3 runtime, AAA, SQLite connection ownership, persistence, authored identities and pedestrian enforcement. The production security backlog remains gated. [Deferred engineering work](PTC_ENGINEERING_TODO.md)

## Current implementation audit

| Concern | Current implementation |
|---|---|
| Definition, identity and transform | `distributed/catalog.py` builds definitions from authored Arrival manifests and the checked-in pose and collision projections. Author IDs are stable. Positions are in meters in the Y-up, +Z-forward coordinate system, with XYZW orientation. `distributed/characters.py` separately loads canonical character UUIDs. `pilot_01` is a logical spawn template. The coordinator allocates a session avatar on registration. |
| Classification, capabilities and replication | Definitions carry mobility, lifetime, replication policy, initial state, parent and capability labels. Existing labels include `spawn_template`, `inspect`, and `simulate` on a session avatar. The catalog policies cover manifest, on-change, continuous and derived rows. All 50 authored rows appear in network snapshots, including rows whose runtime policy is manifest or derived. |
| Live state and relationships | `distributed/world.py` initializes continuous rows with transform, linear/angular velocity, sequence, tick and pilot-shaped clip. Other rows initialize from authored state. `WorldObject.wire` exposes definition and runtime fields, with a null owner and container projected from the authored parent. The registry tracks avatars, groups, revisions, epochs and timestamps. |
| Authority and ordering | `distributed/server.py` binds authenticated credentials to world admission and character assignment using `AccessStore`. The live peer, exclusive character lease, avatar authority and accounted grant are separate records. The hot path checks lifecycle, permission and grant validity. The registry rejects wrong sessions, stale epochs, sequence replay and decreasing ticks. Pedestrian state additionally goes through its existing motion and collision validation and correction/resume barrier. |
| Atomic group state | `Registry.set_group` changes membership and grants as a unit and advances a shared epoch. `Registry.update_group` stages exact-member updates, checks revision and relationships, and stamps one revision. `WorldServer.update_group` verifies a current peer and publishes a `changes` batch. These are internal methods. Existing groups accept only continuous world-lifetime members, which excludes session avatars. The current group state codec is pilot-shaped. Disconnection revokes authority while keeping world members and their final transforms. The existing revoke path resets sequence/tick metadata. |
| Network interaction boundary | `distributed/protocol.py` accepts hello, pilot registration, pedestrian update, correction resume, ping and disconnect from clients. The normal wire interface has no seat requests, vehicle publications or client-driven group assignment. The current frame validator enforces exact field sets, so adding a seat or vehicle state shape requires an explicit compatibility decision. |
| Local control and operations | `game/player_control.py` keeps the standalone `PlayerControl` mode and a single `VehicleAccess.occupant`. The Jeep has a local `DriverSeat` anchor. Local interaction uses `Entry.L/R`, `Exit.L/R`, distance, speed, wheel support and exit clearance. `game/ground_vehicle.py` computes local Jeep movement, terrain and suspension. `AircraftAccess` and the aircraft controller handle local aircraft operation. `game/equipment.py` binds cargo and the ATAT-773, and `game/towing.py` computes hitch kinematics and coupled contact on the client. |
| Local saves and runtime recovery | `game/campaign.py` serializes the pilot, occupancy, Jeeps, aircraft and quests. `game/arrival.py` extends the standalone save with object, cargo and coupling state. That save uses atomic file replacement. `distributed/checkpoints.py` stores opted-in grounded-pilot recovery by canonical character UUID, using the E.3 startup transaction, bounded batches and durable security accounting on its existing path. Authored object lifetime denotes independent registry existence rather than existing restart checkpoints for vehicles. |

The [exact machine-readable inventory](M26_3_1A_ARRIVAL_NETWORK_OBJECT_INVENTORY.json) records the 50 authored IDs, sources, definitions, spawn-time wire states and verified catalog fingerprint. Policy counts are 37 manifest, 3 continuous, 5 on_change, 5 derived. Session avatar instances and canonical character UUID records are outside the authored-object count.

| Vehicle or equipment | Network representation | Current gameplay behavior |
|---|---|---|
| TC-167 | `tc167`, kinetic and continuous | Standalone aircraft simulation and occupancy. The network catalog exposes its initial state. Aircraft control and restart recovery are future slices. |
| Jeep | `hangar-jeep`, kinetic and continuous | Standalone driving, seating, terrain support, cargo and towing. The network catalog exposes its initial state. The first networked vehicle slice targets this existing ID. |
| ATAT-773 | `trolley`, kinetic and continuous. `trolley_battery_bay` and `battery_original` are derived children. | Standalone towing and battery handling. Network control, hitch mechanics and restart recovery are future slices. |
| Crane and CRN-329 | `crane`, `crane_station`, hook rows, and `crn_chassis`, `crn_cab`, `crn_boom` are authored visual, equipment or inspection rows. `crane_access_card` is a separate portable credential product. | The local crane station inspects equipment and eligibility. A single controllable CRN-329 with operator station, articulated grant and simulated load remains future work. The in-world access card is distinct from coordinator AAA. |
| Repair station | `repair_station_01` is a static manifest child of `hangar_01`. | Station geometry has a canonical ID. An independently controllable station or articulated subsystem remains future work. |
| Batteries, gate and key equipment | `battery_station`, battery instances, doors, gate, drawer and access cards have their own rows and applicable policies. | Local cargo and interaction controllers have richer behavior than the current network interface. The registry's internal on-change path covers the qualified obstacle-state schema. |
| Other scene variants or authoring assets | The active Arrival projection alone supplies the 50 network instances. | The workspace AGU-243 authoring asset has no active Arrival network instance. Asset-only and alternate scene definitions require explicit authored promotion and compatibility review before becoming network objects. |

## Proposed composable contract

Keep one canonical `Registry` and one record per world-scoped object ID. Associate a canonical character UUID with an avatar instance through the existing character lease. An object definition composes capabilities and optional components. Examples include a pose component, a typed dynamics component, a typed articulated state component, a container or attachment component and a station manifest. Static scenery and keys can carry their applicable subset. Definitions retain authored ID, asset identity, classification, mobility, lifetime and replication policy. Runtime rows retain revision and typed component state. Synchronized components are explicitly allowlisted and bounded per capability. Clients continue to validate compatible catalog and codec contracts.

| Relationship | Proposed canonical representation and effect |
|---|---|
| Identity | World-scoped object ID, plus optional stable character UUID binding for a session avatar. The Jeep and trolley are independent of the character. |
| Ownership | Optional durable owner reference validated by an L2 transaction. Seat use and grant changes leave this reference intact. |
| Hierarchy and attachments | Authored parent for ordinary scene hierarchy. Runtime connections link named anchors and carry typed constraints and revisions. Seat occupancy, containment, towing and scene parentage have separate semantics. |
| Occupancy | Runtime relation keyed by object ID and stable station ID, linked to the occupying character UUID and live avatar binding. Enforce seat availability and character exclusivity as coordinator invariants. |
| Publication authority | Coordinator-issued grant scoped to world instance, session/principal, assigned character, object or subsystem, capability and authority epoch. Group publications additionally bind exact membership and group epoch. Order updates by sequence/tick within the current binding. |
| Physics execution owner | The authorized client or simulation node holds the execution assignment for the physical scope. Occupancy can exist without physics execution authority. One executor owns a coupled physical scope at a time. Other clients apply and interpolate canonical replicas. |
| Persistence | L0 carries transforms, velocities, animation and active occupancy or grants. L1 may recover explicitly approved stable points or settled object states. E.3 implements grounded-pilot recovery. L2 carries consequential ownership and authorized durable changes with their usual transaction and accounting guarantees. |

Do not fork object networking per character, vehicle or equipment type. Reuse snapshot, revision stamping, atomic batch staging and replica synchronization. A capability selects its state decoder and allowable mutation, while shared authorization and ordering checks remain mandatory. The existing protocol v3 pedestrian contract remains the maintained compatibility path. An eventual new message or changed row shape must be negotiated or explicitly versioned. Old peers cannot receive a shape they cannot validate.

## Functional stations

Use an object-scoped station ID such as `hangar-jeep/driver` in the design, with separate bounded wire fields for object and station identifiers. Each station definition specifies an object-local position and quaternion, entry and exit anchor IDs, a character pose profile, occupant eligibility, named control capabilities and their exclusive or shared rule, and the applicable AAA and transition rules. The live station relation records the current occupant and its associated control grants. Multiple stations can be occupied independently. Shared operation requires a capability-specific arbiter or a single execution owner for overlapping physics writes. The initial Jeep slice defines only its driver station.

A passenger station provides occupancy and the associated presentation pose. A crane operator station could provide a boom or winch capability without propulsion. Disjoint subsystem grants can coexist when their state domains and physical coupling policy allow it. A grant derives from the coordinator's station/capability policy, never from selecting an object in a publication message.

## Jeep lifecycle for the next slices

| Event | Coordinator decision and transaction |
|---|---|
| Unoccupied | `hangar-jeep` remains in the canonical registry at its last accepted state in this world instance. A released grant does not delete it. |
| Entry request | The client uses the local interaction intent and sends object/station identity plus the observed binding or revision. The coordinator derives the principal and character from the authenticated peer. Validate current character authority, configured object and station capability, occupancy, conflicting grants, interaction range and eligibility using an agreed bounded, coordinator-verifiable policy. Client-reported seat availability alone conveys no permission. |
| Entry commit | Stage the seat relation, change the character's locomotion authority, issue vehicle control and execution authority, and advance affected epochs atomically. Record mandatory security accounting before exposing a successful grant. Publish the resulting vehicle, character and relationship state at one canonical revision. An occupancy relationship can derive character pose from the seat while rejecting independent locomotion proposals under the occupied binding. |
| Driving | One authorized client uses the existing Jeep physics and publishes resulting vehicle and applicable occupant state. Validate session, credential and grant freshness, scope, expected members, finite bounded state, epoch, sequence/tick and revision before any shared mutation. Stamp and publish the complete batch. Apply existing pedestrian validation to pedestrians. Any future vehicle plausibility checks are a separate policy layer. |
| Voluntary exit | Verify occupant and vehicle binding, current movement/support policy and an eligible exit anchor. Stage exit pose, release occupancy and vehicle authority, advance epochs, restore pedestrian locomotion and retain the last accepted Jeep state. Publish once. A denied exit preserves the prior state and grant. |
| Concurrent entry or stale driver | Serialize the transition in the canonical coordinator. Re-check current seat/grant expectations at commit. At most one wins the exclusive driver station. An old grant, epoch or world instance cannot publish after release or handoff. Atomic denial leaves all rows at the prior revision. |
| Disconnect, crash, suspension, revocation or withdrawal | Fence the affected control binding before further publication. Release grants and occupied station together through one bounded cleanup path and emit the required accounting. Keep the Jeep's last accepted state with execution suspended or quarantined pending a safe recovery decision. Use a grounded safe character return or defer respawn if no safe position can be verified. A moving vehicle requires a recovery policy or authorized executor handoff before reactivation. |
| Coordinator restart | Start a fresh world instance. Restore authored standalone objects and supported L1 grounded-pilot recovery. Discard active seat relationships, sessions and grants. Re-admit through AAA. Jeep restart recovery requires a later approved checkpoint and safe placement policy. |

The existing group registry needs an explicit change before it can batch a Jeep with a session avatar. Scope that change to a verified eligible member type and binding, rather than granting arbitrary grouping rights. For isolated development, prove atomic entry and exit, exclusive seat claims, and cleanup before accepting the first vehicle movement publication. Gate later movement on client physics integration, ordered complete batches, stale-authority denial and replica convergence.

## Coupled simulation

Kara Voss, the Jeep and ATAT-773 keep separate identities. A future coupling transaction establishes explicit named anchor relationships, a versioned membership set and scoped execution authority at one revision. Validate relationship type, current grants, acyclic hierarchy where applicable and exact membership. One executor computes the combined client-side physics, hitch geometry, occupant transforms, inverse kinematics, articulation and contact response. The coordinator validates authorization and structural/order invariants and publishes the coupled state atomically. Releasing a coupling keeps each object's identity and last accepted pose while fencing the old group epoch. Restart recovery of a physical assembly requires a separate policy for valid placement and coherent persisted relationships.

### Integration decisions for B and C

Use the existing local Jeep station and entry anchors as authoring inputs. Resolve the interaction range using the last accepted canonical avatar pose and Jeep pose. A bounded clearance or support predicate can establish eligibility without running a second Jeep physics simulation. Before movement is enabled, decide which predicates coordinator data can verify and which require a trusted simulation-node result. If an exit cannot be safely established, keep the occupancy relationship for a voluntary request or quarantine it during abnormal teardown. Revocation still fences control immediately.

For a new seat transaction, prevalidate the complete delta and prepare any required durable security accounting before publishing an accepted decision. Keep the live mutation on the same coordinator execution path with no await between the final eligibility check, state swap, revision stamp and queueing. Retain the existing fail-closed treatment of accounting or connection failure. Future targeted coverage should exercise an occupied-seat conflict, a stale entry or exit revision, unauthorized vehicle updates, both directions of the locomotion-to-seat transition, disconnect and explicit withdrawal, replication to a late joiner, and atomic rejection of an incomplete group publication.

## Occupancy and authority state machines

The coordinator serializes requests against the live world instance. Entry and exit requests are intents evaluated against canonical state. Their handling does not require a provisional seat state visible to other peers.

| Station occupancy | Event and guard | Result |
|---|---|---|
| Vacant and eligible | Entry request passes current character lease, station policy, reachability, support, vacancy and conflict checks | Occupied by the bound character. Transfer the character locomotion and vehicle control bindings in the same commit. |
| Vacant and eligible | Request fails eligibility or loses a race | Remains vacant or reflects the earlier winning commit. Return a denial without granting authority. |
| Occupied | Same occupant requests exit, with an approved supported and clear exit | Release the seat and driver grant, restore the character's pedestrian binding and return the vehicle to vacant. |
| Occupied | Exit is obstructed or the vehicle is moving outside the exit policy | Retain occupancy and existing authority. |
| Occupied | Session loss, policy denial or grant withdrawal | Clear the seat and fence the grant in one revision. Mark the vacant vehicle unavailable for entry when recovery is required. |
| Vacant, recovery required | An authorized recovery path establishes a safe vehicle/character state | Return to eligible vacancy. The initial network slice leaves unsupported recovery cases fenced for review. |

| Simulation authority | Transition | Publication rule |
|---|---|---|
| Unassigned | Authorized atomic entry issues a fresh grant ID and advances epoch | Accept only from the bound active producer for the granted capability. |
| Assigned | Complete state proposal passes checks against the current world instance, holder, grant, capability, epoch and sequence/tick | Apply once and publish one revision. Preserve the grant and epoch. |
| Assigned | Successful exit, suspension, explicit withdrawal, timeout or disconnected session | Revoke, advance the affected epochs and release or quarantine the physical scope as appropriate. Old publications fail even if they are already queued on the prior transport. |
| Revoked or unassigned | Another eligible character acquires authority after a valid transition | Issue a new grant and epoch. Reinitialize ordering within the new binding. |
| Any | Coordinator restart | Create a fresh world instance with empty executable grants. Authenticated reassignment establishes a new binding before publications can resume. |

Concurrency tests must exercise competing entry requests against the same observed revision. A duplicate request under an unchanged binding must never issue a second grant or duplicate terminal accounting. Ordinary exit and unexpected termination share the release invariant even when their placement policies differ.

## Client and coordinator responsibilities

| Area | Authorized simulation client or node | Coordinator |
|---|---|---|
| Interaction | Displays candidates from authored and replicated state and submits entry/exit intent | Resolves identity from the peer and checks eligibility against the current world and station state |
| Physics | Computes locomotion, Jeep traction, propulsion, steering, braking, wheel and suspension movement, terrain contacts, collision response, occupant transforms, IK, articulation, hitch geometry and future aircraft or suspended-load dynamics | Keeps canonical accepted state and the qualified pedestrian validation/remediation. Vehicle publication requires structurally valid state and current authorization. Any future plausibility gate is separate from the physics solver |
| Publication | Produces typed state for the granted object or complete coupled membership | Validates schema, ordering, exclusivity, epoch and relationships, then atomically advances the canonical revision and replicates |
| Remote presentation | Applies committed snapshots and batches, interpolates accepted state and displays occupants using station anchors | Supplies canonical relationships, timestamps and revision boundaries |
| Lifecycle | Stops local control on release or revocation and reauthorizes on reconnect | Holds authority, enforces AAA and durable security accounting, fences revoked producers and owns checkpoint/restart policy |

## Persistence classification and recovery policy

| Class | Data | Storage and recovery policy |
|---|---|---|
| L0 | Exact transforms, linear/angular velocity, steering, wheel spin, suspension, animation and IK, occupant transforms, occupancy, active grants and transient control state | Keep in registry/client memory as appropriate. Keep routine physics-state reads and writes in memory and retain the existing AAA generation probes and mandatory accounting. A restarted world instance discards session identity, occupancy and active authority. |
| L1, supported now | Safe grounded-pilot location | Retain E.3's canonical-character key, safe placement checks, dirty batching and transactional startup read. |
| L1, M26.3.1D | Parked vehicle position and attitude | Checkpoint only an approved stopped, stably supported, non-coupled placement, keyed by stable object ID within the world/store scope. Restore the last compatible safe placement with control unassigned. Use authored fallback or quarantine when the checkpoint is invalid, obstructed or incompatible with the layout. A crash during unsupported motion can recover the last approved parked placement rather than the last L0 sample. |
| L1, later equipment slices | Fuel and battery condition, equipment condition and recoverable placement | Define stable equipment IDs, validated bounded state and valid placement predicates. Persist recoverable observations through the existing dirty-generation mechanism. Assign consequential consumption, repair or installation events to L2 when loss or duplication would change gameplay entitlements. Coupled placement requires coherent restore of the full supported assembly. |
| L2 | Ownership, inventory, permanent modifications, consequential repairs, durable attachments and quest completion | Validate permission and idempotency and commit the durable record before acknowledging the consequential transition. A durable attachment names objects, compatible anchors and relationship data. A temporary simulation group has a separate epoch and lifetime and cannot authorize a group after restart. Mandatory AAA accounting keeps its existing durability. |

## Persistent characters

Permanent character UUIDs are independent of session-scoped avatars and principal or credential IDs. Today, the peer holds a character lease and the registry removes its transient avatar when the session ends. The grounded recovery checkpoint uses the permanent UUID. Future independent character presence should use an independently instanced character object in the same registry, with persistent identity, approved recoverable location and condition where appropriate. Human-controlled, AI-controlled and inactive modes are runtime controller assignments on that object. A handoff to a human or simulation node must fence the prior grant and create a new epoch. An inactive character can remain a visible canonical object without an active publication grant. AI execution and persistent autonomous behavior remain future work.

## Wire compatibility decision for review

Protocol v3 validates exact message field sets and only exposes network gameplay publication for pilot state. The existing `changes` message atomically applies a complete batch of object rows and can serve as the semantic model. It carries neither a typed station relationship nor a typed vehicle dynamics publication today.

For B, plan explicit station intent messages for entry and exit, a correlated outcome to the requesting client, and a revisioned server batch containing affected object projections, occupancy and changed binding metadata. An intent identifies the target object and station and the observed revision or binding. Resolve the character from the authenticated session. Cap records and IDs under the existing framing and ingress budgets. Replicas validate and apply the whole transition before rendering it. Preserve snapshot-before-delta ordering for late joiners.

For C, plan a bounded vehicle/group publication containing the world instance, grant or group binding, epoch, sequence and tick, and typed component updates for the exact required members. The coordinator must validate all members before publishing a single accepted revision. Route correction and resynchronization through scoped mechanisms that distinguish pedestrian and vehicle state. The existing pedestrian acknowledgement and correction semantics remain intact.

Prefer an explicit next wire version for the vehicle-capable slice unless integrity-preserving feature negotiation is approved. A v3 peer must continue to receive the existing v3 shapes, or the handshake must reject incompatibility before gameplay. Never put new fields or vehicle state into a v3 record that its existing validator interprets as pedestrian state. Align any version decision with the authored catalog/projection fingerprint and test mixed-client handshake behavior.

## Implementation stages for engineering review

| Stage | Proposed work and gate |
|---|---|
| M26.3.1B | Introduce the object-scoped station definition and canonical occupancy relation on the existing registry. Map the approved Jeep driver station to the local `DriverSeat` and `Entry.L/R` and `Exit.L/R` anchors. Agree the protocol compatibility and eligible entry/exit predicates. Stage seat, lease, scoped grants and epochs together with mandatory accounting and one replica revision. Route voluntary and abnormal release through the same invariant checks. Verify concurrent entry, duplicate intent, stale grant and epoch, unauthorized requests, unsafe exit, disconnect/crash, suspension/revocation and live replica and late-join convergence. Keep the initial Jeep stationary in B so the transitions can be verified independently. |
| M26.3.1C | Connect the existing Jeep physics controller to the staged grant and typed publication path. Add remote rendering of canonical Jeep movement and occupied-driver state. Verify exclusive control, replica convergence during movement and handoff to another authenticated character after safe exit. The Jeep remains at its final accepted position in the running world after both peers depart. |
| M26.3.1D | Extend L1 dirty tracking and the startup snapshot to approved parked placements. Verify compatible restore, orderly shutdown, abrupt restart and safe fallback, with fresh world/session/grant identities. |
| M26.3.2 | Author and validate Jeep–ATAT-773 attachment and detachment. Use the same grouped publication and client-owned coupled physics. Verify incomplete, stale and conflicting group proposals, visual convergence and authority release. Durable attachment persistence requires separate transaction and restart policy. |
| M26.3.3 | Add TC-167's applicable functional positions and typed flight state through the same grant/publication contract. Approve flight-specific transfer, safe exit, lost-executor and recovery policy before accepting an airborne handoff or checkpoint. |

The review must settle B's exact station and grant representation, capability conflict rules, bounded entry and exit predicates, occupied-avatar batch membership, replay and compatibility policy, and mandatory accounting boundaries before implementation starts.

## Graphical acceptance plan

Use two authenticated graphical clients with distinct authorized characters on an isolated shared world. Capture the identity of `hangar-jeep`, canonical revisions, station bindings and the replicas shown by each client.

1. Both characters enter and observe the same Jeep object.
2. Character A enters the driver station. Character B sees the seat occupied and receives a denial when trying to take it. Verify the denial leaves the canonical revision and grant unchanged.
3. A drives around the airport. B observes synchronized Jeep movement and occupant state. Compare accepted and applied revisions and transforms at controlled sample points.
4. A parks and exits safely. The Jeep remains at the accepted parked position, and A has fresh pedestrian authority.
5. B enters and drives that same Jeep. A observes its movement. Submit a stale publication from the prior A binding in the isolated acceptance harness and verify rejection and unchanged canonical Jeep state for that proposal.
6. Both characters disconnect. Verify the Jeep still exists in the running world, the driver station is vacant, and no active control grant remains.
7. After D, restart the coordinator after a completed parked checkpoint. Re-admit clients and verify the same Jeep ID and compatible parked placement. Confirm the world instance and any new grant differ from the prior bindings.

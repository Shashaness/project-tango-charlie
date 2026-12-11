# SPA2.1 — Camera policy and pedestrian animation parity

Bob's Oven now uses an unrestricted pedestrian-camera boom. Kara's physical collision, indoor movement permissions, and authoritative room prediction remain independent of the camera. Indoors and outdoors, the same locomotion selector drives Kara's Walk, Run, Turn and Idle clips. [SPA2 movement contract](SPA2_UNIFIED_PEDESTRIAN_MOVEMENT.md)

## Workspace and preservation

The primary workspace remained on `local-work/building-arch-original` at `db2685a5d6f3779b4ce92c74ce8f0006d4767a56`. The starting inventory recorded 46 tracked modifications and 134 untracked paths, including the accepted SPA2 work and owner-local changes. All 112 SHA-256 fingerprints matched afterward, covering assets, terrain, campaign saves and LFS attributes. No production Blender or GLB files were changed.

## Verified causes

- The indoor camera called the exterior boom sweep through the room's physical floor object. That sweep samples every 0.10 m and used the floor outline to reject the camera sphere. The camera contracts immediately when an obstruction appears and eases outward when the obstruction clears. At the legacy bakery entry, a 4.5 m selection varied from 0.50 to 4.30 m during a scripted orbit. Near the east physical boundary, the old boom reached 0.30 m, which is below the existing first-person threshold of 0.35 m. The room renderer then skipped the local avatar draw altogether.
- Indoor Q/E already produced lateral physical motion and could set Walk. The room renderer also recreated the animation player on every draw and supplied total room elapsed time to the newly started clip. That path could sample a moving gait, but it discarded the transition state and reused a room-wide phase for every clip. Exterior Kara used a persistent player with elapsed deltas. The first-person hiding and different playback path are verified discrepancies. The audit cannot attribute every owner-observed frame to either discrepancy alone.

## Implementation

[CameraObstruction](../game/camera_policy.py) separates presentation policy from [PedestrianSpace](../game/player_control.py). Geometry-aware [PedestrianCamera](../engine/pedestrian_camera.py) still uses the existing obstruction sweep and unequal contraction and extension behavior. Bob's Oven configures unrestricted mode in [BuildingDefinition](../game/building_definitions.py); that mode uses the selected boom distance without querying the floor, walls or furnishings. Deliberate zoom keeps the existing easing and 0–8 m limits, and the eye, yaw, pitch and orbit still track the pilot normally. A deliberate near-zero zoom still selects eyes mode. An enclosed room can select geometry-aware mode and supply a separate obstruction query to [BuildingMode](../game/building_mode.py). The current floor object supplies support and foot collision only. The camera field is excluded from the network compatibility hash.

[PedestrianPrediction](../distributed/reconciliation.py) uses the existing [animation selector](../game/pedestrian.py) on the movement actually produced by each fixed step. Forward, reverse and both strafe directions select Walk when Kara is moving. Turn still reflects turning, while a stationary blocked strafe, an exhausted prediction window and a conversation hold select Idle. A render between physics steps retains the current clip. Replaying or correcting a pose does not itself choose a walking clip.

The [room renderer](../engine/building_renderer.py) retains one existing animation player per visible actor identity and authority epoch, with a separate local playback identity. It advances by frame deltas, using the normal 0.12 s clip fade. It releases obsolete playback records on room exit or actor departure. [PilotAsset](../engine/pilot_asset.py) can apply the active actor's animation layer while preserving independent clip clocks on a shared skin. Meshes, textures, clips and the existing animation engine are reused. Camera visibility affects drawing, so intended first-person zoom still follows the existing avatar-visibility policy.

## Exterior running and jumping

A flat-support replay compared the current controller with the pre-SPA2 implementation from the primary branch's HEAD. Running matched every sampled position and velocity over 120 fixed steps, with a first-step horizontal speed of 0.835752 m/s, steady speed of 6.0 m/s and 5.6910 m traveled in one second. The stationary jump matched at a 1.3566 m peak and landing on step 127. The native automated walkthrough also verified the Run clip, taking off, reaching approximately 1.357 m above takeoff, and landing normally. No running speed, acceleration, jump impulse or gravity changes were needed.

The player GLB supplies Idle, Walk, Run, Turn and Seated. A stationary jump retains the existing Idle clip over physical airborne movement. A dedicated authored jump clip remains a future asset decision.

## Native walkthrough

The scripted macOS walkthrough used the primary workspace, its owner-local assets, real keyboard input paths and deterministic Bob on loopback TLS. It verified exterior and interior walking, strafing, turning and stopping. Foot-joint matrices changed while the active clip was Walk in both strafe paths. The selected 4.5 m boom measured 4.500 m throughout rotation, including across the physical floor boundary and the plan-view footprint of furnishings. Kara stopped at the physical wall while the camera could extend past it.

The same run approached a walking Bob, confirmed that he stopped and faced Kara, exchanged two deterministic turns, then verified that he resumed his activity and Kara exited normally. Exterior scene counters remained unchanged while inside. The capture directory is `/tmp/ptc-spa21/native-final`. The automated zoom-limit checks separately exercised both endpoints. Owner-operated graphical acceptance is pending.

## Regression results

All 57 focused camera, character, movement, spatial and conversation tests passed. The complete applicable offline suite ran 745 tests across 71 modules on macOS. It passed 742 tests with three established owner-local fixture exceptions. The shipped-model inventory sees the undeclared AGU-243 export, and the Arrival map and hangar ceiling mesh assertions expect the published hangar fixture. Those assets and assertions were preserved. Ruff and whitespace checks passed. Nothing was staged, committed or pushed. No external credential file or live provider was used.

## Multi-level interiors and SPA2.2

Interiors can grow into large, connected, dungeon-style spaces containing multiple rooms, stairs, ramps, mezzanines, basements, ceilings and vertical transit. Reuse the SPA1 reference-frame contract and SPA2 pedestrian kernel. Rooms and levels can be authored navigation regions in the same static frame where geometry is continuous. Moving elevators need explicit platform state and a later moving-frame or attachment policy. A floor's name does not establish frame ownership.

| Authoring element | Proposal |
| --- | --- |
| `floor` | Primary support surface, normally associated with the starting level. |
| `floor.*` | Additional support surfaces. Use actual geometry and authored transforms for support elevation. A numeric suffix carries no physical elevation or logical level number. |
| Entry | Preserve explicit entry and portal anchors, with position, orientation and a validated reachable support surface. |
| Stairs, ramps, walls and ceilings | Evaluate semantic roles or an explicit manifest mapping. Collision must come from approved geometry and transforms. No new asset naming requirements are active. |

The current networked `LevelSpace` is one constant support elevation with 2D capsule-expanded footprints. It cannot distinguish an overhead ceiling from a walkable support surface, or resolve which of two stacked floors a capsule stands on. Keep indoor run and jump disabled until these milestones are verified:

1. Author and validate a versioned 3D collision projection with capsule-clearances, explicit entry supports, wall and ceiling queries and stacked support surfaces. Separate walkable slope and step-height rules from obstacle collision. Include stair and ramp cases.
2. Supply the same bounded sweep, support and head-clearance queries to coordinator and predictor. Restore grounded state and vertical velocity through the existing frame and epoch fence. Verify takeoff, landing, falling, low ceilings, stairs, slopes and obstructions under replay and delayed acknowledgments.
3. Add authorized higher-speed movement only after clearance and collision parity pass. Enable jumping independently once vertical sweep and landing validation work. Keep movement permits scoped to the environment.
4. Expand navigation into multi-level connectivity as a subsequent step, using authored anchors and verified transitions. Validate elevator transfers only after the moving-platform authority contract exists.

## Owner acceptance

In each terminal, enter the primary workspace and use the existing disposable local runtime provisioned as described in the [BOB2.3 launch instructions](BOB2_3_IN_GAME_CONVERSATION.md#exact-owner-launch-commands).

```sh
cd "$HOME/Desktop/Project Tango Charlie"
source .venv/bin/activate
unset OPENAI_API_KEY
export PTC_RUNTIME="$HOME/.ptc/bob-development"
```

Start the coordinator with existing checkpoint state, then start Bob and Kara in separate terminals:

```sh
python server.py --bind 127.0.0.1 --port 7766 --tls-config "$PTC_RUNTIME/server/tls.json" --identity-store "$PTC_RUNTIME/identity.sqlite3" --checkpoint-store "$PTC_RUNTIME/world.sqlite3" --location-checkpoint-seconds 5
python -m distributed.autonomous --character NPC-007 --provider deterministic --port 7766 --tls-config "$PTC_RUNTIME/client-2/tls.json"
python client.py --host 127.0.0.1 --port 7766 --tls-config "$PTC_RUNTIME/client/tls.json"
```

Outside, strafe with Q and E, run with Shift+W and jump with Space on clear ground. Verify acceleration, takeoff and landing. Inside, leave the wheel at a chosen zoom and walk toward the floor boundary and furnishings. Drag through a full orbit, then zoom in and out through the existing range. Check that the camera does not retract on its own and that Kara's feet animate while strafing at a visible third-person distance. Verify that she stops at the wall, then use T to talk to Bob, end the conversation and exit normally. Close Kara, stop Bob, then give the coordinator time to flush its final checkpoint.

SPA2.1A addresses the owner-reported post-conversation input lock using per-key quarantine. [Conversation control restoration](SPA2_1A_CONVERSATION_CONTROL_RESTORATION.md)

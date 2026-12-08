# WCR.1 Bob's Oven building mode

Bob's Oven runs as an independent gameplay mode in the existing window. The building proof of concept is implemented. Bob's authored character is integrated. Owner graphical acceptance and the chair and activity marker remain open.

## Runtime asset availability

The code review candidate holds `assets/models/buildings/bakers_shop.glb` and
`assets/models/characters/baker_bob.glb` outside Git pending asset redistribution
approval. Both files are required for Bob's Oven. Without either file, room
preparation fails and the doorway reports that the building is unavailable.
The gameplay, authoring and graphical verification below used local copies.

## Asset audit

Read-only Blender inspection and GLB inspection agreed on the eight mesh objects and five activity empties. Neither original asset was changed.

| Asset component | Observed contract |
| --- | --- |
| Blender and runtime files | `assets/blender/buildings/bakers_shop.blend` and `assets/models/buildings/bakers_shop.glb`. Blender Z-up exports to glTF Y-up. The runtime uses the GLB in meter scale with its authored node transforms. |
| Meshes | `floor`, `door`, `walls`, `ingredients_shelf`, `water_reclimation_unit`, `bobs_oven`, `bakers_counter`, and `bakers_table`. There are six authored materials and 18 embedded images. The building renderer samples the six assigned base-color images. The floor and door use the default material. |
| Floor | Authored cube translated to approximately (-0.060, -0.085, -2.385) and scaled by (3.525, 0.080, 3.525). Its upper surface is approximately Y=-0.0054 m. Its horizontal interior extent is about 7.05 m square. |
| Door | Named mesh centered at local (3.380, 1.388, -0.294), with its thinnest dimension along X. The door uses the +X side for the exterior portal. The room loader verifies the placed mesh center against the shared portal projection. |
| Walls | Only the mesh at the explicitly configured `walls` node is excluded from the interior render list. The exterior includes the walls and the entrance door. |
| Furnishings and empties | Five empty nodes, `table`, `ingredients`, `water`, `oven`, and `counter`, each parent its corresponding furniture mesh. The activity controller reads the world transforms of the empties. They add no visible geometry. Neither the chair mesh nor the `chair` empty exists in the current Blend or GLB. |
| Bob | The latest authored source is `assets/blender/characters/baker_bob.blend`. The SDK 1.2.0 working copy is `assets/blender/characters/baker_bob_prepared.blend`. Bob's Oven uses `assets/models/characters/baker_bob.glb`. |

Bob's Oven has stable identity `bobs-oven`. The isolated development placement is (386, 0, 4475) with heading 0°, near the existing Arrival network spawns. The exterior door is at approximately (389.380, 1.388, 4474.706), with the approved exit at (390.350, 0, 4474.706). These values are in the reusable building definition. The interior entrance transform is calculated from the authored door and inset toward the floor center. The exterior shop is rendered independently of the existing authored Arrival environment extraction. This slice supplies interaction clearance and interior floor containment. It leaves exterior shop wall collision and furniture collision for a later pass.

## Bob character export and integration

The SDK 1.2.0 preparation operator applied the mesh transforms and reduced the counts of unnormalized vertices (2,247) and vertices with more than four positive deform influences (430) to zero. All 2,889 vertices retained deform weights. The prepared copy preserves the 19-joint hierarchy, Action tracks, UVs, material and packed textures. The original Blender file's SHA-256 matched after preparation and export.

The GLB passed the SDK validator and the existing `PilotAsset` loader. It has one mesh primitive, one skin with 19 inverse bind matrices, and three embedded PNG resources for base color, normal and combined metallic-roughness.

| GLB clip | Duration | Bob's Oven usage |
| --- | ---: | --- |
| Idle | 14.4 s | Standing at an activity marker |
| Walk | 0.8 s | Moving toward a marker at 1.3 m/s |
| Run | 0.6 s | Unused |
| Turn | 0.5 s | Unused |
| Seated | 0.5 s | Unused |

Bob and the interior player have independent skin and OpenGL mesh and texture resources. They use the existing character rendering path.

A scripted native OpenGL run used the normal doorway interaction to enter, exit and re-enter the shop. Bob walked to `water` and back to `table`, playing Walk in motion and Idle at the destinations. The room, controller, character assets and GPU allocations were reused on re-entry. Exterior update, submission and traversal counters stayed flat during both interior visits. The captured poses showed no obvious skin deformation. Sampled soles sit roughly 1.6–2.3 cm above the floor, and Bob's straight-line path passes close enough to the table for occasional overlap.

## Bakery materials and HUD

The exterior shell and every furnishing below are mesh primitives inside the same `assets/models/buildings/bakers_shop.glb`. All eight mesh primitives have valid `TEXCOORD_0`. The six assigned materials reference 4096 × 4096 embedded PNG base-color images via valid glTF texture and sampler indices. Their sampler uses linear magnification, trilinear minification and repeat wrapping.

| Runtime mesh | Assigned material | Base-color texture index |
| --- | --- | ---: |
| `walls` | `Material_0` | 1 |
| `ingredients_shelf` | `Material.001` | 4 |
| `bakers_table` | `Material.005` | 16 |
| `water_reclimation_unit` | `Material.002` | 7 |
| `bobs_oven` | `Material.003` | 10 |
| `bakers_counter` | `Material.004` | 13 |
| `floor`, `door` | Default, no assigned material | — |

The prior building path validated texture metadata and deliberately used only base-color factors. Bob and Kara already decoded and sampled embedded base color. The shop now shares their image decoder and texture uploader. Its static shader samples the assigned base-color texture and applies the material's factor and existing lighting. Other PBR maps are ignored. A primitive without a base-color map uses its material factor. Exterior and interior share uploaded textures for the common GLB.

The exterior bakery previously drew after the navigation HUD and could paint over its pixels. The exterior renderer now submits the bakery before HUD overlays. The HUD draws with depth testing and depth writes disabled, restores both states, and scopes glass blending to its overlays.

For the rebuild, assign an opaque Principled material to each surface that should show texture, including the `floor` and `door` if desired. Connect an image texture to Base Color, unwrap the mesh in its first UV set, and export as glTF Binary with embedded PNG or JPEG images. Bake procedural base color to an image before export.

## Interior rebuild contract

- Keep `floor`, `door` and `walls` as uniquely named mesh nodes. The floor needs horizontal, unsheared axes. The loader uses its local X/Z bounds and top surface for walkable space. The interior entry is offset 0.9 m from the door toward the floor center. While the same GLB serves the exterior, preserve the authored door origin, which projects to the approved exterior portal within 2 mm.
- Keep the uniquely named mesh-free activity empties `table`, `ingredients`, `water`, `oven` and `counter`. Their exported world X/Z coordinates are Bob's destinations. Place each at a distinct reachable standing spot at least one avatar radius (0.30 m) inside the floor bounds. The controller sets Y from the floor surface. The existing empties are parented to their furnishings, so check their world positions after updating the meshes or transforms.
- Preserve meter scale and the Blender Z-up to glTF Y-up export convention. The loader looks up the activity empties by name. Furnishing mesh names in the audit above are scene conventions and the controller uses the empties for destinations. A future seat needs a chair mesh and an authored `chair` empty. The current activity loop has no seated state.

## Mode and renderer ownership

`GameplayModes` controls selection, initialization, suspension, activation and resource lifetime. `NormalMode` delegates to the existing application update and renderer. `BuildingMode` owns a local walking pose for the same player, an independent camera, its own room and door selection, a floor collision policy and one NPC activity controller. The exterior pilot, inventory, quests and campaign remain in the same application. The input and graphics context stay shared. Only the active gameplay mode receives frame updates and renderer submissions. The indoor renderer uses its own shader pair, lighting and background. Its draw list contains the seven qualified shop meshes and up to two animated character draws. Exterior shop geometry submits before the HUD.

Asset preparation runs on a background worker. GPU creation uses the window's current context on the main thread. Entering while asset preparation is pending shows destination text in the window title and an indeterminate progress bar. Caching avoids a loading delay on repeated visits. A failed CPU load or GPU initialization leaves NORMAL active, with a status message and no portal request. The room, Bob controller and mesh allocations are reused between visits. Closing the window releases these resources with the graphics context still current.

The floor converts candidate positions into the authored cube's local frame, then checks the inset rectangle using the avatar's radius in scaled axes. It uses the transformed upper surface for support and permits horizontal rotation and nonuniform axis scale. Pitched or sheared floors fail validation. The existing walking and jump controller handles locomotion. Bob's controller selects a different authored marker, moves at 1.3 m/s, faces its destination, uses Walk in motion and idles for one to two seconds between destinations. Only BUILDING frames advance Bob. The actor does not perform work, avoid furniture or write persistent AI state.

## Network authority

Protocol remains v4 with compatibility contract revision 3 and a catalog fingerprint that includes building definitions. A coordinator and client must use the same contract. The existing registry includes the exterior shop as a static portal. An occupied interior is represented by the optional `building` field on the existing avatar row. It carries no independent exterior simulation authority. The replica validates the portal identity and removes indoor avatars from exterior presentation.

- `building_transition` carries `world_instance`, `building`, `epoch`, `request`, and `entering`.
- `building_result` correlates by `building` and `request`, with `accepted`, `code`, and `revision`. The atomic avatar row precedes its accepted result.
- The coordinator checks the authenticated character lease, current world and epoch, station and recovery conflicts, canonical grounded exterior approach, and doorway clearance. It records the transition before committing it. It derives the only exterior return destination from the approved definition and grants a fresh pedestrian epoch. Recovery to the exterior uses the existing safe placement policy.
- Inside, the local exit-door interaction checks facing and reach. The coordinator validates the current building binding and the approved exterior destination. Indoor coordinates are never sent. Server-derived proximity to the interior exit is deferred with shared interior simulation, so a valid indoor occupant can request their building's fixed return point. No client-supplied teleport destination is supported.
- The same session keeps sending pings and remains subject to lifecycle and AAA checks. Own and remote clients stop sending or displaying exterior movement for an interior avatar. The scope is available through the mode's location context for future world transactions. Purchases, inventory mutations, quest transactions and shared interior NPC state are outside this milestone. The accepted grounded-pilot and parked Jeep recovery contracts retain their previous scope.

## Verification

- Broad run passed 115 tests covering building logic, 20 authenticated round trips, station authority, replication, reconciliation, recovery, persistence, resource limits, TLS, lifecycle, and identity. An indoor client continued receiving heartbeat replies while exterior pose publication stayed at zero. The observer saw the correct canonical building and a fresh exterior authority after exit.
- A final focused run passed 18 building, Arrival interaction and quest tests. The rendering test checked eight exterior mesh submissions, seven interior submissions and one upload per shared primitive.
- A separate 20-cycle native OpenGL run reused the same room, Bob controller, static meshes and actor mesh handles throughout. The exterior dispatch counters stayed flat on every interior interval.
- Standalone regressions had 97 passes and one failure. `test_arrival_layout.ArrivalLayoutTests.test_map_is_current` compares the checked-in map with the larger, unrelated modified Hangar bounds. The previous Hangar audit isolated this same mismatch. The map and authoring files were preserved.
- A scripted native OpenGL run on Apple M3 Pro processed 120 interior frames at an observed median 8.29 ms per frame. Room preparation and first graphics resource initialization took 976 ms from submission in this run. Exterior update, renderer submission and traversal counters each remained fixed at three throughout the interior sample. Interior primitive submissions reached 1,080. These are smoke measurements with normal display synchronization. They do not constitute a performance qualification.
- `PTC MODE` logs include the active mode, building ID, renderer, active object count, cumulative exterior update, frame submission and traversal counts, interior updates and mesh submissions, current frame time and FPS, room preparation time, outgoing pedestrian updates and heartbeat replies. Compare counter deltas when validating isolation.

## Manual acceptance

1. Launch `.venv/bin/python main.py --world-manifest assets/worlds/arrival/world.json --enemies 0`. Confirm the existing exterior walking, driving and flying controls. In Arrival, make your way to the shop near X=386, Z=4475. Network mode starts you closer to this location.
2. Approach from east of the door and face west. The window title shows the T entry prompt. Press T to enter. A responsive loading bar appears if preparation is pending.
3. Confirm that the floor, door and available furnishings remain visible and that the shop walls and all exterior geometry disappear. Check movement and jump, then walk toward each of the four boundaries. Watch Bob approach different markers and idle between walks.
4. Approach and face the inside of the door, then press T. Verify the exterior camera, pose outside the entrance, inventory and quest state. Re-enter and check mode counters and stable scene resources.
5. For network verification, provision disposable local TLS and launch the existing coordinator and client from the repository root. Use an environment with the existing graphics and TLS dependencies and the ephemeral port shown in the coordinator's READY line.

```sh
ptc_tls="$(mktemp -d)"
.venv/bin/python -m tools.ptc_local_tls "$ptc_tls"
.venv/bin/python server.py --tls-config "$ptc_tls/server/tls.json" \
  --identity-store "$ptc_tls/identity.sqlite3" --bind 127.0.0.1 --port 0
```

In another terminal, set `PTC_TLS_DIR` to that directory and `PTC_PORT` to the printed port, then start the graphical client.

```sh
.venv/bin/python client.py --tls-config "$PTC_TLS_DIR/client/tls.json" --port "$PTC_PORT"
```

Verify that movement sends stop indoors while pings continue, the avatar acquires the building scope, and the same avatar and session regain exterior movement. Owner acceptance is pending. Seated activity awaits a chair and marker.

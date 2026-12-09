# BSDK3.1 — Authored Building Runtime Vertical Slice

## Approved support-height revision

The latest files in `~/Desktop/PTC Building Review/` were opened and inspected read-only. The original and first corrected audits below are historical.

| Final owner input | SHA-256 |
| --- | --- |
| `bakers_shop_bs2_review.blend` | `a9a2b59ccca023a5138aac7bf9701cba212d0e99981e587c5d32eb4c227a5928` |
| `bakers_shop_bs2_review.glb` | `6b554f3aefe0602cc50ed3a8cb80bc4e918fa282b44258e6dcb3ec8cac48aae2` |

Blender 5.0.1 reported zero structural errors. All 27 Blender and GLB nodes matched in semantics, hierarchy and mesh/empty type. The seven proxy corner sets matched within 0.27 µm. Both exterior anchors are at Y = 0 in runtime coordinates and passed Arrival’s authoritative spawn check at their actual exported positions. The interior anchors are at Y = −0.005385 m and within 0.45 µm of support. Horizontal endpoints and headings match the previous revision. The five exterior proxy segments join at all four corners. The opening is 1.521 m wide and leaves 0.398 m of entry clearance and 0.225 m of exit clearance beyond the pilot radius along the authored traversals. Arrival terrain is level under the outside endpoints and wall proxies. The room navigation check blocks sampled crossings through both furnishings and finds routes to all five workstations.

The solid exterior presentation at the doorway is intentional. The current presentation draws the closed split doors, then the authorized transition changes frames. Animated door geometry is deferred.

### Staged package and authority

The local staged package is `cache/bsdk3.1-approved/manifest.json`. Its SHA-256 is `05593fee51b8d1aec7cbd268af3c42b7b7350728839ec7183098100a19cb93d3`. The sibling `building.glb` is byte-identical to the final export. Git ignores this cache. The production bakery was preserved.

The compiler derives visibility scopes, floor bounds, furnishing obstacles, workstation IDs, the portal poses, and the rectangular exterior wall ring from the semantic tags. It checks supported floor and endpoint heights, doorway sweeps, corner continuity and routes before writing the manifest. Client, coordinator and deterministic Bob opt in through `PTC_BUILDING_MANIFEST`. The manifest and GLB digest participate in runtime compatibility. The base Arrival collision export is verified before the same wall overlay is applied to prediction and coordinator validation. Legacy startup stays available with the variable unset.

A separate static authority boundary closes ordinary outdoor movement across the physical opening. The **T** interaction targets the exterior side of the boundary, validates the approach, and uses the existing authenticated frame change and epoch fence. The inside direction and exit orientation come from the authored arrivals. Renderer lists use the semantic scopes and omit proxy meshes. Inside uses the existing room navigation, Bob activity runtime, unrestricted camera policy and conversation control generation.

The compiler currently supports one axis-aligned, single-level room, a rectangular floor and wall ring, one logical portal and separate box proxies. Animated doors, rotated placements, multi-level rooms and use of this package in disconnected single-player are deferred.

### Verification results

- In the native exterior, walking and running stopped at the authored east wall. Running through the physical doorway opening stopped at the separate permission boundary. Client and coordinator positions agreed exactly in all three trials. [Closed exterior](/tmp/ptc-bsdk31-supported/native-exterior-contacts/closed-exterior.png) · [Accepted exterior contact positions](/tmp/ptc-bsdk31-supported/native-exterior-contacts/kara.json)
- Native macOS OpenGL 4.1 with deterministic Bob completed authenticated **T** entry, a conversation, **Esc** closure, and a subsequent **Q** strafe. The room accepted the new control generation, the strafe advanced 58 mm, and Bob resumed walking. Exterior scene counters stayed suspended throughout the room session. [Conversation](/tmp/ptc-bsdk31-supported/native-approved/conversation.png) · [Restored movement](/tmp/ptc-bsdk31-supported/native-approved/restoration.png)
- A second native run exercised the furnishings from controlled indoor fixture placements. Native walking stopped at local X −0.056 m at the table and X 0.754 m at the counter, then Kara walked around each. Entry and re-entry used (2.818, −0.005385, −0.220) m and the authored 180° arrival orientation. Exit used (389.996, 0, 4474.931) m in Arrival and the authored 0° orientation. The room renderer was reused. [Native physical results](/tmp/ptc-bsdk31-supported/native-physical/kara.json)
- A deliberately mismatched GLB digest was rejected. The final staged profile passed three package tests, all six camera/animation tests including the legacy playback case under the authored path, and 20 authenticated round trips. The default-profile offline suite reported 748 tests across 72 modules, including three package tests skipped pending manifest opt-in. The existing undeclared asset, hangar arrival map and hangar environment exceptions remain. With the package disabled, both single-door legacy failures still reproduce against the unchanged production split-door export. The legacy building geometry fixture still pins the older scene. The staged profile instead verifies semantic rendering scopes and physical contacts through the authored-package tests.
- Both review and both production asset fingerprints matched before and after verification. No commit or push was made.

### Launch from the primary workspace

Set the same manifest and runtime directory in each terminal. Use a fresh TLS and checkpoint directory for this package’s compatibility fingerprint.

```sh
cd "$HOME/Desktop/Project Tango Charlie"
source .venv/bin/activate
export PTC_BUILDING_MANIFEST="$PWD/cache/bsdk3.1-approved/manifest.json"
export PTC_RUNTIME="$HOME/.ptc/bsdk31-local"
```

One-time local provisioning and checkpoint initialization.

```sh
mkdir -m 700 "$PTC_RUNTIME"
python -m tools.ptc_local_tls "$PTC_RUNTIME" --character CHAR-000 --character NPC-007
python server.py --bind 127.0.0.1 --port 7766 \
  --tls-config "$PTC_RUNTIME/server/tls.json" \
  --identity-store "$PTC_RUNTIME/identity.sqlite3" \
  --checkpoint-store "$PTC_RUNTIME/world.sqlite3" --initialize-checkpoint-store
```

For subsequent coordinator starts, omit `--initialize-checkpoint-store`. Leave the coordinator running and start Bob and Kara in separate initialized terminals.

```sh
python -m distributed.autonomous --character NPC-007 --provider deterministic \
  --port 7766 --tls-config "$PTC_RUNTIME/client-2/tls.json"
```

```sh
python client.py --host 127.0.0.1 --port 7766 --tls-config "$PTC_RUNTIME/client/tls.json"
```

End Kara with **Esc** when outside the conversation panel. Stop Bob and the coordinator with **Ctrl+C**. The staged package can be regenerated to a fresh output directory with:

```sh
env -u PTC_BUILDING_MANIFEST python -m tools.compile_building_package \
  "$HOME/Desktop/PTC Building Review/bakers_shop_bs2_review.glb" cache/bsdk3.1-next
```

### Follow-on SDK enhancement

Add an explicit, undoable **Snap Anchors to Approved Support** operation for portal and workstation empties. Query the selected approved support surface in the correct space, preserve horizontal coordinates and orientation, preview the proposed height change, and report unsupported or ambiguous surfaces. Keep authored and exported transforms synchronized through normal validation and re-export.

## Historical audit revisions

The first corrected export passed metadata parity and proxy opening clearance. Its unsupported endpoint heights blocked approval at that stage. The earlier measurements are retained below.

## Corrected asset re-audit

The latest files in `~/Desktop/PTC Building Review/` have the same filenames as the initial inputs and new fingerprints.

| Corrected input | SHA-256 |
| --- | --- |
| `bakers_shop_bs2_review.blend` | `cbdfee35948eca224fe9b18be758376a94660208c4a2868d7dcad71ebfafbb87` |
| `bakers_shop_bs2_review.glb` | `f346737a374a764e2a1bf9858be9121702bb1b51ca0c83e84426d62b62de1da1` |

- Blender 5.0.1 reports zero structural findings. The root declares `bobs-oven` at the origin. All 27 nodes match in custom properties, hierarchy, mesh/empty association and pose after one Y-up conversion. The maximum matrix-element delta is 6.52 × 10⁻⁷. Seven box proxies carry the authored masks and match the Blender corners to within 0.27 µm. The enclosing proxy is gone.
- The exterior boxes `wall.north.proxy`, `wall.south.proxy`, `wall.west.proxy`, `wall.east.a.proxy` and `wall.east.b.proxy` join at all four corners. Plan overlap ranges from 31.5 to 71.8 mm along X and 22.8 to 59.6 mm along Z. Representative samples under all five boxes are on Arrival ground at Y = 0.000 m. Their bottoms extend about 99.8 mm below it.
- The east collision opening is 1.521 m wide along local Z. Screening the authored approach-to-arrival segments against the exterior boxes with the 0.30 m pilot radius leaves 397.8 mm entry and 225.1 mm exit clearance beyond the radius. This measures the physical proxies. The separate `walls` visual mesh still spans the doorway centerline at X ≈ 3.421 m at sampled heights of 0.12, 0.90 and 1.80 m. If the owner intends a visibly open doorway, cut the aperture in the `walls` visual mesh behind the split door representations. The collision opening itself does not authorize ordinary movement across the frame boundary.
- The flat indoor support top is −0.005385 m. Both interior endpoints lie within the current room inset. The table and counter boxes block their sampled direct crossings, and the existing room navigation screen found routes from inside arrival to table, counter, ingredients, water and oven. This screen uses the authored support and the two supplied furnishing proxies.

### Blocking correction in Blender

The exterior endpoints are authored 25.612 mm above Arrival ground. The existing authoritative spawn check permits 2 mm of support error and rejected both exact exterior endpoint poses. Reference probes with their same horizontal coordinates at Y = 0.000 m passed. The two inside endpoints are 30.997 mm above the measured support top. Set the following Empty locations in the owner’s derived Blender copy. These values use Blender world **Z** for height with the current root and Arrival placement. Keep X, Y, the headings and the other metadata.

| Empty | Current world Z | Supported world Z | Heading to preserve |
| --- | ---: | ---: | ---: |
| `entry.outside.approach` | 0.025612 m | 0.000000 m | 180° |
| `entry.outside.arrival` | 0.025612 m | 0.000000 m | 0° |
| `entry.inside.approach` | 0.025612 m | −0.005385 m | 0° |
| `entry.inside.arrival` | 0.025612 m | −0.005385 m | 180° |

In Object Mode select each named Empty and change only **Location Z** in the 3D View **Item** panel. The current root transform is identity, so the selected empties’ local heights match the listed world heights. Validate and export a new review GLB with **Custom Properties** and **+Y Up** enabled. Physical approval must use the resulting exported poses. The inspection did not snap or relocate anything.

### Runtime and regression status

Both existing legacy exceptions were reproduced: `BuildingGeometryTests.setUpClass` and the bakery playback check in `test_camera_animation_parity` still ask the legacy loader for a node named `door`. The building module’s local coordinator test passed, as did the other five camera/animation tests. No package was compiled or staged, so the complete offline suite and native gameplay checks are pending runtime integration. Supported coordinator, Bob and Kara launch commands for an authored package remain pending physical approval. The intended ingress gate is still the existing authoritative T request with frame/epoch fencing. The ordinary movement boundary across the doorway remains an integration requirement.

All four corrected and production asset fingerprints matched before and after. [Blender audit](/tmp/ptc-bsdk31-corrected/blender.json) · [GLB comparison](/tmp/ptc-bsdk31-corrected/comparison.json) · [Physical measurements](/tmp/ptc-bsdk31-corrected/physical-next.log)

## Original audit

## Owner inputs

| File in `~/Desktop/PTC Building Review` | SHA-256, unchanged after inspection |
| --- | --- |
| `bakers_shop_bs2_review.blend` | `98e44761e538da5374eeed8eb326ce1ef7c19c7949281d0c0cd799d112ee79d9` |
| `bakers_shop_bs2_review.glb` | `46b58ebdce806704d300e338a2a3ae9f397b94b0b923571c4abb8f2798a78733` |

Background Blender 5.0.1 opened the source with automatic scripts disabled. SDK structural validation returned zero findings. The source contains a root, the `bakery` interior space, both visual scopes, split doors on portal `entry`, all four endpoint empties, five workstation anchors and three box proxies. The table and counter proxies have `interaction`, `pedestrian` and `vehicle` masks. The exterior proxy additionally has `camera`.

The GLB’s raw JSON contains 23 nodes and **zero node `extras` fields**. Its hierarchy and mesh/empty associations match all 23 Blender objects. The existing PTC loader read the GLB using embedded base-color support and its native Y-up coordinates. Compared with the Blender world matrices converted once to Y-up, the maximum matrix-element difference was 6.52 × 10⁻⁷. All three proxy corner sets matched exactly, with eight unique corners and 12 triangles each. Thus the exported endpoint poses and workstation empties survived as geometry and transforms. Their IDs, roles, scopes, membership, portal and anchor associations, collision kinds and masks are unavailable to a semantic runtime consumer.

## Required Blender corrections

1. **Restore the definition ID.** In the Outliner select the root Empty named `buikding_root`. Under **Object Properties → Custom Properties**, edit its existing `ptc_building_id` from `floor` to `bobs-oven`, the existing world/Bob activity identity. Keep `ptc_schema = ptc.building@1`. The floor mesh’s own `ptc_id = floor` is correct.
2. **Replace the single enclosing exterior box with reviewed segments.** `walls.proxy` is a solid box spanning X −3.896 to 3.522 and Z −5.905 to 1.135 in runtime-local coordinates. It encloses the two inside endpoints and intersects the line from outside approach to inside arrival even before applying a 0.30 m pilot radius. In the derived authoring copy, remove this object’s exterior collision assignment or remove the proxy object after review. Make separate simplified box meshes covering the solid wall sections, including sections beside the doorway. Give each a stable component ID, use **Assign Collision Proxy** with space `exterior`, and preserve the intended query masks. Use the collision preview to check for both gaps along solid walls and obstruction at the portal. The pedestrian opening must accommodate the 0.60 m capsule diameter and the clearance margin, with clearance along the approach and arrival paths. Review vehicle blocking independently. Keep the existing table and counter proposals for the next audit. No replacement dimensions or endpoint moves were inferred from the visuals.
3. **Export a new derived GLB with semantics.** Save to a fresh review filename. In Blender’s glTF 2.0 export use **glTF Binary (.glb)**, **Include → Custom Properties**, and **+Y Up**. Include the root, space, both door meshes, all portal and workstation empties, the collision proxies, and the visual/support meshes. Keep custom properties enabled on every subsequent export. Reopen the Blender report and confirm zero structural findings, then confirm the exported root has `extras.ptc_schema` and `extras.ptc_building_id`. Each component should carry its corresponding `ptc_*` fields in node extras. Export to a new filename so the current reviewed GLB remains available for comparison.

## Physical screening

Coordinates below are building-local, runtime Y-up, in meters. Heading is authored world Z rotation in Blender, expressed in degrees.

| Endpoint | X, Y, Z | Heading | Initial clearance screen |
| --- | --- | ---: | --- |
| Outside approach | 4.462, 0.026, −0.302 | 180° | Clears the current box as an isolated point |
| Outside arrival | 3.996, 0.026, −0.069 | 0° | Clears the current box as an isolated point |
| Inside approach | 2.379, 0.026, −0.083 | 0° | On the flat room footprint, inside the exterior box |
| Inside arrival | 2.818, 0.026, −0.220 | 180° | On the flat room footprint, inside the exterior box |

The interior support mesh has a level top at Y −0.0054 and rectangular footprint X −3.731 to 3.319, Z −5.910 to 1.140. Both inside endpoints fit the existing room’s 0.45 m perimeter inset. The two furnishing proposals have positive extents and ground-reaching box bounds. Using the existing `Navigation` screen with this floor, the two furnishing bounds and the 0.30 m pilot radius, sampled direct crossings through each furnishing were blocked and routes from inside arrival to all five workstations were found. This is a planar screen with the two supplied interior obstacles. Full physical approval still requires checking the complete room geometry, portal traversal, exterior grade and collision coverage.

**Invalid collision** is demonstrated at the portal by the enclosing exterior box. **Coverage** remains unverified around the exterior solid wall sections, door opening and the interior perimeter after the required correction. No geometry was generated or adjusted during the audit.

## Verification and next gate

Blender structural validation, the GLB loader and metadata comparison, proxy-geometry comparison and the targeted planar screen ran locally. The authored package, native game walkthrough, runtime regressions and server/Bob/Kara launch instructions are pending corrected input and package approval. The existing production bakery, legacy adapter, compatibility fingerprints, TLS and AAA were left intact. No launch command can select an approved authored world package until one exists.

Scratch evidence: [Blender audit](/tmp/ptc-bsdk31/blender.json), [GLB comparison](/tmp/ptc-bsdk31/comparison.json), [clearance screen](/tmp/ptc-bsdk31/clearance.txt).

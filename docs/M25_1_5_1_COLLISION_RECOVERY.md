# M25.1.5.1 — Collision geometry, towing recovery and debug visualization

## Original lock reproduced

I copied the immobilized campaign to `backups/M25.1.5.1/arrival.json` and tested disposable copies. The saved Jeep root was approximately `(311.8603, 0.5975, 4487.8763)` at `−28.768°` yaw. The latched trolley root was `(313.4812, 0.8998, 4479.7154)` at `−9.446°` yaw, `−3.233°` pitch and zero roll.

With the parking brake released, the old Jeep sweep rejected both forward and reverse against this trolley AABB:

| | X | Y | Z |
| --- | ---: | ---: | ---: |
| Lower | 311.6093 | −0.3192 | 4475.6249 |
| Upper | 316.6287 | 1.9911 | 4485.5348 |

The sweep treated the rotated trolley’s broad-phase envelope as a solid rectangle. It reported overlap for the entire proposed step in both directions and restored the Jeep before the coupling solver received the proposed movement. The coupling remained latched and saw a stationary pair. The saved pose preserved the false obstruction.

With the corrected runtime, separate reloads from the same saved pose traveled **3.945 m forward** and **3.945 m backward** over two seconds. Both retained the latch. The maximum measured anchor gap in those two runs was below `0.001 mm`.

## Geometry and attachment audit

All dimensions below are X width × Y height × Z length. Runtime points are in meters unless labeled GLB-local.

| Geometry | Previous | Current |
| --- | --- | --- |
| ATAT-773 visual envelope | `0.702865 × 0.367739 × 1.875142` GLB units, rendered at `5×` as `3.514325 × 1.838695 × 9.375710 m` | Same mesh, scale and tire datum. The six local collision sections use the same independent pose and scale as the mesh. |
| ATAT-773 collision | One mesh-derived `3.514325 × 1.784405 × 9.375710 m` envelope clamped to tire ground level. The Jeep tested its rotated AABB as solid. The earlier procedural object was `3.65 × 0.45 × 6 m`. | Six oriented sections enclosing the active triangles. The union at zero attitude measures `3.514325 × 1.838695 × 9.375710 m`. The lowest body triangle sits `0.0543 m` below the nominal tire datum. Terrain support uses wheel contact. |
| Jeep (visible) | Runtime GLB envelope approximately `2.322 × 3.039 × 5.456 m`, including tires, roll cage, spare and hitch | Same GLB and runtime scale of `1×`. |
| Jeep (collision) | Chassis `2.080 × 1.200 × 4.220 m`, with local lower `(−1.04, −0.18, −2.11)` and upper `(1.04, 1.02, 2.11)` | Same simplified chassis, plus hitch mesh bounds of `0.168 × 0.168 × 1.505 m` with local lower `(−0.0891, 0.2778, −3.3284)` and upper `(0.0789, 0.4459, −1.8233)`. Both use the live Jeep pose. |

The active trolley has no SDK collision nodes. The loader prefers individual SDK collision boxes when supplied. Its fallback bounds active visual triangles in six longitudinal sections using the cuts in `recovery.json`. The section widths are `3.514`, `2.258`, `1.961`, `1.906`, `1.422` and `0.379 m` from the rear body to the receiver tip. For each section, triangle extents determine width and height. Semantic anchors, interaction regions and inactive Blender archive geometry are outside this calculation.

| Wheel | Jeep root-local hub | Jeep contact radius | Trolley root-local hub at `5×` | Trolley contact radius |
| --- | --- | ---: | --- | ---: |
| FL | `(0.825, −0.100, 1.325)` | 0.430 | `(1.6827, −0.3432, 0.5758)` | 0.5642 |
| FR | `(−0.825, −0.190, 1.325)` | 0.430 | `(−0.1400, −0.3492, 0.5314)` | 0.5645 |
| RL | `(0.825, −0.190, −1.325)` | 0.430 | `(1.6871, −0.3492, −0.9128)` | 0.5645 |
| RR | `(−0.825, −0.190, −1.325)` | 0.430 | `(−0.1355, −0.3432, −0.9572)` | 0.5642 |

The Jeep contact radius is the SDK mechanical value. The tire mesh has a nominal vertical radius of about `0.545 m`. The trolley radius is measured from each exported wheel hub to the tire mesh’s bottom and multiplied by five.

- **Jeep tow anchor** is `(−0.005085, 0, −3.140334)` in runtime root space. **Trolley receiver** is `(0.154946, 0, 1.071925)` in GLB-local space, or `(0.774729, 0, 5.359627)` at Arrival scale. The solver used these authored anchors before the fix. The scene’s older inspection alias was `(315, 0.65, 4474.65)` at the original placement. It now follows the authored receiver at runtime, including after a saved pose is restored. The nominal world value at the original placement is `(315.003687, 0.913765, 4474.609193)`.
- **Installed battery** previously used the old side placement reconstructed from visual-center offsets. At the original site its center was `(312.90, 0.32, 4470)`, equivalent to GLB-local `(−0.265792, −0.118753, 0.150087)`. That X is outside the entire active mesh, and farther out than the local body section at that Z. The old mount center put even the inner edge of the full-size battery beyond the midbody section.
- **Proposed battery attachment** puts the center at GLB-local `(−0.060, −0.060, −0.480)`, at the left rear frame, with axes aligned to the trolley root. The original-site world center becomes `(313.928958, 0.613765, 4466.849565)`. The test-site center is `(381.928958, 0.613765, 4476.849565)`. The same transform serves every compatible installed battery. Trolley yaw, pitch and roll carry the battery, and the battery retains its own `1.2192 × 0.6096 × 0.6096 m` size.
- **Battery interaction** was centered at `(312.40, 0.65, 4470)` at the original site. It is now an oriented `0.30 × 0.45 × 0.35 m` reach box offset `(−0.74, 0.20, 0)` meters from the battery in attachment axes. Its new original-site center is `(313.188958, 0.813765, 4466.849565)`. Trolley inspection tests the live oriented sections. Static obstacles still obstruct the inspection ray.
- **SDK attachment contract for review** uses a mesh-free `ptc_role=attachment` node with `ptc_id=equipment.battery`. Its origin is the installed battery center. Its X axis is the battery’s long side, Y is up, and Z is depth. The trolley scale converts anchor translation to meters. Runtime normalizes the anchor axes so the item stays full size at any trolley scale. The current GLB uses the declarative fallback until the placement is approved and authored.

## Collision, escape and debug controls

The 120 Hz vehicle step compares oriented chassis, hitch and trolley boxes through the proposed translation and rotation. Broad-phase AABBs select candidates. A separating-axis test determines contact. Only the Jeep hitch and final receiver-tip proxy can overlap each other while acquiring or latched. Chassis-to-trolley, hitch-to-other-trolley-sections and scenery contacts remain active.

A movement into a new contact is rejected. An overlapping proxy can move if its sampled horizontal penetration decreases without getting deeper along the way. Pitch, roll, yaw and wheel-lift violations can recover if at least one excess decreases and none increases. The shared anchor is maintained throughout. When either vehicle rejects a latched proposal, the Jeep pose and suspension state are restored and both vehicles stop at the accepted pose.

**F9** toggles collision debug. It starts disabled and stays outside the saved simulation state. Green outlines mark clear vehicle proxies, blue outlines show nearby scenery proxies, and red marks a rejected contact or overlap. Yellow shows wheel contacts. Colored axes show both coupling anchors and the battery frame. Magenta outlines mark the battery attachment and reach volume. The overlay labels the current rejection, and the terminal reports the rejecting entity, obstacle, signed proposed travel and turn, articulation, anchor gap and measured penetration or constraint excess.

**F10** releases the latch while seated and stationary. The existing on-foot **O** then **T** hitch action remains available from the side. Release applies the trolley’s parking restraint. An in-seat release is saved immediately.

## Temporary new-campaign location

| | Ground datum / center XZ | Heading | Runtime GLB root |
| --- | --- | --- | --- |
| Original Hangar B placement | `(315, 0, 4470)` | `0°`, world +Z | `(314.228958, 0.913765, 4469.249565)` |
| Temporary open area east of Hangar B | `(383, 0, 4480)` | `0°`, world +Z | `(382.228958, 0.913765, 4479.249565)` |

The nearest low-enough static collider boundary is **38.0 m from the test center** and about **36.2 m from the nearest side of the parked trolley envelope**. Ground queries at 5 m spacing across a `70 × 70 m` square centered on the site returned `0.0 m` elevation. Hangar C battery service, the crane and other airport assets retain their authored locations. Battery delivery in the Jeep now checks proximity to the trolley’s live position.

The override is `sdk_vehicles.trolley.test_placement.position` and `.heading_deg` in `assets/worlds/arrival/recovery.json`. Removing that object returns the starting placement for future new campaigns. Existing saves load the saved trolley pose. Saves predating towing retain the original site for their layout. The campaign save schema and geographic layout identifier stay at their existing versions.

## Verification

The OpenGL course ran on Apple M3 Pro, OpenGL 4.1 Metal. The clear course acquired the trolley, towed it straight for **7.62 m**, completed a **360.5° left circle** and a **360.3° right circle**, reversed, braked, released and drove back into capture range to relatch. The two circles took 397 and 369 frames at 30 Hz. The harness used game inputs and a staged battery and initial approach.

In the obstacle course, a right turn from the copied campaign was rejected by `crane_support_3137` at frame 186. The trolley proposal would have introduced `0.683 mm` horizontal penetration. At rejection the current Jeep yaw was `137.534°`, the trolley yaw was `92.771°`, its pitch was `−3.233°`, its roll was zero, and the measured gap was zero. After save and resume the trolley reversed **1.42 m** with both vehicles clear and the latch intact. The focused tests also exercise deliberately penetrated saves.

- [Acquiring](images/m25_1_5_1/01-acquiring.png)
- [Battery, wheel contacts, vehicle proxies and coupling anchors](images/m25_1_5_1/02-battery-and-proxies.png)
- [Left circle](images/m25_1_5_1/03-left-circle.png) and [right circle](images/m25_1_5_1/04-right-circle.png)
- [Driven reconnect](images/m25_1_5_1/05-reconnected.png)
- [Original immobilized save resumed](images/m25_1_5_1/06-original-save.png)
- [Rejected turn and its named obstacle](images/m25_1_5_1/07-crane-support-rejection.png)
- [Clear reverse escape after resume](images/m25_1_5_1/08-escaped-after-resume.png)

Replay both OpenGL courses against disposable saves with the supplied copy of the original immobilized campaign.

```sh
.venv/bin/python -m tools.check_towing_gl backups/M25.1.5.1/arrival.json docs/images/m25_1_5_1
```

The focused towing and recovery run passed all 24 tests. A separate new-campaign drive recorded battery delivery at the test site after 25.03 m of loaded transport. The Blender 5.0.1 vehicle SDK export and wheel-assignment regressions passed. The complete Python suite ran 549 tests in 304.5 seconds. It passed 548. The sole failure was the documented pilot Run-clip exception, with the first-frame ground datum 1.397665 mm above the expected value.

## Protected files and limitations

The original campaign and its preserved copy both have SHA-256 `eefb7ba8a1c2f17d975034c2b65897e72be00b77a9732b1bf8c40d838900abd7`. The Jeep and trolley Blend and GLB files match the four hashes in the [M25.1.5 report](M25_1_5_MAGNETIC_COUPLING.md#asset-verification). The pilot Blend and GLB match the hashes in the [M25.1.4 report](M25_1_4_ITEM_CONTAINMENT.md). All work is local with no commit, tag or push.

The six trolley sections are conservative box proxies for a detailed mesh. A close pass can touch a box before touching visible geometry. The sweep samples intermediate poses at intervals targeted to 0.10 m of proxy-corner travel. Pedestrian and camera clearance still query per-proxy world AABBs. The Jeep chassis remains a simplified driving volume, which leaves the upper roll cage and spare outside the chassis box. The battery location is a proposed runtime attachment and requires visual approval in the authored model.

## Revised manual acceptance

1. Start Arrival with a fresh, separate save path. Use `--campaign --campaign-save saves/arrival-towing-acceptance.json` with a path that is unused. Find ATAT-773 at world X 383, Z 4480, outside Hangar B on the east side.
2. Deliver the serviceable charged battery from Hangar C. Inspect the trolley and its left rear battery mount, remove the depleted battery, and install the charged one. Verify the battery’s clearance with F9 and orbit the camera.
3. Align the Jeep’s rear hitch with the receiver and back in below 0.5 m/s. Brake on the yellow acquisition indication and wait for the green latch. Tow straight, complete a full circle each way using a controlled speed and steering, then reverse and brake. Check the battery and wheel poses from both sides.
4. Press F10 while stationary. Drive at least 0.95 m clear of the receiver, align, and back in to reconnect. Also check the existing on-foot release by approaching the hitch from the side and using O then T.
5. With a separate copy of the old save, enable F9, confirm the Jeep can pull forward and back from the original pose, and approach the crane support while turning. Stop at the rejection, save and resume, then reverse out with the latch still green. Repeat release while stationary if neither direction has room. Confirm the battery, cargo and quest state after resume.

## Files changed for this milestone

- `game/collision.py`, `game/towing.py`, `game/ground_vehicle.py`, `game/player_control.py` and `game/interactive.py` implement pose-aware contact, obstacle identity and recovery.
- `engine/vehicle_asset.py`, `game/equipment.py`, `game/arrival.py` and `assets/worlds/arrival/recovery.json` resolve the active mesh sections, battery frame, test placement and existing-save behavior.
- `engine/collision_debug.py`, `engine/input.py`, `engine/game.py` and `engine/renderer.py` provide the developer overlay and controls.
- `tests/test_towing.py`, `tests/test_recovery.py`, `tools/check_towing_gl.py` and `docs/images/m25_1_5_1/` contain tests, graphical replay and screenshots.

The published checkpoint preserves the approved vehicle asset hashes recorded here. See the [asset normalization and release report](M25_1_6_1_ASSET_NORMALIZATION.md) for the subsequent Jeep authoring correction and paths.

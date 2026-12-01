# Q1.3A recovery equipment

Q002 extends the original access and equipment inspection objectives with ATAT-773 power restoration. Inspect the trolley, look for the service station and a compatible battery, bring the Jeep nearby, and use the rear cargo area to transfer it. Remove the depleted battery at the ATAT-773 bay, set it down in clear space, unload the replacement, install it and inspect the trolley to verify power. **O** cycles visible targets, **T** performs the displayed action and **Shift+T** inspects.

Hangar C uses the existing west-open hangar asset. In Q1.2C world coordinates the reference is **(300, 0, 4610) m**, navigation heading **180°**. The west entrance faces **270°**. The service station is at (306, 1, 4600) with the two industrial units on a low rack and a clear maneuvering bay to its west. The control tower had no authored placement in Arrival, so a provisional tower base is at (190, 0, 4270). Its card rests on the west-side shelf at (186.99, 1.035, 4269.8). The tower has no interior.

The maintenance card retains ID `office_key`. Its facility permission remains Hangar B. The physical `crane_access_card` grants eligibility for CRN-329 specifically. It can be found early and stored across sessions. The crane can be inspected in Q1.3A and authorization activation is deferred.

## Q1.3B.1 ATAT-773 production integration

Arrival draws `assets/models/vehicles/trolly_ATAT_773.glb` on the existing
`trolley` entity in Hangar B. The placement stays centered at X 315, Z 4470 m
in the current layout with the authored +Z direction. The retired wheels and
support boxes stay in the save schema as hidden IDs. The power state,
battery cargo dimensions and mechanics, access actions, and objective IDs
continue to use the existing recovery scene.

[Hangar B overview](images/q13b1/atat-773-hangar-b.png) ·
[Kara beside ATAT-773](images/q13b1/atat-773-kara.png)

### Measured dimensions and fit

All dimensions are in meters. The GLB has a single identity v1 root with
controller `none`, four rigid hub/spin pairs, a separate visual on each
spin pivot, and one body mesh. All four hubs are non-steering and non-driven.
Reference dimensions are still `1 / 1 / 1` and mass is unspecified. Guide
metadata says 0.43 m tire radius and 0.41 m width. The measured tires are
smaller, so those guide values should be updated with the finished model.
The export has a shared material and three embedded textures. The runtime
uses the base-color texture on all five primitives.

| Measurement | Exported mesh | Hangar B at 5× |
| --- | ---: | ---: |
| Overall width × length × height | 0.703 × 1.875 × 0.368 | 3.514 × 9.376 × 1.839 |
| Approximate central bed width × length, based on the main rectangular section | 0.43 × 0.70 | 2.15 × 3.50 |
| Maximum width at the rear ramp and frame | 0.70 | 3.51 |
| Visible tire radius, half the vertical diameter | 0.114–0.115 | 0.568–0.574 |
| Visible tire width along X | 0.100–0.105 | 0.502–0.527 |
| Hub-center track × wheelbase | 0.365 × 0.298 | 1.823 × 1.489 |
| Approximate clearance under the central frame | 0.078 | 0.39 |

The bed estimate excludes the ramp and tow tongue. The export has no
support, battery bay, or collision markers, so the bed estimate describes
visible geometry. It does not certify usable support area. At 5× the
lowest tire contacts the apron, the other tire pair is about 6 mm higher,
and a low body protrusion clips the floor by 54 mm. Parked height above
the apron is 1.784 m. The static collision envelope uses the measured
footprint and runs from the apron to that height. The battery bay and
installed battery use local offsets on the accessible side. The reserved
tow point follows the model at the end of the +Z tongue. The brown
battery remains a separate interactive cargo visual.

The 5× scale puts the 3.51 m model width close to the previous 3.65 m
collision width and keeps the existing battery approach clear.

The in-game TC167 Fighter model measures **19.72 m long × 12.00 m wide**.
Its configured ground supports span **10.0 m longitudinally** from nose
to main gear and **4.0 m laterally** between main contacts. The present
trolley cannot carry those three points on its visible bed even at 5×.
Hangar B's fully open gate provides **24.0 m width × 9.1 m height**.
The empty preview trolley has about **20.49 m total width margin** and
**7.32 m overhead margin** when aligned length-first. The Fighter's wings
leave 12.0 m total static width margin when aligned. Loaded swept
clearance and load capacity still need separate verification.

**Proposed permanent dimensions for approval.** Set the usable support deck
to approximately **5 m wide × 11.5–12 m long** and **1.2–1.5 m high**. Target
**13–15 m overall length**, **up to 6 m overall width**, and **up to 2 m
parked height**, with
approximately **0.55–0.60 m tire radius**, **0.50–0.53 m tire width**, and
**0.35–0.40 m underframe clearance**. Use the actual TC167 support coordinates
to place the load-bearing surfaces. As a static check, the 6.25 m span from
the TC167 support plane to its highest mesh point would put the combined
height at roughly 7.45–7.75 m. Author explicit battery, towing, support and
collision markers and set SDK dimensions and wheel metadata from the
finished mesh.

### Register another static SDK vehicle

1. Export an SDK v1 GLB into `assets/models/vehicles/`. Keep an identity root
   and unique semantic IDs. Use the +Z-forward, +Y-up exported axes.
2. Register the model under the existing interactive object's ID in the
   `sdk_vehicles` map in
   [Arrival recovery configuration](../assets/worlds/arrival/recovery.json).
   Set `path` and the apron `ground_y`. Use `scale: 1` for production geometry
   authored in meters. ATAT-773 uses a provisional uniform `scale: 5`
   for this visual test. The instance translation centers the footprint
   at the existing X/Z position and sets tire contact to the apron.
3. Use `attachments` to map existing interaction IDs to mechanical
   semantic IDs in the GLB. For assets awaiting authored anchors,
   grounded, centered asset-space offsets also work. The same scale and
   translation drive the visible nodes, collision and interaction
   positions. Author SDK `collision` boxes to define a tighter envelope.
   The current interactive collision system uses their enclosing AABB.
4. List obsolete visual-only proxies under `replaces` to hide them and
   preserve their save keys. The renderer already draws the GLB through
   the interactive scene, including base-color textures.

CRN-329 can use the same static registration once its asset is available.
Crane operation, stabilization, towing, and aircraft loading and securing
remain subsequent Q002 checkpoints.

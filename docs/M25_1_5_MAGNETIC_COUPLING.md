# M25.1.5 Magnetic coupling and towable equipment

## Architecture audit and integration

ATAT-773 currently has one campaign identity, a static SDK-rendered model and a scene-owned collision box. Its installed battery, bay, inspection actions and quest events already belong to the recovery scene. The Jeep uses a fixed 120 Hz step, authored mechanical hubs and terrain contact. The campaign owns contextual T/O actions, cargo state and saves. The HUD draws contextual text through the existing control prompt.

Keep the trolley scene identity and equipment relationships. Give that object an independent mechanical pose and move its existing render, collision and battery attachments with it. Evaluate a magnetic pair at the Jeep's fixed step and reject a proposed tow step when the trolley would violate its terrain, collision or articulation constraints. Save the standalone trolley pose and one authoritative connection. Reuse the installed battery's operational state for acquisition.

## Protected inputs

| File | Initial SHA-256 |
| --- | --- |
| Jeep Blend | `c8b1d22201b8f3019e5cc52f4bd1e931e21d8c64de9b46a6d42dd50e1e09fa6d` |
| Trolley Blend | `09863b649669f2af165487b141f1abd68b7ded2a19a7deef08cb11685ff9a901` |
| Pilot Blend | `049fbebc61f706bd3cdedafac801997ea045e7d5e83d6097fc46b54f849bf5fa` |
| Jeep GLB | `d1e9405da0d00c2f32d5a42d8393394c6992acdbb5fe317f25616635c8509911` |
| Trolley GLB | `9218478ebc2fc92f849c401876e461f1f4d0c03836ca234372a5b390e4e458b3` |
| Pilot GLB | `8de0ea4f9e818cf2eb77699624fef2580dbc24c1ab2d640bb782051a1d6d0b40` |

Each file contains an unparented identity-oriented `coupling.001` Empty. The Jeep anchor is at Blender (−0.005085, 3.140334, 0) and the trolley anchor is at (0.154946, −1.071925, 0). The Jeep's existing `hitch_mesh` is a child of its anchor. All four trolley hubs are fixed and undriven. Arrival applies a scale of 5 to the trolley.

## Authoring contract

The Vehicle SDK 1.0.3 adds **Assign Active Coupling Anchor** and keeps contract v1. A root may have multiple coupling Empties with stable semantic IDs. A coupling declares its display name, technology, tow or receive interface, acquisition limits, supported yaw/pitch/roll axes, angular limits, and optional power and towing mass data. Optional leaf meshes under the Empty export with role `coupling_visual`. The Empty remains mesh-free. The SDK temporarily disables Blender instancing for coupling export, then restores the original setting and visibility.

Arrival's `recovery.json` selects the Jeep instance `hangar-jeep` and each asset's `magnetic` anchor ID. The installed trolley battery remains the source of operational power. The receiver's `ptc_requires_power` can enable or disable the acquisition gate. If power is lost while latched, the mechanical constraint remains engaged and the stationary T release stays available.

Blender coordinates map to runtime as (X, Z, −Y). The Jeep tow anchor faces −Z outward and the trolley receiver faces +Z outward at neutral alignment. Both frames use +Z as the longitudinal reference for comparing alignment. Their runtime translations are (−0.005085, 0, −3.140334) and (0.154946, 0, 1.071925) before the trolley's world scale is applied. The original user collection membership is preserved. In the inspected Jeep file the hitch assembly is in the collection named `coupling`.

## Magnetic states and tuning

| State | HUD | Behavior |
| --- | --- | --- |
| Disconnected | Red | Trolley parks at its own world pose. The powered interface evaluates compatibility, clearance, anchor distance, orientation and speed. |
| Acquiring | Yellow | Parking restraint releases. The trailer rolls at a bounded speed and progressively approaches and aligns to the moving anchor. Leaving the envelope, losing power or encountering an obstacle cancels the pull. |
| Latched | Green | The tow constraint maintains the shared endpoint while allowing articulation. Electrical loss leaves the mechanical connection intact. |

| Anchor custom property | Default | Meaning |
| --- | --- | --- |
| `ptc_capture_m` | 0.75 m | Maximum world-space separation for capture |
| `ptc_approach_mps` | 0.50 m/s | Maximum signed-speed magnitude of the tractor for capture |
| `ptc_alignment_deg` | 25° | Maximum horizontal frame misalignment for capture |
| `ptc_pull_mps` | 0.35 m/s | Maximum advancement of the receiver target |
| `ptc_latch_m` | 0.02 m | Configurable outer tolerance for latch validation |
| `ptc_latch_mps` | 0.05 m/s | Maximum relative vehicle speed at latch |
| `ptc_yaw_deg` | 85° | Horizontal articulation limit in either direction |
| `ptc_pitch_deg`, `ptc_roll_deg` | 15° | Vertical articulation limits |

The pair uses the tighter of each anchor's limits. The pull slows near the Jeep and closes to within 1 mm before latching at the current setting. The approach screen shows endpoint distance, angular misalignment and receiver power when relevant. The existing orbital camera remains available.

## Towing solver

The 120 Hz Jeep step proposes the next world pose. The trailer computes the hitch displacement in its local frame. Yaw advances by the displacement's lateral component divided by the distance from the fixed-wheel centroid to the receiver. The trailer root is then solved as the target point minus the rotated, scaled receiver offset. A forward turn therefore creates natural trailer lag, and reversing grows the angle until geometry or the yaw limit blocks the proposed motion.

ATAT-773 has four fixed undriven wheels on tandem axles. The model uses their midpoint as the effective axle. It samples ground height under the hubs, derives roll from lateral terrain slope, and pitches the body to keep the receiver on the hitch and the average wheel support near the surface. Each wheel gets its own height correction and rolls according to its longitudinal travel. Cornering with two fixed axles still implies some tire scrub.

A swept footprint check tests the proposed trailer movement against registered vehicles and scene obstacles. The solver rejects excessive articulation, unsupported terrain and collision, and the Jeep rejects that movement step while keeping the connection. The wheel-contact fit is kinematic and uses a 0.38 m wheel-height bound. It does not model hitch loads, drawbar elasticity, lateral tire forces or separate suspension spring dynamics.

## Release and persistence

When stationary, exit the Jeep and approach the hitch from the side. Cycle to **Disconnect Coupling** with O and press T. The trolley holds its exact pose and applies its parking restraint. Drive at least 0.95 m clear with the defaults before backing in again. Release is rejected while either body is moving.

Expanded Arrival schema 6 stores the trolley independent position and attitude, wheel rotation, restraint and rearm state, plus one optional connection with vehicle and anchor IDs. A saved latched pair restores the tractor attitude and validates separation against the saved socket and authored endpoints. A save made while acquiring preserves the current trailer pose and reloads disconnected with the restraint applied. Schema 5 and earlier expanded saves get the authored parked trolley and no connection. Versions 1 and 2 retain their legacy campaign path. Cargo, condition, charge, credential ownership and quest state retain their existing serialization.

## Manual acceptance

1. Use a separate campaign save. Deliver the charged battery from Hangar C and install it at ATAT-773.
2. Board the Jeep and reverse its hitch toward the receiver at less than 0.5 m/s. Brake as the yellow indication appears and allow the receiver to close the gap.
3. Observe the green state. Drive straight, turn left and right, then reverse gently. Orbit from the side, rear and above and watch the independent trailer heading.
4. Stop, save, and resume. Check that the trailer is still attached. Exit to the side of the coupling and use O then T to release.
5. Drive clear, reverse and reconnect. Confirm the installed battery, quest facts and Jeep cargo survived the sequence.

## Asset verification

The Blender comparison covered both vehicles' object transforms, parents, mesh vertices and faces, material slots, collections, and the hashes and paths of packed images. The two original GLB payloads were preserved byte-for-byte and extended with the Blender-exported coupling nodes and the Jeep's hitch primitives. The pilot hashes match the original working tree. All 12 raw-source file hashes match the preflight inventory.

| Updated file | Final SHA-256 |
| --- | --- |
| Jeep Blend | `fc81f97a6c57bf00c4187342a8841987c6141836e70128256bd122a5f5dfa5e3` |
| Trolley Blend | `a5b3fe4f7bf80e37d2b3b09234bf46b9f7dc71fd0b57a38196cc470e7603aacc` |
| Jeep GLB | `d0653b72337f269bdc0d77947d44524d6581626c481e74e071d7bbbac875b2cd` |
| Trolley GLB | `d038cb8fc2523575478b9d93c9cec172fa6877aaf2aa1af24771bca21b000969` |

## Verification

The working-tree baseline reproduced the documented pilot Run-clip ground-datum failure with 533 of 534 passing. The final full suite passed 542 of 543 tests in 332 seconds with the same pilot failure. All 18 focused towing and recovery tests passed. An earlier overlapping run also hit the asynchronous terrain cache timing test. That test passed in isolation and in the final full suite. The Blender 5.0.1 SDK regression passed hidden and multiple-anchor export, hitch mesh hierarchy, coordinate conversion, restoration of Blender state and the injected export failure.

The OpenGL run used an Apple M3 Pro and the current Jeep and trolley GLBs. The setup staged the Hangar C and Hangar B approaches, then used the gameplay controls to lift, store, retrieve and install the battery. It drove the reverse capture, pull-in, both forward turns, reversing, braking and a driven reconnect. It also exercised the native orbit and zoom controls, saved and resumed while coupled, and released through T on foot. The moving-frame gap was zero at the reported numerical precision. The largest gap measured at or after latch was 0.000949467 m, which occurred at the latch transition. The trailer heading diverged from the Jeep's during turning.

- [Battery and power restored](images/m25_1_5/00-powered.jpg)
- [Red disconnected](images/m25_1_5/01-disconnected.jpg), [yellow acquiring](images/m25_1_5/02-acquiring.jpg), and [green latched from the side](images/m25_1_5/03-latched-side.jpg)
- [Overhead turn](images/m25_1_5/06-right-overhead.jpg), [native orbital camera](images/m25_1_5/06b-native-orbit.jpg), and [rear view while reversing](images/m25_1_5/07-reversing.jpg)
- [Coupled save resumed](images/m25_1_5/09-resumed.jpg), [contextual release](images/m25_1_5/10-disconnected.jpg), and [driven reconnect](images/m25_1_5/12-reconnected.jpg)

## Implementation files

- `game/towing.py` implements the towable pose, acquisition, constraint, release and saved relationship.
- `game/ground_vehicle.py` tests the tow constraint inside the existing fixed step.
- `game/equipment.py`, `game/arrival.py` and `assets/worlds/arrival/recovery.json` integrate the trolley identity, battery geometry, scene collision, interaction and campaign save.
- `engine/vehicle_asset.py`, `engine/jeep_asset.py`, and `tools/ptc_vehicle_sdk.py` validate and export the semantic coupling contract.
- `engine/renderer.py` and `engine/hud.py` render the wheel pose and status.
- `tests/test_towing.py`, `tests/test_recovery.py`, and `tools/test_vehicle_sdk_blender.py` cover the new contract and gameplay.

The published checkpoint preserves the approved vehicle asset hashes recorded here. See the [asset normalization and release report](M25_1_6_1_ASSET_NORMALIZATION.md) for the subsequent Jeep authoring correction and paths.

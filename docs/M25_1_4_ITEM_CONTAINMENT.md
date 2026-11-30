# M25.1.4 Item registry and vehicle cargo

**Status: Complete and accepted.**

## Existing architecture and integration plan

The expanded Arrival campaign uses `InteractiveScene` for authored objects, access credentials, visibility, collision and contextual actions. `RecoveryScene` adds three stable battery IDs, condition and charge, carry transforms, exclusive battery slots and a Jeep transport-distance gate for the recovery quest. The charger currently supplies preconfigured batteries and has no timed charging simulation. Access cards are collected directly into inventory. Arrival's selector cycles candidates with O and acts with T. Expanded save schemas 3 and 4 preserve world layout, Jeep and pilot state, interactive state and quest observations.

The Vehicle SDK exports selected semantic descendants of the mechanical root, temporarily exposing hidden components and restoring authoring visibility. The Character SDK owns the pilot rig and animations. Cargo should use the existing pilot carry transform and leave the rig alone.

Extend the recovery scene's ownership model and campaign serializer in place. Put product data in a declarative catalog and derive contents from each instance's location. Expose cargo through the existing selector and preserve the battery quest events. Export cargo as mesh-free semantic geometry and resolve its interaction region through the current vehicle transform.

## Protected authoring files

Pre-change SHA-256 values:

| File | SHA-256 |
| --- | --- |
| `assets/blender/jeep_white.blend` | `bcc720dc3c8c8746c6dce3c11dc3239ebeb3fc0f7fa594844878b0d2dee573e7` |
| `assets/models/vehicles/jeep.glb` | `195f28fd14bb65efaaf00550fc5042440fe7261b382aa6c8bfc6849d69400e1a` |
| `assets/blender/trolly_ATAT_773.blend` | `c5e3b86caff1413bd43921637ad760c61cb756a42198c644c9383fb12d678a40` |
| `assets/models/vehicles/trolly_ATAT_773.glb` | `9218478ebc2fc92f849c401876e461f1f4d0c03836ca234372a5b390e4e458b3` |
| `assets/blender/characters/female_pilot.blend` | `049fbebc61f706bd3cdedafac801997ea045e7d5e83d6097fc46b54f849bf5fa` |
| `assets/models/characters/female_pilot.glb` | `8de0ea4f9e818cf2eb77699624fef2580dbc24c1ab2d640bb782051a1d6d0b40` |

The working file calls the cargo collection `Cargos`. It contains `Cargo.001`. The `Hitches` collection contains `hitch_mesh` and `Hitch.001`.

## Item definitions and instances

The catalog is `assets/worlds/arrival/item_products.json`. It defines three parts for five existing instances.

| Part number | Existing instance IDs | Dimensions (width × length × height) |
| --- | --- | --- |
| `atat-industrial` | `battery_a`, `battery_b`, `battery_original` | 1.2192 × 0.6096 × 0.6096 m |
| `hangar-b-access-card` | `office_key` | 0.14 × 0.09 × 0.026 m |
| `crn-329-access-card` | `crane_access_card` | 0.14 × 0.09 × 0.026 m |

The dimensions use the authored campaign box geometry. The asset field supports model references, and these items use their existing procedural boxes. Each part explicitly records unknown mass as `null`. Product validation checks identifiers, capabilities and positive finite measurements where supplied.

Each registry instance has a stable ID, product reference, location, placement and optional state. The three batteries share a part and retain their individual condition, charge and transport distance. The two credential instances retain their existing access scopes and direct collection behavior.

## Containment and transfer

An instance's `Location` is the sole ownership record. It records the location type, owner and compartment where applicable. Container contents are derived by querying instances for that location. The registry validates a proposed set of instances before publishing a transfer. It checks references, portability, compatibility, occupancy and nested ownership chains. Moving a nested container leaves its children owned by the same parent instance. The campaign currently uses world, carried, cargo, inventory, installed and charger-slot locations.

In the recovery scene, T lifts an available battery into Kara's carried slot. The existing carry pose, speed, placement checks and handling distance apply. The Jeep accepts portable carried items and hides stored items from rendering and collision. Boarding and driving use the existing controls. Cargo distance accrues per item and per owning vehicle, so the quest can still recognize the eligible replacement battery when more than one item is stored. Only the battery installed in ATAT-773's compatible bay can power its recovery controls.

The service station retains its authored stock and provides a third, initially empty return position. T returns a compatible carried battery to a free position. Returning a depleted battery preserves its condition and charge. The station has no timed recharge mechanic.

## Jeep asset changes

`Cargo.001` is now a child of the active `Vehicle Root`, retains the authored transform and dimensions, and has a cargo role, `cargo` ID and `Jeep Cargo` display name. Its render visibility is disabled in Blender. The SDK exports a temporary Empty carrying the cargo transform and discards it once export finishes. The Jeep's GLB contains that mesh-free semantic node. The starting GLB visual and texture payload was retained byte-for-byte because a fresh Blender export changed some triangle indices.

The original and updated Blender files were compared for object transforms, parent links, geometry, material slots, collection membership and relative image references. The only intentional authoring changes are on `Cargo.001`. The `Hitches` objects and hierarchy were preserved. The final Jeep authoring file hashes to `de1a208b7e1ed6c8292f6685674625cdb1bc4270dcde2b3e11b4b906d4a100de`. The final Jeep GLB hashes to `d1e9405da0d00c2f32d5a42d8393394c6992acdbb5fe317f25616635c8509911`. The four other protected hashes match the pre-change values.

## Player workflow

- Park near the equipment. Lift a battery with T, approach the Jeep's rear, and use O to select **Jeep Cargo** when needed. Press T on **Store carried item**.
- While empty-handed, press T on **Access cargo**. Cycle the named batteries with O and press T on **Retrieve item**. The HUD shows charge, condition and trolley compatibility. Choose **Close Jeep Cargo**, walk away or board the vehicle to leave browsing.
- At ATAT-773, remove the depleted unit and install the serviceable replacement at the battery bay. Back in Hangar C, select the service station and press T on **Return battery**.

## Persistence and migration

Expanded Arrival saves now use schema 5. They save each instance by ID with its product, location, position and item state. Vehicle and pilot poses, occupancy and quest progress still use the campaign payload. Version 4's Jeep slot maps to the `cargo` compartment on `hangar-jeep`. Its access-card owners move from interactive object state to the same authoritative registry as the batteries. Version 3 receives the existing recovery defaults and keeps its object ownership, actor positions and quest state. Versions 1 and 2 still use their original campaign path. Invalid item references, incompatible locations, duplicate occupancy and ownership cycles are rejected during validation.

## Future extensions

The container definition has optional mass, item-count, usable dimensions and access fields. Count and compatibility checks already serve the specialized slots. Future packing, mass and capacity policies can validate the same transfer proposal. Additional compartment types and nested inventories can reference existing item IDs. Jeep Cargo uses general portability and unlimited storage in this milestone.

## Verification

The Blender 5.0.1 SDK regression exported two compartments, including a rotated and scaled mesh inside an excluded collection. It verified mesh-free output, transform and scale, archive exclusion, and restoration of selection and visibility on success and injected export failure. The runtime Jeep validator passed.

The scripted graphical checks ran in the game renderer on an Apple M3 Pro with OpenGL 4.1. The tests used temporary campaign saves and staged approach and parking waypoints for the long route. The application processed walking with a battery, T storage, O selection, T retrieval, boarding, driving, braking and exiting through the gameplay controls. The check drove with two stored batteries and measured per-instance transport distance, resumed with both items, selected the depleted unit, restored trolley power with the replacement and returned the depleted unit. Quest observations and charge survived the round trips. The captured renderer frames contain no cargo proxy mesh.

- [Walking with the replacement battery](images/m25_1_4/walking-with-replacement.jpg)
- [Carry and store prompt](images/m25_1_4/carry-and-store-prompt.jpg) and [stored battery hidden](images/m25_1_4/stored-and-hidden.jpg)
- [Driving with two batteries](images/m25_1_4/driving-with-two-batteries.jpg)
- [First battery after resume](images/m25_1_4/resumed-cargo-battery-b.jpg) and [O cycling to the depleted battery](images/m25_1_4/cycled-to-depleted-battery.jpg)
- [Replacement retrieved](images/m25_1_4/replacement-retrieved.jpg), [trolley power restored](images/m25_1_4/trolley-power-restored.jpg) and [depleted battery returned](images/m25_1_4/depleted-battery-returned.jpg)

The working-tree baseline ran 528 tests with 527 passing. Its one failure is `test_character_asset.CharacterAssetTests.test_independent_fitted_rest_and_animated_start`. The existing pilot's Run clip starts 0.001397665 m above the test's expected datum. The pilot asset retains its starting hash. The final suite ran 534 tests in 292 seconds with 533 passing and the same pilot failure. All 13 focused item and recovery tests passed.

The user completed and approved all 19 manual acceptance checks. Both continuous routes passed: replacement delivery from Hangar C to ATAT-773 and depleted-battery recovery from ATAT-773 to Hangar C. Cargo interaction, item selection, multiple-item storage, and save and resume with populated cargo all passed. The previously documented Run-clip failure is an accepted pre-existing exception.

Final verification reproduced 533 of 534 passing in the acceptance working tree. An isolated checkout of the staged release passed all 534 tests, both OpenGL recovery scenarios and all 13 focused tests. The staged release uses the pilot assets already tracked on main. Local pilot edits were left unstaged. The Vehicle SDK is 1.0.2 with vehicle contract v1. All 12 local raw-source files retained their preflight hashes.

## Changed files

| Area | Files |
| --- | --- |
| Item catalog and world data | `assets/worlds/arrival/item_products.json`, `assets/worlds/arrival/recovery.json` |
| Ownership, interaction and saves | `game/items.py`, `game/equipment.py`, `game/interactive.py`, `game/arrival.py`, `engine/helmet_information.py` |
| Cargo authoring and loading | `tools/ptc_vehicle_sdk.py`, `engine/vehicle_asset.py`, `engine/jeep_asset.py` |
| Jeep assets | `assets/blender/jeep_white.blend`, `assets/models/vehicles/jeep.glb` |
| Regressions | `tests/test_item_registry.py`, `tests/test_recovery.py`, `tools/test_vehicle_sdk_blender.py` |
| Documentation and captures | `docs/M25_1_4_ITEM_CONTAINMENT.md`, `docs/M25_1_VEHICLE_AUTHORING_SDK.md`, `docs/images/m25_1_4/` |

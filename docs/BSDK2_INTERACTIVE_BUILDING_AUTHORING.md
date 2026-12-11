# BSDK2 — Interactive Building Authoring

Building SDK 1.2.0 extends the accepted 1.1.0 validation interface with undoable authoring controls. It keeps the `ptc.building@1` contract and the canonical embedded SDK workflow. The Building sidebar uses the same validator as background Blender. The report lists individual findings and corrective controls, supports severity filters, **Select Object**, **Copy Report** and **Show Last Report**, and still emits detailed console diagnostics.

## Controls and safeguards

| Sidebar controls | Behavior |
| --- | --- |
| **Create Building Root**, **Assign Selection to Building** | Create a root Empty with a stable definition ID or explicitly adopt selected top-level objects. Adoption keeps their world matrices, existing descendants and collection membership. Retain or activate the destination root when selecting objects in a scene with multiple definitions. |
| **Create Interior Space**, **Assign to Space**, **Assign Semantic Identity** | Create a space Empty and assign stable references. Space membership is metadata. Moving a component between spaces does not reparent it. IDs survive object and collection renames. A deliberate ID change requires reviewing references. |
| **Assign Exterior**, **Assign Interior**, **Assign Shared**, **Assign Authoring Only**, **Assign Walkable Support** | Set compatible scope and roles. Authoring-only meshes use the exclusive `authoring` role with `none` visibility. A floor can be both visual and support. The controls preserve unrelated custom properties and require **Replace Conflicts** for deliberate reassignment. Legacy names provide review hints. |
| **Assign Collision Proxy**, **Create Box Proxy from Bounds** | Classify a simplified mesh or propose a box from a selected mesh’s bounds in building-local axes. Choose the space and query classes. Meshes with degenerate bounds cannot generate a box. |
| **Assign Portal Door**, **Create or Assign Portal Endpoint** | Enter a logical portal ID on the first door or endpoint and reuse it throughout. Each portal needs an inside and outside door visual, plus an approach and arrival Empty on each side. Assigning doors sets their visual scope. New endpoints use the 3D cursor and world heading. Existing endpoints retain their transforms. |
| **Create or Assign Anchor** | Place an Empty at the 3D cursor or adopt an existing Empty. Supported purposes include workstation, spawn, placement and navigation. Workstations retain compatible anchor and workstation roles. |
| **Exterior**, **Interior**, **Collision Proxies**, **Portals and Anchors**, **End Preview** | Preview the active building in the current view layer. Exterior and interior follow scope and show shared visuals. Proxy preview isolates collision components. Portal and anchor preview shows split doors and anchors. Ending or switching previews restores the saved viewport visibility, selection and active object. Save, undo, redo and SDK unload also restore preview state. |

Authoring requires Object Mode. The controls reject duplicate IDs, invalid ownership and inconsistent portal sides. Linked or shared-scene components require a separate editable copy. Adoption operates on selected top-level hierarchies and rejects constrained hierarchies that need separate parenting review. **Replace Conflicts** is for an intentional change to existing PTC fields. These operations do not save the Blender file.

## Activate in a derived bakery file

From the primary workspace on macOS, use the owner’s disposable BSDK1 review as input. Choose a fresh output filename. The verified demonstration already has SDK 1.2.0 embedded if you only want to review the result.

```sh
cd "$HOME/Desktop/Project Tango Charlie"
BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
SOURCE="$HOME/Desktop/PTC Building Review/bakers_shop_bs1_review.blend"
REVIEW="$HOME/Desktop/PTC Building Review/bakers_shop_bs2_review.blend"
test ! -e "$REVIEW" &&
  cp "$SOURCE" "$REVIEW" &&
  "$BLENDER" --background --disable-autoexec --python-exit-code 1 \
    --python tools/ptc_embed_sdk.py -- embed "$REVIEW" --module ptc.building &&
  "$BLENDER" --background --disable-autoexec --python-exit-code 1 \
    --python tools/ptc_embed_sdk.py -- validate "$REVIEW"
```

Open the derived file in Blender 5.0.1 with automatic script execution disabled. Dismiss the script warning with **Ignore** if prompted. In the Text Editor choose the verified `PTC_Building_SDK.py` and run it explicitly. Open the 3D View sidebar with **N** and select **Building**.

## Author Bob’s Oven

1. Click **Validate Building**. Confirm the unclassified review starts with 12 findings. Copy the report if you want a before-and-after record.
2. Click **Create Building Root** and enter `bobs-oven.review`. In the Outliner select the unparented bakery meshes and five workstation empties. Include the root in the selection and make it active. Click **Assign Selection to Building** and confirm. The furnishing meshes already parented to workstations follow their existing parents. Click **Create Interior Space** and enter `bakery`.
3. Select `floor`. Use **Assign Semantic Identity** with ID `floor`, **Assign Shared**, then **Assign Walkable Support** with space `bakery`. Select `walls` and use **Assign Exterior** with ID `walls`. Temporarily reveal hidden objects in the Outliner when selecting them.
4. For each workstation Empty, use **Create or Assign Anchor**, disable **Create at 3D Cursor**, choose **Workstation**, enter the ID shown below and space `bakery`. Classify each furnishing with **Assign Interior** and the ID in the last column.

   | Empty and anchor ID | Furnishing mesh | Furnishing ID |
   | --- | --- | --- |
   | `ingredients` | `ingredients_shelf` | `ingredients.mesh` |
   | `water` | `water_reclimation_unit` | `water.mesh` |
   | `oven` | `bobs_oven` | `oven.mesh` |
   | `counter` | `bakers_counter` | `counter.mesh` |
   | `table` | `bakers_table` | `table.mesh` |

5. Select `door.outside`. Use **Assign Portal Door** with ID `door.outside`, portal `entry`, side **Outside**, space `exterior`. Repeat for `door.inside` with ID `door.inside`, the same portal, side **Inside**, space `bakery`.
6. Set the 3D cursor for each endpoint using the sidebar **View** tab. In **Building**, use **Create or Assign Portal Endpoint**, leave **Create at 3D Cursor** enabled, enter the semantic ID, portal `entry`, and the side, purpose, space and world heading below. These are example placements in Blender coordinates. Review each against the rebuilt floor, doorway and capsule before relying on it.

   | Semantic ID | Side and purpose | Space | Cursor XYZ in meters | World heading |
   | --- | --- | --- | --- | --- |
   | `entry.outside.approach` | Outside approach | `exterior` | (4.60, 0.294, 0.00) | 180° |
   | `entry.outside.arrival` | Outside arrival | `exterior` | (4.15, 0.294, 0.00) | 0° |
   | `entry.inside.approach` | Inside approach | `bakery` | (2.20, 0.294, 0.00) | 0° |
   | `entry.inside.arrival` | Inside arrival | `bakery` | (2.65, 0.294, 0.00) | 180° |

7. For the structural exercise, add a small cube blockout at location (3.45, −1.60, 1.10) with dimensions (0.25, 1.00, 2.20) meters. Adopt it under the root. Use **Assign Authoring Only** with ID `facade.blockout`, then **Create Box Proxy from Bounds** with ID `facade.proxy`, space `exterior` and the Pedestrian and Vehicle query classes. For an existing simplified box, use **Assign Collision Proxy** instead. The demonstration box is a partial facade proposal. A complete collision package requires authored coverage and clearance verification.
8. Try all four previews, then click **End Preview**. Confirm exterior hides the furnishings, interior shows them, shared floor appears in both, and the proxy and endpoint views isolate their intended geometry. Check that selection and visibility return to the prior state. Run **Validate Building** again. The demonstration ends with zero structural errors. Save only the derived file if you want to keep it.

## Initial findings and their resolution

| Count | Initial finding | Resolved through |
| --- | --- | --- |
| 1 | Missing building root | **Create Building Root** with `bobs-oven.review` |
| 1 | Missing schema | **Create Building Root** stamps `ptc.building@1` |
| 1 | Missing portal | **Assign Portal Door** and four **Create or Assign Portal Endpoint** operations |
| 1 | Unclassified `floor` | **Assign Shared** and **Assign Walkable Support** |
| 1 | Unclassified `walls` | **Assign Exterior** |
| 5 | Unclassified workstation empties | **Create or Assign Anchor** with Workstation and existing Empty |
| 2 | Unclassified split-door meshes | **Assign Portal Door** on both sides of `entry` |
| **12** | **Final report: 0 structural findings** | Included interior support and an exterior proxy proposal |

The original bakery objects retained their world matrices and existing furnishing parent links. The walkthrough creates new structural components only in a derived file. See the [authored review file](/tmp/ptc-bsdk3/bakery-final/bob-oven-authored-review.blend) and [finding-by-finding report](/tmp/ptc-bsdk3/bakery-final/authored-report.json).

## Verification

- On macOS with Blender 5.0.1, the disposable walkthrough exercised real authoring operators and all preview modes, verified selection and visibility restoration, and rejected conflicting scope, duplicate identity, invalid portal space, duplicate endpoints and unadopted-object edits. In the graphical Blender review, confirming an assignment through the dialog and using Undo restored the old scope. The graphical zero-findings report retained the approval disclaimer. [Blender verification screenshot](/tmp/ptc-bsdk3/bakery-zero.png)
- The existing synthetic round trip recovered all 14 tagged mesh/empty nodes through the PTC GLB loader. It also checked embedded activation, fingerprint validation, Vehicle coexistence and file-switch cleanup. Vehicle’s existing authoring suite passed.
- A read-only inventory of the disposable female pilot returned identical results with and without the Building catalog entry. Its embedded Character SDK 1.1.0 has a valid self-fingerprint and predates the current Character 1.2.0 catalog. It accounts for the full distribution suite’s `current` assertion. The Character geometry/material fingerprint assertion reproduced with the Building catalog entry removed. TC167’s tail-isolation export reproduced the six extra `TC_Pose_Fighter.001`–`.006` actions on a disposable copy running its own embedded authoring code without Building. These match the BSDK1 baseline observations.
- The offline runtime run reported 745 tests across 71 modules, with five nonpassing modules. Three are the established owner-local fixture exceptions: undeclared AGU-243 asset, generated hangar arrival map and hangar ceiling mesh. The two bakery exceptions are the geometry class setup and the room playback check, both blocked by the legacy single node named `door`. Loopback tests passed when rerun with local socket access.
- The production high-resolution bakery source and runtime GLB were fingerprinted before and after. Their SHA-256 values remain `56a0b4e0a02fff5dde09cefbf503ec1c1869ab423d5240bceb0f679ef6c75e22` and `927c669d60201edd1f4cbcecbf4a014acfa1e603765c48d80d7e05095c8b7586`, respectively. The owner’s review file and the female-pilot and TC167 inputs retained their fingerprints.

## BSDK3 and runtime handoff

The typed component parser and structural report are available for a staged package compiler. The next milestone needs deterministic normalization, staged visual GLB metadata verification, an approved box and support projection, physical collision queries for both sides of every portal and the workstation approaches, and a descriptor that verifies package and projection fingerprints. The owner’s runtime still requires approved exterior collision, exterior and interior render isolation, split-door runtime consumption, explicit portal endpoints, and approved collision and navigation projections. The stale projection gate remains in force. Zero structural errors establish the authored references and declarations. Physical collision, navigation and runtime package approval remain separate.

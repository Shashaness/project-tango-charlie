# BSDK1 — Building SDK foundation

PTC Building SDK **1.0.0** implements read-only inspection, semantic contract validation, and explicit embedded activation in Blender 5.0.1. It follows the accepted [BSDK0 architecture](BSDK0_BUILDING_AUTHORING_ARCHITECTURE.md). This milestone supplies a structural contract and test fixture export. Building package export, production geometry assignment, collision approval and runtime migration remain separate work.

## SDK and sidebar

The [canonical Building add-on](../tools/ptc_building_sdk.py) and the [existing embedding catalog](../tools/ptc_embed_sdk.py) share the SDK ID `ptc.building`, distribution version 1.0.0 and asset contract 1. The DSL is plain Blender object custom properties. The add-on and its embedded Text use the same commands and validator. The Building tab appears in the Blender **3D Viewport → Sidebar (N) → Building**.

- **Inspect Building** reports the active building tree or, for an untagged scene, the scene objects. The report records parenting, collection membership, world matrices, tagged fields, and explicit suggestions from recognized legacy names.
- **Inspect Selection** reports the active object. The sidebar shows its semantic ID, roles, visibility, space and portal association.
- **Validate Building** returns structural issues with a rule, severity, object, field and explanation. Select beside an issue selects the offending object when it is accessible in the active view layer. Complete reports appear as JSON in the Blender console. Validation status shows the last report.
- The inspector and validator change no scene objects, object metadata or saved data. Only the explicit Select action changes selection. Geometry assignment, anchor creation, reversible preview and package export remain reserved for later stages.

## Contract `ptc.building@1`

Each building is an Empty root with a stable definition ID. Semantic components are its descendants. IDs are case-sensitive ASCII strings of 1–80 characters, beginning with a letter or digit and then using letters, digits, period, underscore, colon or hyphen. Component IDs are scoped to the definition. The eventual world instance ID belongs to the world manifest, where it can qualify component references without changing authored IDs. `exterior` is reserved as a regional space reference. An interior space is an explicitly tagged Empty with its own component ID.

| Field | Format and constraints |
| --- | --- |
| `ptc_schema` | Required on the root. Exact string `ptc.building@1`. |
| `ptc_building_id` | Required stable definition ID, unique among definitions in the scene. |
| `ptc_movement_profile`, `ptc_collision_profile` | Optional root declarations. v1 supports `walk_only` and `flat_v1`, respectively, which are the implied profile when omitted. These fields convey no movement authorization. |
| `ptc_id` | Required stable component ID, unique within the building. Object names and collections do not supply fallback IDs. |
| `ptc_role`, `ptc_roles` | At least one declaration. Singular is a string. Plural is a JSON-list string, compiled into a typed list. If both are present, the plural list must include the singular role. Mesh roles are `visual`, `collision`, `support` and `door`. Empty roles are `space`, `anchor` and `workstation`. |
| `ptc_visibility` | `exterior`, `interior`, `shared` or `none`. Visual objects need a visible scope. Other objects may omit it or use `none`. |
| `ptc_space_id` | ID of an explicit interior space or the reserved exterior reference. Required for collision, support, anchor and interior visual records; portal sides must use matching scope. |
| `ptc_proxy_kind`, `ptc_collision_mask` | Required for collision role. v1 recognizes `box` as the proposed proxy kind, with a JSON-list string of query classes `pedestrian`, `vehicle`, `interaction` or `camera`. A label does not certify that the mesh is an acceptable proxy or grant entry. |
| `ptc_portal_id`, `ptc_side` | Paired ID and `inside` or `outside` on door visuals or portal endpoint anchors. Door role requires visual role and matching side visibility. |
| `ptc_anchor_role` | Anchor Empty purpose: `approach`, `arrival`, `workstation`, `spawn`, `placement` or `navigation`. Workstation role requires the anchor role and workstation purpose. |

List strings are capped at 512 characters with 1–8 unique recognized entries. `visual` plus `support` and `anchor` plus `workstation` are compatible combinations. `space` stands alone. Unknown `ptc_*` fields, contradictory roles, type mismatches, unsupported profiles and invalid enum values are structural errors. Unrelated custom properties are allowed without gameplay meaning.

Each portal must have exactly one approach and one arrival anchor per side. Anchors on a side must agree on space. The validator rejects dangling space references, invalid side associations, missing endpoint pairs or duplicate endpoint roles. It requires a classified interior support mesh and an exterior collision mesh with faces. Matrix validation rejects nonfinite, singular, sheared and reflected world transforms. Flags such as `support`, `box` and `arrival` are authoring claims. The validator does not measure support slope, proxy fit, capsule clearance, and doorway or workstation reach. These require staged geometry and authoritative collision queries before approval.

## Bakery inspection and runtime handoff

A clone of `bakers_shop_hirez.blend` was opened with automatic scripts disabled. The inventory found root meshes `floor` and `walls`, collections `inside` and `Doors`, and meshes `door.outside` and `door.inside`. The empties `ingredients`, `water`, `oven`, `counter` and `table` parent their corresponding furnishings. The two unparented door translations in Blender meters are (3.379724, 0.294448, 1.388308) and (3.379724, 0.294448, 0.207904). The full hierarchy and world matrices are in the [disposable inspection report](/tmp/ptc-bsdk1/fixture-final/bakery-report.json). Inspection found no building root schema, reviewed semantic classifications, or explicit portal endpoints. Legacy names were reported as suggestions only.

The lobby/runtime blockers from BSDK0 remain. Exterior collision needs approved building proxies; exterior rendering needs explicit visual scope rather than drawing the interior content; split doors need side-specific visuals and semantic endpoints. Standalone loading still expects a single node named `door`; authoritative loading still fails closed when the exported GLB hash differs from the approved navigation projection. No digest, runtime loader or collision behavior changed. The minimum follow-on is to validate and stage the classified GLB, descriptor and approved proxies, then adapt the existing building, renderer and portal consumers to those records under the existing frame, collision and compatibility gates. SPA2.1A remains intact. No separately identified SPA2.1B implementation was present in the reviewed workspace.

## GLB round trip

The [background Blender fixture](../tools/test_building_sdk_blender.py) creates a root, explicit space, exterior/interior/shared visuals, a support mesh, an exterior proxy, split door visuals, four endpoint empties and a workstation. It verifies selection and report consistency, duplicate and invalid schemas, transform rejection, identity across rename and collection moves, and preservation of data across inspection. It stages the disposable GLB through Blender's Y-up export with custom-property extras. The test reads the GLB JSON independently and compiles the same tags into typed lists. The [PTC loader test](../tools/test_building_sdk_runtime.py) checks all **14 nodes**, including extras, mesh/empty type, parent references and world matrices. It compares against Blender transforms changed to Y-up once, with an absolute tolerance of 2 µm on matrix entries.

The distribution test detects an altered embedded Text fingerprint, verifies that loading with scripts disabled leaves the SDK inactive, explicitly activates the Text, and exercises register/unregister. It checks co-activation with Vehicle and automatic cleanup on switching files. The canonical Vehicle, Character and Aircraft distribution paths were retained.

## Owner activation and acceptance

From the primary workspace, create a derived copy and embed the SDK explicitly. Use a fresh output filename to preserve any existing review copy.

```sh
cd "$HOME/Desktop/Project Tango Charlie"
mkdir -p "$HOME/Desktop/PTC Building Review"
REVIEW="$HOME/Desktop/PTC Building Review/bakers_shop_bs1_review.blend"
BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
test ! -e "$REVIEW" &&
  cp assets/blender/buildings/bakers_shop_hirez.blend "$REVIEW" &&
  "$BLENDER" --background --disable-autoexec --python-exit-code 1 --python tools/ptc_embed_sdk.py -- embed "$REVIEW" --module ptc.building &&
  "$BLENDER" --background --disable-autoexec --python-exit-code 1 --python tools/ptc_embed_sdk.py -- validate "$REVIEW"
```

Open the derived file in **Blender 5.0.1** with automatic script execution disabled. In the Text Editor select the verified `PTC_Building_SDK.py` and choose **Run Script**. Open the Building sidebar. Inspect the building and each door, then Validate Building. Expect the untagged copy to report missing root/schema, support and collision classifications, and portal endpoints. Select a reported object and verify that only selection changes. Switch Blender files to verify the embedded SDK unloads. Save only the derived file if you choose to keep it.

BSDK2 can add undoable role and anchor assignment, an editable logical portal workflow, and reversible render/collision previews. Physical clearance, authoritative projection compilation and installation remain later gates.

## Verification results

- **Building SDK** passed the focused background test on macOS with Blender 5.0.1. The existing PTC loader recovered all 14 synthetic fixture nodes. Interactive sidebar review is pending owner acceptance.
- **Authoring regressions** passed for Vehicle. Character registration and preparation passed, then the production fingerprint assertion failed. The distribution inventory verified the embedded fingerprints for jeep, ATAT, TC167 and female pilot. Female pilot embeds Character SDK 1.1.0, which the catalog marks outdated, so the existing distribution suite's `current` assertion failed. TC167 passed 11 of 12 tests. Its scorpion tail isolation/reopen test found extra `TC_Pose_Fighter.001` through `.006` actions.
- **Offline runtime** reported 745 tests across 71 modules. The three established owner-local fixture exceptions were the undeclared AGU-243 asset, the generated hangar arrival map and the hangar ceiling mesh.
- **Current bakery runtime exceptions** were the `BuildingGeometryTests` class setup and the bakery portion of the camera/animation parity test. Both are blocked by the legacy `door` lookup against the split-door GLB. The stale authoritative projection remains a separate runtime integration blocker.

### Production SHA-256 fingerprints

The before and after fingerprints matched for both files.

| Production asset | SHA-256 |
| --- | --- |
| `assets/blender/buildings/bakers_shop_hirez.blend` | `56a0b4e0a02fff5dde09cefbf503ec1c1869ab423d5240bceb0f679ef6c75e22` |
| `assets/models/buildings/bakers_shop.glb` | `927c669d60201edd1f4cbcecbf4a014acfa1e603765c48d80d7e05095c8b7586` |

## Building SDK 1.1.0 validation report

In the **Building** tab, **Validate Building** opens the report immediately. The
scrollable list shows severity, rule and object. Select a row to read the
affected field, explanation and suggested corrective action. Use **Select
Object** on an object finding to select it in the active view layer. Scene-wide
findings have no object selection. Switch to Object Mode if selection is
unavailable.

The **Errors**, **Warnings** and **Information** buttons filter the list.
**Copy Report** copies all findings as readable text. **Show Last Report**
reopens the latest validation for the current scene, including after an
inspection. Run **Validate Building** again after changing the scene. The
report covers structural metadata. Physical collision and clearance,
navigation approval and runtime package approval have their own checks.
Detailed JSON remains available in Blender's console for engineering use.

Use the activation commands above with a fresh derived filename to embed SDK
1.1.0. The disposable bakery review showed the same 12 errors as before.

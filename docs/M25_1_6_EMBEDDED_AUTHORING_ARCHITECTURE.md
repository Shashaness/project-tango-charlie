# M25.1.6 Embedded Asset Authoring Architecture

Blender 5.0.1 opens each active PTC authoring source with its own sidebar tools when the file is trusted. Press **N** in the 3D Viewport and select the asset's tab.

| Authoring source | Tab | SDK ID | SDK version | Contract |
| --- | --- | --- | --- | --- |
| `assets/blender/vehicles/TC167.blend` | Aircraft | `ptc.aircraft` | 1.0.0 | 1 |
| `assets/blender/vehicles/jeep_white.blend` | Vehicle | `ptc.vehicle` | 1.1.0 | 1 |
| `assets/blender/vehicles/ATAT_773.blend` | Vehicle | `ptc.vehicle` | 1.1.0 | 1 |
| `assets/blender/characters/female_pilot.blend` | Character | `ptc.character` | 1.1.0 | 1 |

See the [M25.1.6.1 normalization report](M25_1_6_1_ASSET_NORMALIZATION.md) for
runtime paths, export defaults, and the current acceptance results. The
preservation evidence and verification results below record the original M25.1.6
checkpoint.

## Architecture

TC167 established the pattern of a Python Text datablock working alongside file-local manifests and Blender Actions. Its authoring guide used manual execution from the Text Editor. The starting file had **Register** disabled, and its `TC167_Action_Controls.py` slot contained a report script. Running that Text wrote a report. The repository's `tools/tc167_authoring_controls.py` contained the sidebar implementation. This milestone distributes that implementation into the existing slot and keeps the Text Editor entry point. It reuses the TC167 operators, manifest, and pose handlers.

The canonical sources are `tools/tc167_authoring_controls.py`, `tools/ptc_vehicle_sdk.py`, and `tools/ptc_character_sdk.py`. Edit these sources in the repository. The embedding utility builds a self-contained executable Text for each module from the registry entry, shared lifecycle in `tools/ptc_embedded_lifecycle.py`, canonical implementation, and activation entry point. It sets Blender's Text **Register** option. The header records the SDK ID, version, authoring type, contract version, entry points, and SHA-256 of the UTF-8 Text body. Validation checks the fingerprint, header and executable metadata agreement, configured Text name, Register flag, and current canonical distribution.

The installed Texts declare the asset's authoring modules. Several distinct SDK IDs can coexist in one file. Initial types are `aircraft`, `vehicle`, and `character`. Additional registry entries can use identifiers such as `work_station`, `gantry`, `structure`, `equipment`, and `machinery`. These types and SDK IDs live in authoring code. Runtime roles and objects retain their existing contracts.

The sidebar shows the SDK name, SDK version, authoring type, contract version, and **Embedded** mode. Vehicle and Character advance to 1.1.0 for the new distribution and lifecycle. Aircraft 1.0.0 is the first explicitly versioned distribution of the existing controls. Contract versions continue at 1.

### Registration and switching files

Blender runs each registered Text on a trusted open. The shared lifecycle stores active module registrations in the process driver namespace, keyed by SDK ID. Panels, operator polls, and file-specific handlers check applicability against the active Text's Blender session ID. An explicit rerun replaces the previous registration for that module. One persistent `load_pre` dispatcher unregisters all current module classes, scene properties and SDK handlers before the next file opens. The dispatcher is idle in unrelated files. Vehicle teardown also clears transient wheel previews. Existing saved operator settings are Blender Scene properties backed by file data.

When a known legacy Vehicle or Character add-on owns its old panel, the embedded SDK can retire it for that session before registering. The process leaves Blender preference entries and other add-ons alone. Manual removal is still necessary to prevent the old global sidebars from appearing when a fresh Blender session opens an unrelated file first.

Vehicle and Character use Blender's glTF exporter. Blender 5.0.1 also supplies the Rigify tools used by **Generate Fitted Rigify Controls**. The pilot retains its generated Rigify UI Text, packed images, and deform Actions. Optional operations that append geometry or retarget motion still take a user-supplied source file. Copies of the four assets outside the repository can run, validate, and export locally.

## Trust and manual activation

Open a file you trust using Blender's file-specific **Trusted Source** option. This lets Blender execute registered Texts and any other embedded Python in that file. With automatic execution blocked, the SDK sidebar is absent until activation. For a trusted file that you opened with scripts disabled, switch an editor to **Text Editor**, choose the applicable Text below, and press **Alt-P** or select **Run Script**. Return to the 3D Viewport and press **N**.

| Tab | Embedded Python Text |
| --- | --- |
| Aircraft | `TC167_Action_Controls.py` |
| Vehicle | `PTC_Vehicle_SDK.py` |
| Character | `PTC_Character_SDK.py` |

Manual execution of an SDK Text activates that SDK for the current open file. Other embedded scripts, including the generated Rigify UI, follow Blender's own execution rules. Keep global Auto Run Python Scripts preferences as they are. Use the repository-side validator to check the distribution before deciding to trust a file. SHA-256 identifies the distributed source. Blender controls permission to execute it. [Blender scripting and security](https://docs.blender.org/manual/en/latest/advanced/scripting/security.html)

## Embed, update, and inspect

Run these commands from the repository root. Save and close any working asset first so its open session cannot overwrite the update.

```sh
BLENDER=/Applications/Blender.app/Contents/MacOS/Blender

ptc-sdk() {
  "$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
    --python tools/ptc_embed_sdk.py -- "$@"
}

ptc-sdk report assets/blender/vehicles/TC167.blend
ptc-sdk validate assets/blender/vehicles/TC167.blend assets/blender/vehicles/jeep_white.blend \
  assets/blender/vehicles/ATAT_773.blend assets/blender/characters/female_pilot.blend

# A single authoring source
ptc-sdk embed --module ptc.character assets/blender/characters/female_pilot.blend

# A selected set of vehicles
ptc-sdk embed --module ptc.vehicle assets/blender/vehicles/jeep_white.blend \
  assets/blender/vehicles/ATAT_773.blend

# A saved working file that explicitly needs both modules
ptc-sdk embed --module ptc.vehicle --module ptc.character /path/to/working.blend
```

Use the same `embed` command for first installation and updates. It reads canonical source from the checkout that contains the utility. `report` lists distributions, including legacy Texts, outdated versions or source, invalid fingerprints, and duplicates. `validate` exits unsuccessfully when it finds one of those conditions or the selected file lacks an SDK. Review duplicates before explicitly providing `--prune-duplicates` for selected SDKs. Repeating an up-to-date embedding leaves the file bytes intact. Changed distributions are staged and saved with the original blend compression mode and relative paths. The utility preserves unrelated Texts. Changes to runtime asset contracts require a separate migration.

To add an authoring module, create a canonical Python source with `register()` and `unregister()`, use file applicability checks on its operations and panels, and pair any RNA properties and handlers with teardown. Register its unique SDK identifier, type, version, contract version, Text filename, and any required companion Texts in `tools/ptc_embed_sdk.py`. Choose a dedicated panel category and include the shared SDK info. Embed it on a selected working asset and test trusted and manual opening, switching, and export.

## Asset selection and preservation

The implementation started at Git `e6afdb4` on a dirty tree with local vehicle, pilot, towing, recovery, and runtime GLB edits. Hashes were taken from those working files before embedding. This update targets the active sources listed above.

| Other Blender files inspected | Authoring use |
| --- | --- |
| `TC167.blend`, `TC167_Animated.blend`, `TC167_Complete.blend`, `TC167_Authoring copy.blend` | Aircraft source or archived milestones, each with its own historical workflow. |
| `jeep.blend`, `jeep copy.blend` | Legacy Jeep references. Embed Vehicle on a derived copy before using the migration operation. |
| `pilot.blend` | Legacy pilot rig and locomotion reference. The current Character contract applies to independently fitted assets such as the female pilot. |
| `characters/female_pilot copy.blend`, root-level `female_pilot.blend`, local backups | Character working copies or historical assets. The active release source is under `assets/blender/characters/`. |
| `environment/hangar.blend`, `environment/repair_station.blend` | Environment assets. |
| `assets/source/*.blend` | Raw Jeep, trolley, crane, hangar and pilot inputs. Use derived working copies for SDK embedding. |

The protected-data comparison covers object hierarchy and transforms, object/scene custom metadata, mesh topology and weights, UVs, material settings and links, packed image bytes, armatures, animation bindings and Actions, and unrelated Texts. Identical object and scene fingerprints cover wheel hubs and pivots, cargo and collision volumes, coupling anchors, and TC167 transformation configuration. The evidence records the four Blender files' before and after hashes, semantic inventory counts and fingerprints, and SHA-256 comparisons for every runtime GLB and raw Blender source. [Preservation evidence](M25_1_6_EMBEDDED_AUTHORING_EVIDENCE.json)

## Verification

The embedded SDK harness copies the four sources into a temporary workspace outside the repository and creates an unrelated Blender file. It covers trusted and manual activation, registration and explicit teardown, fingerprint and version reporting, stale and tampered distributions, repeat and multi-module embedding, duplicate handling, unrelated Text preservation, file switches and reopens, and scratch exports. It exercises TC167 configuration selection and endpoint validation, both vehicle exports and ATAT coupling assignment, and character validation, export and Walk preview.

```sh
export BLENDER_USER_RESOURCES="$(mktemp -d)"
"$BLENDER" -b --factory-startup --python-exit-code 1 \
  --python tools/test_embedded_sdk_blender.py

"$BLENDER" --factory-startup --python tools/test_embedded_sdk_blender.py \
  -- --screenshots /tmp/ptc-embedded-gui

"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python tools/ptc_authoring_inventory.py -- /tmp/ptc-authoring-inventory.json \
  assets/blender/vehicles/TC167.blend assets/blender/vehicles/jeep_white.blend \
  assets/blender/vehicles/ATAT_773.blend assets/blender/characters/female_pilot.blend
```

### Results

| Check | Result |
| --- | --- |
| Embedded SDK headless regression | Passed on Blender 5.0.1 with factory startup and isolated user resources. Includes a protected-data round trip for the ATAT-773 and female pilot. |
| Blender GUI regression | Passed all seven file openings in one isolated process, including scratch validation and export by asset type and scratch ATAT coupling assignment. |
| Legacy add-on coexistence | Passed using isolated copies of the installed legacy add-ons. The embedded SDK retired both for the session and preserved their preference entries and the enabled Rigify extension. |
| Existing Vehicle SDK and original pilot rig harnesses | Passed export, wheel assignment and the original pilot's IK/FK deformation checks. |
| Existing Character SDK harness | Blank scene checks passed. Its original-mesh fingerprint assertion failed on the pre-change working pilot too. A separate bridge check reproduced the same left-hand neutral calibration assertion before and after embedding. The embedded pilot validates, previews, and exports in the new harness. |
| Existing TC167 authoring harness | 11 of 12 passed. The remaining separation fixture emits six suffixed `TC_Pose_Fighter` Actions that the strict exporter rejects. The same failure reproduced with the pre-change canonical controls and pre-change asset on a scratch copy. |
| Complete PTC Python suite | 548 of 549 passed both before and after embedding. The sole failure was the documented female pilot Run first-frame ground datum, 0.001397665 m high. |
| Protected assets and runtime GLBs | All compared data matched apart from the four SDK Texts. All 13 GLBs, ten raw Blender sources, and ten other inventoried Blender files matched their starting SHA-256 values. |

The screenshots show the same Blender process opening [the unrelated file](images/m25_1_6/01_unrelated.png), [TC167](images/m25_1_6/02_TC167_Authoring.png), [the Jeep](images/m25_1_6/03_jeep_white.png), [ATAT-773](images/m25_1_6/04_trolly_ATAT_773.png), [the female pilot](images/m25_1_6/05_female_pilot.png), [the Jeep again](images/m25_1_6/06_jeep_white.png), and [the unrelated file again](images/m25_1_6/07_unrelated.png).

The legacy TC167 activation audit also regenerated its ignored external `assets/blender/TC167_Last_Report.json` report. The report Text saved in the Blender asset matched its pre-change fingerprint.

## Manual acceptance and add-on removal

1. Save and close the active asset editing session. In Blender Preferences, disable **PTC Vehicle** and **PTC Character** under **Add-ons**. Remove both installed copies through Blender's add-on management UI, then restart Blender.
2. Open an unrelated file and press **N** in its 3D Viewport. Check that the PTC authoring tabs are absent.
3. In the same process, open TC167 as trusted and check **Aircraft**. Switch to the white Jeep and check **Vehicle**. Switch to ATAT-773 and verify **Vehicle** and the existing coupling controls. Switch to the female pilot and check **Character**. Check at each step that the other PTC tabs are absent.
4. Reopen the Jeep and confirm one Vehicle panel. Reopen the unrelated file and confirm the PTC tabs are absent.
5. Open one trusted asset with automatic scripts disabled and run its SDK Text manually. Check the sidebar version and run validation or export to a scratch path. Use a trusted reopen if you also need the pilot's generated Rigify UI.

The user reported completing ten M25.1.6 manual acceptance checks. The [final release verification](M25_1_6_1_ASSET_NORMALIZATION.md#final-release-verification) records the exact candidate, Jeep correction, and separate M25.1.6.1 automated results.

# M25.1.6.1 Asset directory and naming normalization

The active Blender sources and runtime GLBs now share categories, basenames and exact capitalization. The Blender layout already present in the working tree was used as the source of truth, including its plural `archives/` directory. The local and remote `main` checkpoints both point to `e6afdb4` (`m25.1.4-item-containment`). The release was prepared as two separate checkpoints from that base.

## Path map

Before the manual Blender reorganization, the active vehicles and legacy sources were directly under `assets/blender/`. Runtime models for both active and historical vehicles shared `assets/models/vehicles/`. The following table gives the active pairs and the prior relative paths. Each Blender path is relative to `assets/blender/` and each GLB path to `assets/models/`.

| Asset and role | Previous Blender path | Current Blender path | Previous GLB path | Current GLB path |
| --- | --- | --- | --- | --- |
| TC167, active aircraft | `TC167_Authoring.blend` | `vehicles/TC167.blend` | `vehicles/tc167_authoring.glb` | `vehicles/TC167.glb` |
| ATAT-773, Arrival recovery equipment | `trolly_ATAT_773.blend` | `vehicles/ATAT_773.blend` | `vehicles/trolly_ATAT_773.glb` | `vehicles/ATAT_773.glb` |
| White Jeep, active ground vehicle | `jeep_white.blend` | `vehicles/jeep_white.blend` | `vehicles/jeep.glb` | `vehicles/jeep_white.glb` |
| Female pilot, active character | `characters/female_pilot.blend` | unchanged | `characters/female_pilot.glb` | unchanged |
| Hangar, shared structure | `environment/hangar.blend` | unchanged | `environment/hangar.glb` | unchanged |
| Repair station, Hangar A workshop prop | `environment/repair_station.blend` | unchanged | `environment/repair_station.glb` | unchanged |

The four embedded sources and both environment sources have runtime counterparts. CRN-329, the tower, most airport infrastructure and the other procedural world objects are assembled by the game. The high-resolution crane and other raw modeling material remain under `assets/source/`. No crane runtime model was generated. The hierarchy fixture remains `assets/models/test/hierarchy_test.glb`.

### Historical assets

| Previous location | Current location | Use |
| --- | --- | --- |
| `assets/blender/TC167.blend` | `assets/blender/archives/TC167.blend` | Original aircraft source. |
| `assets/blender/TC167_Animated.blend`, `TC167_Complete.blend`, `TC167_Authoring copy.blend` | Same basenames under `assets/blender/archives/` | Older authoring milestones and local copy. |
| `assets/blender/jeep.blend`, `jeep copy.blend` | Same basenames under `assets/blender/archives/` | Legacy Jeep geometry and migration reference. |
| `assets/blender/pilot.blend` | `assets/blender/archives/pilot.blend` | Original rig and retargeting reference. |
| `assets/models/vehicles/tc167.glb` | `assets/models/archives/tc167.glb` | Explicit original-model fallback, prototype inspection and legacy animation. |
| `assets/models/vehicles/tc167_animated.glb`, `tc167_complete.glb`, `tc167_prototype.glb`, `tc167_authoring_old.glb` | Same basenames under `assets/models/archives/` | Comparison fixtures, older builds and an ignored local copy. |
| `assets/models/characters/pilot.glb` | `assets/models/archives/pilot.glb` | Explicit compatibility registry entry and rig tests. Current manifests spawn `female_pilot`. |

Runtime manifests and recovery configuration explicitly name their models. There is no archive scan feeding the game. The validator excludes archives and test fixtures from its active catalog and checks the archived pilot only through its explicit compatibility entry. The original aircraft remains available to development modes by explicit reference.

The normalization updated runtime manifests, recovery registration, default model loaders, legacy paths, exporters, embedded authoring defaults, tests, and current guides. Historical milestone reports and the original M25.1.6 evidence retain their original filenames and hashes.

## Export and preservation

Leave **GLB Output** or **Runtime GLB** blank, or use the Aircraft export dialog's initial filename, to map `assets/blender/<category>/<basename>.blend` to `assets/models/<category>/<basename>.glb`. A standalone saved file defaults to a sibling GLB with the same basename. An explicit scratch path remains available. Embedded export from a Blender archive is blocked when the destination is inside runtime assets. The command-line aircraft and Jeep exporters also protect the active destination from archived sources.

The four distributions were rebuilt from the canonical SDK sources. All fingerprints validated. Aircraft remains 1.0.0 and Vehicle and Character remain 1.1.0. Contract version 1 is unchanged. The changes clear obsolete saved export paths and repair the female pilot's archived locomotion reference and TC167's relative reference-image paths. The TC167 reference image stays in `assets/blender/images/`.

All 13 GLBs match the exact bytes present at the start of this milestone, including the approved active aircraft and ATAT release models. The protected mesh, material, animation, rig, transform and mechanical inventories also match. The evidence covers all 39 inventoried Blender files, GLBs and Blender backup files under `assets/`, as well as the two original local campaign saves. [Path and hash evidence](M25_1_6_1_ASSET_HASHES.json)

Runtime references changed independently of logical IDs and contracts. `tc167`, `hangar-jeep`, `pilot_01`, `trolley`, battery IDs, cargo locations and magnetic anchor names retain their meanings. Schema 6 is unchanged. A new schema 6 save restored a powered latched trolley. Copies of the existing schema 6 and schema 4 campaigns also resumed in OpenGL, and the originals matched their starting hashes.

The filesystem has case-insensitive Git handling enabled. Future staging must record the new `vehicles/TC167.glb` with uppercase **TC** and the original `archives/tc167.glb` with lowercase **tc**. Check the staged names on publication.

## Why the trolley was absent from the old site

The fresh-campaign placement override from M25.1.5.1 is still active. Before and after normalization, a fresh Arrival campaign created the persistent `trolley` instance and drew it at **X 383.000 m, Z 4480.000 m, heading 000°**. The model loaded at its approved 5× scale. The collision bounds center is over that datum, while the authored model origin is approximately **(382.229, 0.914, 4479.250) m**. The trolley is about 69 m east and slightly north of its earlier **(315, 4470) m** site. Existing schema 6 saves restore their own trolley position.

The placement difference explains why searching the old area misses it. The baseline and normalized renderer both loaded the model and registered its visual, four wheels, six collision sections and battery attachment. At the new site the trolley was visible before restoring power. Placement and quest logic were left as configured. [Fresh campaign screenshot](images/m25_1_6_1/00-fresh-atat.png)

## Normalization working-tree verification

Run the asset, campaign and Blender checks from the repository root.

```sh
.venv/bin/python -m tools.validate_asset_references
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m tools.check_towing_gl backups/M25.1.5.1/arrival.json /tmp/ptc-towing-check
.venv/bin/python -m tools.check_transformation_gl --locomotion

BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
export BLENDER_USER_RESOURCES="$(mktemp -d)"
"$BLENDER" -b --factory-startup --python-exit-code 1 --python tools/test_embedded_sdk_blender.py
"$BLENDER" --factory-startup --python tools/test_embedded_sdk_blender.py -- --screenshots /tmp/ptc-blender-check
```

- The active asset validator loaded all six active models and the explicitly referenced legacy pilot. Exact capitalization, category and basename matching, and archive exclusion have regression coverage.
- The complete Python suite passed 550 of 551 tests. The sole failure was the known female pilot Run first-frame datum, 0.001397665 m above ground. The 549-test baseline had the same failure.
- Focused towing, recovery and Arrival layout and persistence checks passed all 32 tests. OpenGL verified inspection, removal and installation of the battery, 7.62 m of straight towing, circles in both directions, reverse, stationary release, reacquisition and a powered schema 6 resume. The copied collision fixture stopped at the crane support and reversed 1.42 m after resume with the latch intact. The tool stages the actor and replacement battery only in its disposable campaign. [Coupled](images/m25_1_6_1/05-reconnected.png) · [Resumed](images/m25_1_6_1/05b-fresh-resumed.png) · [Collision recovery](images/m25_1_6_1/08-escaped-after-resume.png)
- TC167 rendered in Fighter, VTOL and Battledroid configurations. The authored transition, reversal and locomotion check passed three repeated GPU uploads. A staged Arrival render exercised the pilot's Idle, Walk and Run movement, Turn playback, the seated palette, Jeep driving and exit, all three hangars, the instantiated repair station and the procedural crane. The separate historical sandbox walk-through stopped at its first waypoint and the optional landing-animation diagnostic observed only IDLE. [Fighter](images/m25_1_6_1/FIGHTER.png) · [VTOL](images/m25_1_6_1/VTOL.png) · [Battledroid](images/m25_1_6_1/BATTLEDROID.png) · [Seated](images/m25_1_6_1/pilot-seated.png) · [Repair station](images/m25_1_6_1/repair_station_01.png)
- Blender 5.0.1 completed all seven graphical file switches in one isolated process, including the two unrelated-file checks. Embedded default and override path checks, manual activation, standalone export for Aircraft, ATAT-773 and Character, and protected-data round trips passed. The embedded regression reports one asset-specific export blocker. In the current Jeep Blend, `Mesh0` and `Mesh0.001` both carry the semantic ID `jeep.body` under the active root. The pre-normalization Blend with its original SDK reproduced the same rejection. Both meshes and tags were preserved. The approved Jeep GLB loads and drives. [Aircraft tab](images/m25_1_6_1/blender-02_TC167.png) · [Jeep tab](images/m25_1_6_1/blender-03_jeep_white.png) · [ATAT tab](images/m25_1_6_1/blender-04_ATAT_773.png) · [Character tab](images/m25_1_6_1/blender-05_female_pilot.png) · [Unrelated file](images/m25_1_6_1/blender-07_unrelated.png)
- The existing Vehicle SDK and original pilot rig harnesses passed. TC167 had the same 11 of 12 result as M25.1.6, with six suffixed Actions rejected by the strict separation-fixture exporter. The Character SDK harness reproduced its known comparison against the original female-pilot mesh; the current Character source passed embedded validation and export.

## Manual acceptance route

Launch a fresh campaign with a new disposable save path. Resume the normal campaign with the second command.

```sh
acceptance_dir="$(mktemp -d)"
.venv/bin/python main.py --campaign --new-campaign --campaign-save "$acceptance_dir/arrival.json"
.venv/bin/python main.py --campaign --campaign-save saves/arrival.json
```

To resume the disposable run instead, use `--campaign --campaign-save "$acceptance_dir/arrival.json"` in the same shell.

| Landmark | Arrival coordinates in meters (X, Y, Z) |
| --- | --- |
| TC167 crash site | (39.169, 0, 4854.771), spawn heading 057° |
| Jeep garage | Garage (83.770, 0, 4754.158), Jeep start (83.770, 0, 4750.158) |
| ATAT-773 | (383.000, 0, 4480.000), heading 000° in a fresh campaign |
| CRN-329 | Chassis (322, 0.72, 4483), control station (318, 1.10, 4482) |
| Hangar A | (300, 0, 4360), with the repair station at the workshop anchor |
| Hangar B | (300, 0, 4490) |
| Hangar C | (300, 0, 4610), battery service at approximately (306, 1, 4600) |

1. Start at the crash site. Walk and run to the garage southeast of the crash, board the Jeep with **Enter**, release the parking brake with **P**, and check steering and exit/re-entry.
2. Follow the airport recovery apron to Hangars C and B. From CRN-329's chassis, move about **61 m east and 3 m south** to find ATAT-773. From the center of Hangar B, it is about **83 m east and 10 m south**. Inspect the trolley with **Shift+T**, using **O** to cycle targets.
3. Follow normal battery access and delivery from Hangar C. Use the Jeep cargo compartment, remove the depleted battery and install the serviceable unit with **T**. Check powered status and the attachment with **F9**.
4. Back into the receiver below 0.5 m/s. Stop during acquisition and confirm the green latch. Tow in both directions, stop, release with **F10**, reattach, then save and resume. Use a separate saved playthrough for collision recovery near the crane supports.
5. Visit Hangar A and its workshop. Use normal progression in Arrival. For immediate aircraft flight and transformations, run `.venv/bin/python main.py --sandbox --enemies 0 --vehicle-model assets/models/vehicles/TC167.glb`. The crane is inspectable scenery in Arrival.

## Final release verification

The user moved the spare wheel on the rack after separating it from the body. The separation temporarily produced two objects tagged `jeep.body`. The user joined the geometry, retained `Mesh0`, and saved the source before final verification. The corrected root contains one `jeep.body` and validates all 22 vehicle components. The user-saved file retained an older distribution and export destination. Only the isolated release copy received the current Vehicle SDK and blank export override. Its derived destination is `assets/models/vehicles/jeep_white.glb`.

The current runtime Jeep already contains the spare-wheel edit. The scratch export and release GLB have identical positions, UVs, normals, material factors, packed image bytes, and component matrices, hierarchy and semantic metadata. The fresh export uses different triangle ordering and triangulation on a small subset of faces. The approved runtime file was retained. Its hash differs from the earlier M25.1.5.1 asset, which predates the spare-wheel edit. The release retains the approved pilot from the parent checkpoint and embeds Character 1.1.0 in its corresponding source. The locally edited pilot was preserved in the original workspace. [Release-specific hashes](M25_1_6_1_RELEASE_ASSET_HASHES.json)

The user reported completing ten M25.1.6 manual acceptance checks. The M25.1.6.1 gameplay observations in this report come from the automated OpenGL runs. Final headless and graphical Blender checks activated, validated and scratch-exported all four assets, including the corrected Jeep. The release OpenGL checks covered all six runtime assets, battery and cargo operations, towing and collision recovery, and resumed disposable copies of schemas 6 and 4. The unchanged local pilot Run datum remains a working-tree exception. The release Character provenance and byte-reproducibility checks pass with the approved pilot. The left-hand neutral-pose calibration and TC167 suffixed-Action fixture remain known Blender harness exceptions.

# M26.2.1 female pilot asset integration

The original workspace's `assets/blender/characters/female_pilot.blend` contains the authored geometry, skinning and Run edits. Blender 5.0.1 exported the isolated copy byte for byte to the original workspace's edited runtime GLB. Both candidate files retain their established names.

| Asset | SHA-256 |
| --- | --- |
| M25.1.6.1, M26.1 and M26.2 Blender | `f071dc9b588a1a5eb49fc7241f10874df900ff16663db48feb08c1a48c3fd07f` |
| M25.1.6.1, M26.1 and M26.2 GLB | `d1c045b27d582fc54c2b8e51845b91def1a5f8966496180e996d53d2371067c4` |
| Edited candidate Blender | `bc11b2195ea43c5b9d9db0b4ad9193676c9711fb04b3b8263ef4bdea369c6290` |
| Recovered edited GLB and scratch export | `8de0ea4f9e818cf2eb77699624fef2580dbc24c1ab2d640bb782051a1d6d0b40` |
| Corrected Blender | `253601a799aa3f427f6e203b2f5a46563ecc822bc99906af6f47d354c4049055` |
| Corrected GLB | `02556891f1df8df731184e7cd5c45d7bc2856e4cb947485a6b79255f94997b5d` |

Blender comparison covered the release asset, active original asset, original `.blend1`, root-level Blender file and three pre-animation or pre-contact backups. The `.blend1` shares the active file's mesh and Action fingerprints. The root-level and pre-animation candidates retain the 5,479-vertex mesh and use a historical 17-frame Run. The Q1.2 pre-contact backup uses the historical 18-frame Run. Both networking checkouts match the release assets. The recovery inventory preserves the source and runtime candidates.

## Authored differences and export

The edited mesh has 5,443 vertices, 10,894 edges, 5,391 faces and 10,671 triangles. The historical Blender mesh has 5,479 vertices, 10,950 edges and 5,413 faces. Exact position matching found 36 removed positions and 1,570 retained positions with changed positive bone-weight assignments. All 19 deform group names are present, with different group ordering. The armature, material and packed image fingerprints match the historical release. The UV data accompanies the edited mesh topology.

Idle, Walk, Turn and Seated have the same Action fingerprints as M26.2. The Run NLA track binds the edited Action named `walk` to `OBCharacter Deform`. Its 0–18 frame range and 190 F-curves match the historical Action's counts, while its keyframe fingerprint changes from `62f8db2061bb` to `082432babb35` (SHA-256 prefixes). The runtime exports the NLA track as `Run` alongside Idle, Walk, Turn and Seated. The SDK validated mesh transforms, armature mapping, one armature modifier, normalized skin weights and all five Action bindings. The scratch GLB passed joint, skin, metadata and embedded texture validation.

The embedded Character SDK is 1.1.0 with valid fingerprint `a2a21a26e379606cff675989eeaf3952afbf565b2e36434e192d0ffad6fa207f`. The distribution utility verified the existing embedded copy. The automatic export maps the canonical Blender path to the corresponding path under `assets/models/characters`.

## Recovered Run contact

`test_independent_fitted_rest_and_animated_start` fails on the edited Run at +1.397665 mm at frame zero. Sampling the 0.6-second loop at 120 Hz yielded the following lowest skinned vertex relative to the placement plane.

| Run Action | Start | Cycle minimum | Cycle maximum |
| --- | ---: | ---: | ---: |
| Historical | +0.020 mm | −1.173 mm | +103.136 mm |
| Edited | +1.398 mm | −31.317 mm at 0.375 s | +197.000 mm |

Diagnostic replay bound each Run to both meshes with the same deform bone names. Both meshes reproduced the same per-Action contact extrema. The edited Action's hips start about 60.6 mm higher, and the lowest boot geometry penetrates the render datum by about 31 mm during the cycle. The player collision and ground support use a simulation capsule. The display mesh follows the simulated feet placement, so the discrepancy affects visual grounding without moving the collision capsule. The original Run regression assertion remains in force.

The Arrival and default sandbox manifests select the canonical GLB through the player spawn. Network local and remote rendering load the same manifest asset, and the Jeep driver draws that same pilot using its Seated palette. The network launcher uses the same client entry point. The standalone aircraft reuses the on-foot pilot on exit. The historical pilot remains an explicit compatibility option.

The historical and uncorrected candidates were rendered in OpenGL during the initial investigation. The current pose probe uses the active vehicle access locations for its Jeep and aircraft checks.

A shorter standalone probe exercised live Jeep entry and exit and aircraft re-entry from their current authored access locations. It rendered matched Idle, Walk, Turn, Run and jump poses for both assets, and captured the Jeep's Seated pose in the engine.

The historical Blender harness expects the production mesh to match the original raw fixture exactly. That assertion passes on the baseline and fails on the intentionally edited mesh. The baseline subsequently reproduces the known left-hand neutral calibration exception. The successful candidate export and engine seating checks exercise the production render contract separately.

The candidate rig reproduces the baseline left-hand neutral calibration result with identical measured poses. This harness exception predates the candidate. Both GLBs have the same bind bounds, an identity skinned mesh transform, 19 deform joints, three packed images and 57 channels per runtime clip. The current player collision capsule and gameplay movement parameters stay independent of those GLBs.

## Ground-contact correction

The original edited Action `walk` is retained inside the canonical Blender file with Fake User enabled. Its keyframe and slot fingerprint remains `082432babb35d8ce9d9b0707ddcdea42bce55cf7b2c46d818fcd5dfe850e7c35`. Its duplicate `Run_GroundContact` replaces the Action binding on the existing Run NLA track. It retains the `OBCharacter Deform` slot, frame range 0–18, unit scale and single repeat. The exporter emits the NLA track as `Run` and retains exactly five clips.

The primary contact windows are the left boot around the cycle seam and the right boot around 0.37 seconds. The correction moves the unparented Hips bone along Blender world Z during these windows. In local bone space this affects only the Y and Z curves of `pose.bones["Hips"].location`. The original X curve, all rotations and every other channel remain identical. The keyframe offsets below are world Z displacements in millimetres.

| Blender frame | 0 | 1 | 2 | 3 | 4 | 5 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Offset | −1.398 | 15.9 | 8.7 | 1 | 0 | 0 | 0 | 1 | 13 | 34 | 20.8 | 3 | 0 | 0 | 1 | 16.3 | −1.398 |

Each of the two curves now has smooth Bézier handles across the localized correction. The correction joins at the loop boundary with equal offset and matching correction tangent. The source stays at 30 fps, and the standard exporter samples the 0.6-second loop at its existing cadence. At 960 Hz, the full runtime mesh moved vertically as a unit to within 0.64 μm, and horizontal differences stayed below 0.30 μm.

| Runtime sample | Recovered Run | Corrected Run |
| --- | ---: | ---: |
| Initial datum | +1.397665 mm | effectively 0 mm |
| Lowest left boot | −13.669 mm | −1.013 mm |
| Lowest right boot and cycle minimum | −31.571 mm | −1.052 mm |
| At 0.375 s | −31.317 mm | −0.617 mm |
| Maximum clearance | +197.000 mm | +197.000 mm |
| Loop duration | 0.600 s | 0.600 s |

At 120 Hz the recovered minimum was −31.317 mm. Denser sampling locates a lower point at about 0.372 seconds. The corrected cycle closes with matching first and last poses. A new full-cycle test samples the runtime clip at at least 240 Hz and allows 1.25 mm of penetration, close to the historical 1.2 mm result. It also checks that the edited run preserves meaningful airborne clearance.

The protected Blender mesh fingerprint remains `edc84c2339f746945b7fc781dab69ea182e40528cc7543e2cc491808894afcbf`. The deformation skeleton fingerprint remains `a230f395468c35dbd8830f0efbe4a9dbf37534c18dd892ab09fbc26bbd6e9138`. Blender inventories match for all meshes, armatures, materials, images, SDK text and the preserved Actions. GLB metadata, geometry, joints, weights, textures and all non-Run animation buffers are byte-identical to the recovered export. The Run GLB changes only in translation buffers. Descendant local translations differ by less than one micrometre after world-to-local export conversion.

OpenGL captures compare the historical Run, recovered Run and corrected Run at frame zero, left contact near 0.05 s, airborne phases near 0.167 s and 0.467 s, right contact at 0.375 s and loop closure. Two independent graphical clients used the corrected GLB for local and remote Run. The probe also exercised Idle, Walk, Turn and jump and verified a client rejoining while the other stayed connected. Standalone checks exercised Jeep seating, entry and exit and aircraft re-entry. Captures and reproduction logs are in the consolidation recovery directory under `verification-corrected`.

The original frame-zero regression and the added full-cycle test both passed in the 569-test release suite. Runtime crossfades from and to Idle, Walk and Turn produced the same pose on either side of the zero-time transition.

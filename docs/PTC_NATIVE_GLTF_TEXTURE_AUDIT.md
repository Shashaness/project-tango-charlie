# Native glTF texture support architectural audit

## Current implementation

The generic GLB 2.0 loader accepts one embedded buffer, validates geometry and hierarchy, and retains indexed positions, optional normals, and one UV set. It rejects skins, cameras, extension declarations and nested extensions, sparse accessors, morph data, non-triangle primitives, and unsupported vertex semantics. Materials currently support opaque factors. Rigid-node animation is independent of material loading. The pilot has a separate CPU skinning adapter with its own rig and animation validation.

The environment path transforms authored geometry into world-space position and RGB triangles. This loses primitive indices, UVs, normals, and material relationships at the rendering boundary. The basic mesh and shader accept position and color. The temporary environment compatibility policy validates embedded image, sampler and texture metadata and ignores texture bindings. It uses the material base color factor or glTF's white default and does no image decoding or texture upload. The environment path continues to reject unrelated unsupported features.

The pilot and tagged SDK vehicle paths already decode embedded PNG/JPEG base color using Pillow and upload it to OpenGL. They pass UVs through the RGB vertex attribute and use a separate base-color shader. That shader applies an RGB factor and forces opaque output. The upload uses RGBA8, fixed linear/trilinear filtering and mipmaps. The vehicle model resource cache shares images by identity within its own instance. The pilot has a separate upload path. Normal and metallic-roughness bindings handled by these adapters are validated and discarded. Neither adapter implements general glTF materials.

Source areas include `engine/gltf_loader.py`, `engine/model.py`, `engine/mesh.py`, `engine/renderer.py`, `engine/pilot_asset.py`, `engine/vehicle_asset.py`, `game/world_loader.py`, `game/world_environment.py`, and the shaders in `assets/shaders`.

## Hangar export examined

The working Hangar export is a 29,933,640-byte Blender GLB with 12 meshes, 22 nodes, and 28 primitives. Five primitives use float `TEXCOORD_0` and an opaque, double-sided material. It references three embedded 4096 × 4096 RGB PNG images for base color, metallic-roughness, and normals. The sampler uses linear magnification, trilinear minification, and default repeat wrapping. The export supplies no tangents, extensions, secondary UVs, skin, animation, or transparency.

Compared with the committed asset at the time of the audit, the visual bounds grew from approximately 90 × 24 × 110 m to 115 × 63 × 111 m. The extracted collision boxes and ground surfaces and the authored anchor records matched. The current Arrival runtime also passed its projection compatibility check with the temporary material fallback. The geometry changes still matter for any visual bounds and culling review. Arrival has seven placements of the Hangar asset.

## Proposed architecture

- Keep images, samplers, and material texture bindings distinct in the CPU model. Validate index references, MIME declarations, embedded ranges, supported sampler enums, material parameters, and the required UV attributes for each primitive. Support embedded PNG and JPEG, `TEXCOORD_0`, and `TEXCOORD_1` where appropriate. Keep texture decoding separate from geometry and marker extraction.
- Preserve indexed primitives, hierarchy and placement transforms through the authored environment path. Add a dedicated glTF vertex layout and material pass. Keep the legacy position-and-color layout for procedural terrain, HUD, markings, and debug rendering. Use model visual bounds for object culling. Keep terrain quadtree LOD and its mesh caching independent.
- Use an sRGB texture format for base-color and emissive RGB, with linear alpha. Use linear textures for normal and packed data. Apply the factors in linear space, use green for roughness, blue for metallic, and red for occlusion. Honor normal scale and occlusion strength. Generate MikkTSpace tangents from the normal map's UV set when the asset lacks authored tangents. Verify mirrored UVs and transforms and double-sided shading. Apply the output transfer function exactly once and preserve existing legacy shader output during migration.
- Handle opaque and masked materials in the depth-writing pass. Use the material cutoff for `MASK` and a sorted pass with depth testing and depth writes disabled for `BLEND`. Restore GL draw state between passes and document ordering limits for intersecting transparent surfaces.
- Maintain a renderer-context texture cache keyed by image content and storage interpretation, with OpenGL sampler objects cached separately. Reuse one upload across placements and sampler variants. Generate mipmaps as required by sampling. Track residency in bytes and make release, failed upload rollback, eviction, and context teardown explicit. Reuse material resources for rigid-animation and SDK vehicle paths and preserve pilot CPU skinning when migrating the character renderer. [Khronos glTF 2.0 specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)

Three 4096 × 4096 RGBA8 images require 192 MiB at level zero and approximately 256 MiB with complete mip chains, before driver overhead. This allocation should serve all seven Hangar placements. Measure upload latency, cold-start time, CPU peak, GPU residency, draw count, and frame time. Release staging copies after upload and bound concurrent decode work. Reuse Pillow from the graphics dependencies. Set limits on the file and JSON size, resource counts, compressed and decoded bytes, pixel count, dimensions, and GPU residency. Check device size limits before upload and fail clearly on malformed images or exhausted budgets. Restrict decode to declared supported formats, check signature and decoded format, and treat decoder bomb warnings as failures. Keep URI loading and unsupported extensions outside the first implementation.

Rendering must remain separate from authoritative simulation. Collision and ground surfaces use authored markers, and anchors use transforms. Materials, alpha, image contents, and tangents must not change gameplay geometry or wire and persistence contracts. Preserve the coordinator's checked-in projection compatibility, station eligibility, AAA, and grounded-pilot recovery.

## Four implementation milestones

| Milestone | Regression and acceptance evidence |
| --- | --- |
| 1. Bounded embedded images and CPU descriptors | PNG and JPEG fixtures, shared references, UV accessors and missing UVs, invalid indices or samplers, corrupt or mislabeled data, size and aggregate limits, and geometry-only loads with zero decode or GL allocation. |
| 2. Native base color and static scene integration | Indexed hierarchy fixtures, image orientation, sampler behavior, reference colors, shared cache allocation, and cleanup after failed uploads and context teardown. Compare legacy and procedural geometry against existing output. |
| 3. Complete Hangar material | Verify packed metallic and roughness channels, generated and authored tangents, mirrored UVs, and double-sided lighting. Inspect the unchanged GLB in standalone Arrival and a network client. Verify performance, memory, collision, anchors, projection compatibility, and grounded recovery. |
| 4. Remaining core materials and consumer migration | Verify emissive and occlusion, secondary UVs, alpha cutoff and transparent ordering, and GL state restoration. Verify rigid animation, SDK vehicle articulation, pilot skinning, and seated rendering against existing fixtures. Re-run asset, gameplay, security, and persistence regressions. |

The four milestones remain deferred pending engineering approval.

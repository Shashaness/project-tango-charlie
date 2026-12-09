# BSDK0 — Building authoring architecture

Build on the existing Blender sidebar, semantic tags, staged GLB export and headless projection tools. Author a reusable building definition with visual scopes, collision proxies, anchors and logical portals. Place its instances through the world manifest. The coordinator retains responsibility for collision, authorization and physical transitions.

## Read-only audit of the bakery

The audit ran in the primary workspace on branch `local-work/building-arch-original` at `db2685a5d6f3779b4ce92c74ce8f0006d4767a56`. Blender 5.0.1 opened the source in background mode with automatic scripts disabled. The GLB JSON chunk was inspected independently.

| File | SHA-256 |
| --- | --- |
| `assets/blender/buildings/bakers_shop_hirez.blend` | `56a0b4e0a02fff5dde09cefbf503ec1c1869ab423d5240bceb0f679ef6c75e22` |
| `assets/models/buildings/bakers_shop.glb` | `927c669d60201edd1f4cbcecbf4a014acfa1e603765c48d80d7e05095c8b7586` |

The Blender scene is `Scene`, metric at scale 1.0. Its root holds `floor` and `walls` and collections `inside` and **`Doors`**, with an uppercase D in the inspected file. The five workstation empties parent the corresponding meshes. The door meshes have no object parent. The scene, collections, objects and object data had no custom properties.

| Object or parent → child | Collection | Blender world translations in meters, XYZ |
| --- | --- | --- |
| `floor`, `walls` | Scene root | (−0.206297, 2.384848, −0.085381), (−0.237430, 2.384848, 2.257455) |
| `ingredients` → `ingredients_shelf` | inside | (−2.356950, 0, 0), (−3.276160, 0, 0.955668) |
| `water` → `water_reclimation_unit` | inside | (−1.980400, 1.927605, 0), (−3.030617, 1.848072, 0.957699) |
| `oven` → `bobs_oven` | inside | (−1.441025, 4.007061, 0), (−2.301699, 4.983582, 0.922762) |
| `counter` → `bakers_counter` | inside | (−0.965469, 3.083463, 0), (0, 3.533500, 0.729925) |
| `table` → `bakers_table` | inside | (−0.028775, 0.670732, 0), (−0.904338, 0.266396, 0.563860) |
| `door.outside`, `door.inside` | Doors | (3.379724, 0.294448, 1.388308), (3.379724, 0.294448, 0.207904) |

The doors have identical local and world matrices, identity rotation and Blender X/Y scales of 0.175400 and 0.768348. Their Z scales are 1.409902 and 0.248509, producing heights of about 2.820 m outside and 0.497 m inside. The low interior trim cannot determine interaction height or capsule clearance. The GLB exports both as root meshes. Their Y-up translations are (3.379724, 1.388308, −0.294448) and (3.379724, 0.207904, −0.294448).

The Khronos Blender I/O 5.0.21 GLB contains one scene, 14 nodes, nine meshes, six materials, 18 textures backed by embedded PNGs, and one sampler. It contains no skins, animations, or scene or node extras. The workstation links survive export. The collections are absent from the export hierarchy. Exact transform matrices and the full GLB JSON are in the local inspection records `/tmp/ptc-bsdk0/blend.json` and `/tmp/ptc-bsdk0/glb.json`.

The authoritative loader rejected the export because the approved room projection pins SHA-256 `4d9d06fa30a910a6f2c967ef06a832ebb2df009585dc7d3d88d5cb0fb51dd2e5`. Standalone loading parsed the GLB, then failed because the definition requires a node named `door`. Both visual sides, the spawn calculation and the interior exporter still reference that earlier door. The split door needs a compatibility transition covering visibility, interaction anchors and collision. A digest refresh alone would not address those requirements. [Room loader](../game/building_mode.py#L97) · [Building definition](../game/building_definitions.py) · [Interior exporter](../tools/export_interior_projection.py)

## Existing components to reuse

| Component | Existing precedent and proposed reuse |
| --- | --- |
| Vehicle SDK | View3D Vehicle tab, root ownership, `ptc_role` and `ptc_id`, legacy name hints, explicit anchors, preview and staged export. Reuse derived-source guards, selection restoration and post-export metadata checks. [Vehicle SDK](../tools/ptc_vehicle_sdk.py#L27) · [Staged GLB export](../tools/ptc_vehicle_sdk.py#L960) |
| Character SDK 1.2.0 | Character tab, separate preparation and validation, object-specific reports and post-export validation before install. Reuse the workflow while keeping skeletal validation in the character SDK. [Character export](../tools/ptc_character_sdk.py#L654) · [Character panel](../tools/ptc_character_sdk.py#L947) |
| TC167 authoring | Aircraft tab, authored anchors, neutral-scene export and reversible preview. Reuse preview and state restoration conventions without inheriting aircraft actions or controls. [TC167 validators](../tools/tc167_authoring_controls.py#L1340) · [Neutral export](../tools/tc167_authoring_controls.py#L1481) |
| Distribution and validation | Extend the canonical embedded SDK catalog when Building ships. Reuse explicit activation, version/fingerprint validation and background Blender fixtures. [SDK embedding](../tools/ptc_embed_sdk.py) · [Embedded SDK tests](../tools/test_embedded_sdk_blender.py) · [Asset reference validator](../tools/validate_asset_references.py) |
| Runtime ingestion | Keep exact asset paths, manifest IDs and world placement in the manifest layer. The existing GLB loader already exposes node extras for typed semantic parsing. [Manifest parser](../game/world_manifest.py#L173) · [GLB extras](../engine/gltf_loader.py#L582) |
| Collision and frames | Reuse Arrival's resolved placement, height field, swept proxy projection and catalog fingerprint. Reuse the approved room projection and SPA1 frame contract as the starting interior profile. [Arrival exporter](../tools/export_network_catalog.py) · [Network catalog](../distributed/catalog.py#L242) · [SPA1 frames](SPA1_SPATIAL_REFERENCE_FRAMES_AND_POSE.md) |

SPA2.1 contributes an explicit unrestricted or geometry-aware camera policy. Author the desired policy with the render scope, independent of physical collision. SPA2.1A conversation input restoration, holds and generation fencing remain shared gameplay behavior. No separately identified SPA2.1B implementation was found in the active worktree. The authored split doors are present, while the current loader and projection still use the single-door contract. Recheck SPA2.1B before implementation and retire legacy adapters only where replacement behavior is verified. [SPA2.1 camera parity](SPA2_1_CAMERA_AND_ANIMATION_PARITY.md) · [SPA2.1A restoration](SPA2_1A_CONVERSATION_CONTROL_RESTORATION.md)

## Building sidebar

Use the existing View3D sidebar conventions. Show the active building root, stable ID, current selection's roles, and validation status. Assignment operators are explicit and undoable. Validation reports identify a rule, severity and offending object, with an option to select it. Exterior and interior preview show visibility, portal direction, approach clearance and collision proxies. Preview restores viewport state on close or error. Preparation, preview, validation and export are separate actions.

| Section | Proposed controls |
| --- | --- |
| Building | Select or create building root, set stable definition ID and label, choose supported collision profile. |
| Geometry | Assign exterior, interior, shared or authoring-only visibility; classify collision proxies and walkable support. |
| Portals | Associate outside and inside door visuals with a logical portal. Assign approach and arrival anchors for each side. |
| Anchors | Assign workstation, NPC spawn, object placement and navigation marker roles, with room ownership and optional facing. |
| Policy | Select camera and movement profile. Refuse settings unsupported by the selected collision profile. |
| Review and export | Validate, select affected objects, preview both render scopes and stage a PTC package. |

## Semantic contract

Blender object custom properties are the authored source. Export approved tags as glTF node extras and compile the validated fields into a deterministic, typed building descriptor. Collection names may guide selection or preview; they carry no runtime authority. Names such as `door.inside`, `door.outside`, `floor` and `floor.*` seed proposals for manual review. Explicit tags take precedence. No implicit assignment authorizes movement.

| Field | Proposed v1 meaning |
| --- | --- |
| `ptc_schema`, `ptc_building_id`, `ptc_id` | Root declares `ptc.building@1`; stable definition and local semantic IDs are independent of labels and Blender names. Instances namespace the definition's IDs in the world. |
| `ptc_role`, `ptc_roles` | Preserve the SDK's singular convention for one role. For multiple roles use a JSON-list string in the Blender property and compile to a unique typed list. If both fields exist, the singular role must be listed. Permit meaningful combinations such as visual/support or anchor/workstation. |
| `ptc_visibility`, `ptc_space_id` | Exterior, interior, shared or none, plus owning space. Visibility is independent of collision membership. |
| `ptc_proxy_kind`, `ptc_collision_mask` | Supported simplified shape and query classes for support, barrier, furnishing, pedestrian, vehicle, interaction or camera. |
| `ptc_portal_id`, `ptc_side`, `ptc_anchor_role` | Logical portal association and endpoint identity. Anchor roles include approach, arrival, workstation, spawn, placement and navigation. |
| Compiled descriptor | Version, resolved frame transforms, zones, portal endpoints, policy IDs, dependency paths and digests. This is derived from tags, with no second editable semantic source. |

BSDK1 must demonstrate typed mesh and empty property round trips with Blender's extras export enabled and the PTC loader. Define type, size and cardinality limits. Reject unsupported authority-bearing metadata, references and role combinations. Optional non-authoritative extensions require a separately versioned namespace. The active GLB has no tags to round-trip today.

## Portals and collision

A logical portal connects two endpoints in named frames and zones. Each endpoint identifies an outward-oriented approach anchor, an arrival pose with validated foot support and an optional door visual and blocking proxy. An exterior door can be tall while the inside representation is low trim. Open cutaways can use different visuals without moving the interaction target. A moving or locking door requires a separately authoritative obstruction state. The coordinator checks both endpoint scopes, proximity, side, clear sweep, support and exclusive control before committing the transition and rotating its epoch. Keep authored entries explicit when a door model or floor changes. [Current portal authority](../distributed/world.py#L436) · [SPA1 transition contract](SPA1_SPATIAL_REFERENCE_FRAMES_AND_POSE.md)

Author simplified proxies independently from visual meshes. Use walls, supports, furnishings, ceilings and portal clearances as distinct roles. The flat profile can use an approved level floor, inset perimeter and bounded obstacle footprints, with full door approach and destination checks. Do not silently project stairs, ramps, overhangs or holes into a misleading single floor. For exterior collision, feed authored hull and vehicle-clearance proxies through the existing Arrival exporter, preserving terrain and existing contact validation. The present projection gets its solids from terrain and interactive scene objects. Adding a building portal to the catalog does not generate a building hull. Camera obstruction uses its own query policy. [Exterior proxy generation](../distributed/arrival_view.py#L134) · [Coordinator sweeps](../distributed/collision.py#L212) · [Interior navigation](../distributed/interior.py#L73)

Buildings can contain connected rooms, stairs, ramps, basements, mezzanines, elevators and stacked supports. Use SPA1 frame bindings and the shared SPA2 pedestrian kernel. Several levels can share one frame while geometry is continuously walkable. Build a navigation graph with explicit links and membership; use physical geometry and authored transforms for elevation. The primary `floor` and additional `floor.*` names do not assign logical level numbers. A moving elevator requires platform authority and a future moving-frame adapter. Require vertical capsule, ceiling and support parity before accepting these layouts for runtime movement. [SPA2 movement](SPA2_UNIFIED_PEDESTRIAN_MOVEMENT.md) · [Multi-level plan](SPA2_1_CAMERA_AND_ANIMATION_PARITY.md)

## Export, validation and compatibility

```mermaid
flowchart LR
    B[Derived Blender source and object tags] --> V[Author validation and preview]
    V --> G[Staged GLB and verified node extras]
    V --> P[Staged headless collision projections]
    G --> D[Versioned building descriptor and digests]
    P --> D
    D --> W[World manifest instance and network compatibility]
```

Prefer a visual GLB with semantic visibility scopes for the first profile. This avoids duplicating geometry and can later support separate exterior and interior visual files for streaming. Export authoritative collision/navigation separately as bounded headless data. Clients and coordinator use the same approved collision source; the server need not load visual assets or Blender. Stage immutable artifact names and switch the descriptor or world manifest reference only after the whole package validates. Restore selection, visibility and preview state on completion or error. Do not save the authoring source implicitly.

| Validation class | Required gate |
| --- | --- |
| Missing or contradictory semantics | Every participating node has a supported role. Authoring-only, visual and collision membership are explicit. Reject unsupported role, proxy, movement profile or authority metadata. |
| Collision and support | Require approved exterior collision and valid interior support. Reject degenerate shapes, disconnected unsupported regions and proxies outside profile bounds. Validate vehicle swept clearance where allowed. |
| Identities and transforms | Reject duplicate IDs, dangling scope references, nonfinite transforms, unsupported shear/reflection and mixed coordinate conventions. Compare resolved authored and GLB anchor poses within an explicit tolerance. Apply Blender Z-up to glTF Y-up once. |
| Portal binding | Validate endpoint uniqueness, matching roles and frames, compatible door visual associations and explicit support-backed anchors. Check pedestrian capsule reach and swept entry/exit both ways. Account for supported door states. |
| Workstations and placement | Verify required workstation/spawn/placement anchors are clear and reachable from intended entries via the approved navigation profile. |
| Package validity | Require paths and digests to resolve, texture dependencies to satisfy the runtime loader, and exported semantic data to match the descriptor. Reject stale projections and incomplete packages. |

Reuse the existing M26 descriptor gate and collision fingerprints. Include normalized physical schema, frame and portal topology, proxy/anchor transforms and projection digests in compatibility. Keep presentation-only camera settings separate from the physical compatibility fingerprint. Preserve explicit visual digest verification and versioned checkpoint compatibility. Keep the legacy building adapter until parity is demonstrated on disposable fixtures, with no migration of the owner's active saves. Unknown or mismatched packages fail closed.

## Implementation roadmap

| Stage | Scope |
| --- | --- |
| BSDK1 | Read-only inspector, contract validator and Building sidebar. Verify typed tag round trip on disposable Blender and GLB fixtures. |
| BSDK2 | Undoable scope, proxy and anchor authoring. Reversible exterior and interior previews. |
| BSDK3 | Staged package builder for the approved flat room and exterior projection profiles, with deterministic fingerprints and negative fixtures. |
| BSDK4 | Manifest-driven building loading and logical portal adapter. Migrate Bob's Oven only after authored placement, collision, transitions and rendering parity are verified. |
| BSDK5 | Connected-room and multi-level authoring metadata and offline validation. Runtime acceptance depends on the SPA vertical collision/support work. |
| BSDK6 | Harden larger-scene workflows, package rollback, diagnostics and compatibility migration. Moving-frame attachments depend on the relevant SPA milestone. |

### BSDK1 acceptance

- Install through the existing SDK distribution workflow. Report consistent validation from the Building sidebar and background Blender. Highlight the exact failing object or field.
- Inspect a disposable bakery copy. Report both door visuals, the actual collection spelling, existing floor and workstation empties, missing semantic tags/anchors and the stale projection. Leave classifications and source changes for explicit review.
- Round-trip mesh and empty IDs, compatible multiple roles and agreed transforms through extras into the PTC loader on a synthetic fixture. Verify rename and collection changes preserve stable IDs.
- Exercise duplicate ID, unknown metadata, missing support or exterior collision, bad transform, and invalid portal association fixtures. Report actionable failures without emitting an approved package. Keep all production artifacts byte-identical.

BSDK1 implements the Building sidebar, read-only inspection, structural schema validation and disposable metadata round-trip verification. BSDK2 extends this foundation with explicit authoring and preview. [BSDK1 implementation and verification](BSDK1_BUILDING_SDK_FOUNDATION.md)

BSDK2 implements undoable building classification, proxy and portal authoring, anchor placement and reversible previews. The disposable bakery exercise resolves 12 initial findings and reaches zero structural errors. BSDK3 remains the package and physical verification stage. [BSDK2 workflow](BSDK2_INTERACTIVE_BUILDING_AUTHORING.md)

BSDK3.1 stages a flat authored room for authenticated Arrival. The local package uses the existing frame, epoch, and collision contracts. A follow-on SDK control should support explicitly snapping portal and workstation anchors to approved support, with undo and ambiguity reporting. [BSDK3.1 package and review](BSDK3_1_AUTHORED_BUILDING_RUNTIME.md)

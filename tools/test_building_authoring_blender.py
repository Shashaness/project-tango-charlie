"""Exercise Building SDK operators on a disposable bakery review copy in Blender 5.0.1."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ptc_building_sdk as sdk  # noqa: E402
from ptc_embed_sdk import embed, inventory  # noqa: E402

FURNISHINGS = {
    "ingredients": "ingredients_shelf",
    "water": "water_reclimation_unit",
    "oven": "bobs_oven",
    "counter": "bakers_counter",
    "table": "bakers_table",
}
ENDPOINTS = (
    ("outside", "approach", 4.60, math.pi),
    ("outside", "arrival", 4.15, 0),
    ("inside", "approach", 2.20, 0),
    ("inside", "arrival", 2.65, math.pi),
)


def select(*objects):
    view = bpy.context.view_layer
    for obj in view.objects:
        obj.select_set(False)
    for obj in objects:
        obj.hide_set(False)
        obj.select_set(True)
    view.objects.active = objects[0]


def author(action, **values):
    assert bpy.ops.ptc_building.author(action=action, **values) == {"FINISHED"}, action
    bpy.context.view_layer.update()
    return bpy.context.active_object


def rejected(action, **values):
    try:
        result = bpy.ops.ptc_building.author(action=action, **values)
    except RuntimeError as exc:
        return str(exc)
    assert result == {"CANCELLED"}, (action, values)
    return ""


def snapshot():
    return {
        obj.name: (obj.hide_get(), obj.select_get()) for obj in bpy.context.view_layer.objects
    }, bpy.context.active_object.name


def resolutions(scene, root, initial, resolved):
    remaining = {(item.rule, item.object) for item in sdk.validate(scene, root)}
    for issue in initial:
        assert (issue.rule, issue.object) in resolved
        assert (issue.rule, issue.object) not in remaining
    return [
        {
            "rule": item.rule,
            "object": item.object,
            "resolved_with": resolved[item.rule, item.object],
        }
        for item in initial
    ]


def main(source, scratch):
    scratch.mkdir(exist_ok=True)
    saved = scratch / "bob-oven-authored-review.blend"
    if saved.exists():
        raise ValueError("Use a fresh scratch directory.")
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(source), use_scripts=False)
    sdk.register()
    assert bpy.app.version[:3] == (5, 0, 1)
    assert "UNDO" in sdk.PTCBUILDING_OT_author.bl_options
    scene = bpy.context.scene
    originals = {obj.name: obj for obj in scene.objects}
    transforms = {obj.name: obj.matrix_world.copy() for obj in originals.values()}
    initial = sdk.validate(scene)
    assert len(initial) == 12
    for finding in initial:
        print(f"INITIAL {finding.rule} {finding.object or '(building)'}")
    original_parents = {name: obj.parent for name, obj in originals.items() if obj.parent}
    root = author("ROOT", identity="bobs-oven.review")
    baker_roots = [obj for obj in originals.values() if not obj.parent]
    select(root, *baker_roots)
    author("ADOPT")
    author("SPACE", identity="bakery")
    resolution = {
        ("root_missing", ""): "Create Building Root",
        ("schema_missing", ""): "Create Building Root",
        ("portal_missing", ""): "Assign Portal Door and Create or Assign Portal Endpoint",
    }
    for name, scope in (("floor", "shared"), ("walls", "exterior")):
        select(originals[name])
        author("IDENTITY", identity=name)
        author("VISUAL", visibility=scope)
        resolution["classification_missing", name] = f"Assign {scope.title()}"
    select(originals["floor"])
    author("SUPPORT", space="bakery")
    assert sdk.declared_roles(originals["floor"]) == {"support", "visual"}
    assert "conflicts" in rejected("VISUAL", visibility="exterior")
    assert originals["floor"]["ptc_visibility"] == "shared"

    for name, mesh in FURNISHINGS.items():
        originals[name]["owner_note"] = "preserve unrelated properties"
        select(originals[name])
        author("ANCHOR", create_new=False, anchor="workstation", identity=name, space="bakery")
        assert originals[name]["owner_note"] == "preserve unrelated properties"
        resolution["classification_missing", name] = (
            "Create or Assign Anchor (existing workstation)"
        )
        select(originals[mesh])
        author("VISUAL", identity=f"{name}.mesh", visibility="interior", space="bakery")
    assert "already used" in rejected("IDENTITY", identity="walls", replace=True)

    for side, space in (("inside", "bakery"), ("outside", "exterior")):
        door = f"door.{side}"
        select(originals[door])
        author("DOOR", identity=door, side=side, space=space, portal="entry")
        resolution["classification_missing", door] = "Assign Portal Door"
    assert "require an interior space" in rejected(
        "DOOR", side="inside", space="exterior", portal="other", replace=True
    )
    for side, purpose, x, angle in ENDPOINTS:
        select(root)
        scene.cursor.location = (x, 0.294, 0.0)
        anchor = author(
            "ENDPOINT",
            identity=f"entry.{side}.{purpose}",
            create_new=True,
            space="bakery" if side == "inside" else "exterior",
            portal="entry",
            side=side,
            endpoint=purpose,
            heading=angle,
        )
        assert (anchor.matrix_world.translation - Vector((x, 0.294, 0))).length < 1e-6
        assert abs(math.cos(anchor.matrix_world.to_euler().z - angle) - 1) < 1e-5
    assert "already has" in rejected(
        "ENDPOINT",
        identity="entry.duplicate",
        create_new=True,
        space="bakery",
        portal="entry",
        side="inside",
        endpoint="approach",
    )

    # Draw a small independent blockout volume beside the entrance, clear of the
    # provisional path. This placement has not been physically qualified.
    bpy.ops.mesh.primitive_cube_add(size=1, location=(3.45, -1.60, 1.1))
    blockout = bpy.context.active_object
    blockout.name = "Facade collision blockout"
    blockout.scale = (0.25, 1.0, 2.2)
    select(root, blockout)
    author("ADOPT")
    select(blockout)
    author("AUTHORING", identity="facade.blockout")
    proxy = author("BOX", identity="facade.proxy", space="exterior", mask={"pedestrian", "vehicle"})
    assert len(proxy.data.polygons) == 6 and len(proxy.data.vertices) == 8
    # Reassign the generated geometry through the same existing-proxy UI.
    author("PROXY", space="exterior", mask={"pedestrian", "vehicle"})

    for name, matrix in transforms.items():
        assert all(
            abs(value - originals[name].matrix_world[row][col]) < 2e-6
            for row in range(4)
            for col, value in enumerate(matrix[row])
        ), name
    assert all(originals[name].parent == parent for name, parent in original_parents.items())
    unresolved = sdk.validate(scene, root)
    assert not unresolved, unresolved

    bpy.ops.mesh.primitive_cube_add(size=1, location=(100, 100, 100))
    unrelated = bpy.context.active_object
    assert "Adopt it first" in rejected("VISUAL", visibility="exterior", identity="unrelated")
    assert not sdk.properties(unrelated)
    select(root, originals["floor"], unrelated)
    originals["door.inside"].hide_set(True)
    before = snapshot()
    view_expectations = {
        "EXTERIOR": (
            {originals["door.outside"], originals["floor"]},
            {originals["door.inside"], proxy, originals["bobs_oven"]},
        ),
        "INTERIOR": (
            {originals["door.inside"], originals["floor"], originals["bobs_oven"]},
            {originals["door.outside"], proxy},
        ),
        "COLLISION": ({proxy}, {originals["floor"], originals["door.outside"]}),
        "ANCHORS": ({originals["ingredients"], originals["door.outside"]}, {proxy}),
    }
    for mode, (show, hide) in view_expectations.items():
        assert bpy.ops.ptc_building.preview(mode=mode) == {"FINISHED"}
        assert all(not obj.hide_get() for obj in (*show, unrelated)), mode
        assert all(obj.hide_get() for obj in hide), mode
        assert bpy.ops.ptc_building.preview(mode="END") == {"FINISHED"}
        assert snapshot() == before, mode
    bpy.data.objects.remove(unrelated, do_unlink=True)

    assert embed(["ptc.building"])
    assert any(item["version"] == "1.2.0" and item["status"] == "current" for item in inventory())
    assert bpy.ops.wm.save_as_mainfile(filepath=str(saved), compress=True) == {"FINISHED"}
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_digest
    # The small synthetic fixture covers real GLB round trip separately. Store a
    # complete read-only review report for the bakery alongside the derived file.
    report = sdk.run_report(scene, root, "VALIDATE")
    report["initial_finding_resolutions"] = resolutions(scene, root, initial, resolution)
    (scratch / "authored-report.json").write_text(json.dumps(report, indent=2))
    print("BAKERY 12 initial structural findings resolved, 0 remaining", flush=True)


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[sys.argv.index("--") + 1 :]))

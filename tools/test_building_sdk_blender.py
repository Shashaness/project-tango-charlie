"""Background Blender tests for Building SDK v1, with disposable output only."""

import hashlib
import json
import struct
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ptc_building_sdk as sdk  # noqa: E402
from ptc_embed_sdk import embed, inventory, save_asset  # noqa: E402


def object_at(name, parent=None, *, mesh=False, **props):
    data = None
    if mesh:
        data = bpy.data.meshes.new(name)
        data.from_pydata(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)],
            [],
            [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
        )
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.parent = parent
    for key, value in props.items():
        obj[f"ptc_{key}"] = value
    return obj


def fixture():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = object_at(
        "Workshop",
        schema=sdk.SCHEMA,
        building_id="demo.workshop",
        movement_profile="walk_only",
        collision_profile="flat_v1",
    )
    root.location = (1, 2, 3)
    root.rotation_euler.z = 0.3
    space = object_at("Main", root, id="main", role="space")
    space.location = (0.3, -0.4, 0.2)
    exterior = object_at(
        "Facade", root, mesh=True, id="facade", role="visual", visibility="exterior"
    )
    interior = object_at(
        "Interior",
        space,
        mesh=True,
        id="interior",
        role="visual",
        visibility="interior",
        space_id="main",
    )
    object_at("Shared trim", root, mesh=True, id="trim", role="visual", visibility="shared")
    floor = object_at(
        "Floor",
        space,
        mesh=True,
        id="floor",
        role="visual",
        roles='["support","visual"]',
        visibility="interior",
        space_id="main",
    )
    proxy = object_at(
        "Exterior proxy",
        root,
        mesh=True,
        id="proxy",
        role="collision",
        proxy_kind="box",
        collision_mask='["pedestrian", "vehicle"]',
        space_id="exterior",
        visibility="none",
    )
    for side, parent, scope, space_id in (
        ("outside", root, "exterior", "exterior"),
        ("inside", space, "interior", "main"),
    ):
        visual = object_at(
            f"Door {side}",
            parent,
            mesh=True,
            id=f"door.{side}",
            role="door",
            roles='["door","visual"]',
            visibility=scope,
            portal_id="entry",
            side=side,
            space_id=space_id,
        )
        visual.location = (1, -0.6, 0.7)
        for i, kind in enumerate(("approach", "arrival")):
            anchor = object_at(
                f"{side} {kind}",
                parent,
                id=f"{side}.{kind}",
                role="anchor",
                anchor_role=kind,
                portal_id="entry",
                side=side,
                space_id=space_id,
            )
            anchor.location = (1, 0.4 * (i * 2 - 1), 0)
    workstation = object_at(
        "Table anchor",
        space,
        id="prep",
        roles='["anchor","workstation"]',
        anchor_role="workstation",
        space_id="main",
    )
    workstation.location = (1, 2, 0.5)
    bpy.context.view_layer.update()
    return root, exterior, interior, floor, proxy, workstation


def negative(scene, root, obj, key, value, rule):
    old = obj.get(key)
    obj[key] = value
    try:
        assert rule in {i.rule for i in sdk.validate(scene, root)}, (key, rule)
    finally:
        if old is None:
            del obj[key]
        else:
            obj[key] = old


def validation_tests(scene, root, mesh, interior, floor, proxy, workstation):
    assert not sdk.validate(scene, root)
    for obj, key, value, rule in (
        (root, "ptc_schema", "ptc.building@2", "enum"),
        (root, "ptc_building_id", 3, "identifier"),
        (root, "ptc_movement_profile", "flight", "enum"),
        (root, "ptc_collision_profile", "dungeon", "enum"),
        (mesh, "ptc_server_authority", "owner", "unknown_metadata"),
        (mesh, "ptc_visibility", True, "enum"),
        (mesh, "ptc_id", interior["ptc_id"], "duplicate_id"),
        (mesh, "ptc_roles", '["support"]', "contradictory_roles"),
        (mesh, "ptc_roles", '["visual","visual"]', "list"),
        (mesh, "ptc_roles", '["visual",{}]', "list"),
        (mesh, "ptc_role", [], "enum"),
        (floor, "ptc_roles", '["visual"]', "support_missing"),
        (proxy, "ptc_space_id", "main", "exterior_collision_missing"),
        (workstation, "ptc_space_id", "missing", "space_reference"),
        (workstation, "ptc_role", "visual", "contradictory_roles"),
        (workstation, "ptc_roles", '["visual"]', "role_type"),
        (scene.objects["inside arrival"], "ptc_portal_id", "stray", "endpoint_missing"),
        (scene.objects["inside arrival"], "ptc_space_id", "exterior", "portal_space"),
        (scene.objects["Door inside"], "ptc_side", "outside", "portal_visibility"),
    ):
        negative(scene, root, obj, key, value, rule)
    old = root["ptc_building_id"]
    del root["ptc_building_id"]
    assert any(i.field == "ptc_building_id" for i in sdk.validate(scene, root))
    root["ptc_building_id"] = old
    mesh.scale.x = -1
    bpy.context.view_layer.update()
    assert any(i.rule == "transform" and i.object == mesh.name for i in sdk.validate(scene, root))
    mesh.scale.x = 1
    bpy.context.view_layer.update()
    assert not sdk.transform_valid(
        Matrix(((1, 0.3, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
    )
    assert not sdk.transform_valid(Matrix.Diagonal((1, float("nan"), 1, 1)))
    before = {obj["ptc_id"] for obj in (mesh, workstation)}
    mesh.name = "Renamed mesh"
    workstation.name = "Renamed empty"
    collection = bpy.data.collections.new("Renamed scope organizer")
    scene.collection.children.link(collection)
    for obj in (mesh, workstation):
        for previous in list(obj.users_collection):
            previous.objects.unlink(obj)
        collection.objects.link(obj)
    bpy.context.view_layer.update()
    assert {obj["ptc_id"] for obj in (mesh, workstation)} == before
    assert not sdk.validate(scene, root)
    duplicate = object_at(
        "Other definition", schema=sdk.SCHEMA, building_id=root["ptc_building_id"]
    )
    assert any(i.rule == "duplicate_building_id" for i in sdk.validate(scene, root))
    bpy.data.objects.remove(duplicate, do_unlink=True)


def export_fixture(root, path):
    expected = {}
    # Blender Z-up maps to runtime (X, Z, -Y). Apply basis change once here for comparison.
    basis = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))
    objects = [root, *root.children_recursive]
    for obj in objects:
        expected[obj.name] = {
            "props": sdk.properties(obj),
            "mesh": obj.type == "MESH",
            "parent": obj.parent.name if obj.parent else None,
            "world_matrix": [list(row) for row in basis @ obj.matrix_world @ basis.inverted()],
        }
        obj.select_set(True)
    assert bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_extras=True,
        export_animations=False,
        export_cameras=False,
        export_lights=False,
    ) == {"FINISHED"}
    with path.open("rb") as stream:
        magic, version, length = struct.unpack("<4sII", stream.read(12))
        size, kind = struct.unpack("<I4s", stream.read(8))
        gltf = json.loads(stream.read(size))
    assert (magic, version, length, kind) == (b"glTF", 2, path.stat().st_size, b"JSON")
    assert len(gltf["nodes"]) == len(expected)
    parents = {child: node["name"] for node in gltf["nodes"] for child in node.get("children", [])}
    for index, node in enumerate(gltf["nodes"]):
        value = expected[node["name"]]
        assert node["extras"] == value["props"], (node, value)
        assert ("mesh" in node) == value["mesh"]
        assert parents.get(index) == value["parent"]
        if "ptc_id" in node["extras"]:
            issues = []
            compiled = sdk.component_metadata(node["extras"], lambda *args: issues.append(args))
            assert not issues and isinstance(compiled["ptc_roles"], list)
    path.with_suffix(".expected.json").write_text(json.dumps(expected, indent=2))


def main(folder, bakery):
    if any(
        (folder / name).exists() for name in ("fixture.glb", "fixture.blend", "bakery-report.json")
    ):
        raise ValueError("Use a fresh scratch directory for disposable test outputs.")
    root, mesh, interior, floor, proxy, workstation = fixture()
    scene = bpy.context.scene
    validation_tests(scene, root, mesh, interior, floor, proxy, workstation)
    bpy.context.view_layer.objects.active = root
    state = sdk.inspect(scene, root)
    sdk.register()
    sdk.register()
    assert sdk.PTCBUILDING_PT_sidebar.bl_category == "Building"
    assert bpy.ops.ptc_building.inspect(operation="SELECTION") == {"FINISHED"}
    assert bpy.ops.ptc_building.inspect(operation="BUILDING") == {"FINISHED"}
    workstation["ptc_space_id"] = "missing"
    expected = sdk.run_report(scene, root, "VALIDATE")
    assert bpy.ops.ptc_building.inspect(operation="VALIDATE") == {"FINISHED"}
    assert sdk.REPORT[1] == expected and expected["issues"]
    assert bpy.ops.ptc_building.show_report.poll()
    assert bpy.ops.ptc_building.inspect(operation="SELECTION") == {"FINISHED"}
    cached = sdk.VALIDATION_REPORTS[scene.session_uid]
    assert cached == expected
    readable = sdk.format_validation_report(cached)
    assert "Physical collision/clearance" in readable and "Suggested action:" in readable
    for issue in cached["issues"]:
        assert all(issue[field] in readable for field in ("rule", "object", "field", "explanation"))
    assert bpy.ops.ptc_building.select_issue(object_name=workstation.name) == {"FINISHED"}
    assert bpy.context.active_object == workstation
    workstation["ptc_space_id"] = "main"
    assert sdk.inspect(scene, root) == state
    sdk.unregister()
    sdk.unregister()
    assert not hasattr(bpy.types, "PTCBUILDING_PT_sidebar")
    assert not sdk.VALIDATION_REPORTS

    export_fixture(root, folder / "fixture.glb")
    path = folder / "fixture.blend"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path)) == {"FINISHED"}
    assert embed(["ptc.building"])
    assert not embed(["ptc.building"])
    text = bpy.data.texts["PTC_Building_SDK.py"]
    canonical = text.as_string()
    assert inventory()[0]["status"] == "current"
    text.write("\n# altered")
    assert inventory()[0]["status"] == "invalid fingerprint"
    text.clear()
    text.write(canonical)
    save_asset(path)
    bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False)
    assert not hasattr(bpy.types, "PTCBUILDING_PT_sidebar")
    text = bpy.data.texts["PTC_Building_SDK.py"]
    namespace = {"__name__": "__main__"}
    exec(compile(text.as_string(), text.name, "exec"), namespace)
    assert hasattr(bpy.types, "PTCBUILDING_PT_sidebar")
    assert bpy.types.PTCBUILDING_PT_sidebar.poll(bpy.context)
    assert inventory()[0]["status"] == "current"
    namespace["deactivate_embedded"]()
    assert not hasattr(bpy.types, "PTCBUILDING_PT_sidebar")

    # Cross-module load and unload uses the existing lifecycle rather than a Building-specific hook.
    assert embed(["ptc.vehicle"])
    for name in ("PTC_Building_SDK.py", "PTC_Vehicle_SDK.py"):
        exec(compile(bpy.data.texts[name].as_string(), name, "exec"), {"__name__": "__main__"})
    assert hasattr(bpy.types, "PTCBUILDING_PT_sidebar")
    assert hasattr(bpy.types, "PTCVEHICLE_PT_sidebar")

    digest = hashlib.sha256(bakery.read_bytes()).digest()
    bpy.ops.wm.open_mainfile(filepath=str(bakery), use_scripts=False)
    assert not hasattr(bpy.types, "PTCBUILDING_PT_sidebar")
    assert not hasattr(bpy.types, "PTCVEHICLE_PT_sidebar")
    scene = bpy.context.scene
    initial = sdk.inspect(scene)
    report = sdk.run_report(scene, None, "VALIDATE")
    assert report["inventory"] == initial == sdk.inspect(scene)
    assert report["checks"] == "structural only"
    nodes = {o["name"]: o for o in initial["objects"]}
    assert {
        "floor",
        "walls",
        "door.outside",
        "door.inside",
        "ingredients",
        "water",
        "oven",
        "counter",
        "table",
    } <= nodes.keys()
    assert nodes["door.inside"]["collections"] == ["Doors"]
    assert nodes["bakers_table"]["parent"] == "table"
    assert hashlib.sha256(bakery.read_bytes()).digest() == digest
    (folder / "bakery-report.json").write_text(json.dumps(report, indent=2))
    assert bpy.app.version[:3] == (5, 0, 1), bpy.app.version
    print("BSDK1 background Blender checks passed")


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[sys.argv.index("--") + 1 :]))

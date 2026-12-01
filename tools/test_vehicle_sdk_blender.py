"""Run SDK regression fixtures in Blender 5.0.1. Pass -- --ui in graphical Blender."""

import json
import math
import struct
import sys
import tempfile
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion

options = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
addon_dir = (
    bpy.utils.user_resource("SCRIPTS", path="addons")
    if "--installed" in options
    else str(Path(__file__).resolve().parent)
)
sys.path.insert(0, addon_dir)
import ptc_vehicle_sdk as sdk  # noqa: E402


def mesh(name):
    data = bpy.data.meshes.new(name)
    data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    return obj


def fixture(count):
    ctx = bpy.context
    root = sdk.assign_root(ctx, sdk.empty(ctx, f"Root {count}"), f"vehicle-{count}")
    original = sdk.replace_visual(ctx, mesh("Old body"), root, "body")
    sdk.replace_visual(ctx, mesh("Body"), root, "body")
    joint = sdk.author_anchor(ctx, root, root, "joint", "base_joint")
    elbow = sdk.author_anchor(ctx, root, joint, "joint", "nested_joint")
    anchor = sdk.author_anchor(ctx, root, elbow, "operator", "station")
    assert sdk.hierarchy_depth(anchor) == 3 and sdk.owning_root(anchor) == root
    unassigned = sdk.empty(ctx, "Unassigned")
    root.parent = unassigned
    try:
        sdk.author_anchor(ctx, root, elbow, "attachment", "bad", unassigned)
    except ValueError:
        pass
    else:
        raise AssertionError("An ancestor was accepted as a child")
    finally:
        root.parent = None
    hubs = []
    for index in range(count):
        hub = sdk.wheel_hub(ctx, root, f"wheel-{index}", (index, 0, 0))
        sdk.replace_visual(ctx, mesh("Tire"), sdk.spin_pivot(hub), "wheel_visual")
        hubs.append(hub)
    return root, original, anchor, hubs


def select(obj):
    view = bpy.context.view_layer
    for previous in bpy.context.selected_objects:
        previous.select_set(False)
    view.objects.active = obj
    if obj:
        obj.select_set(True)


def wheel_assignment_checks():
    ctx = bpy.context
    root = sdk.assign_root(ctx, sdk.empty(ctx, "Towable"), "assignment-towable")
    body = sdk.replace_visual(ctx, mesh("Registered body"), root, "body")
    hubs = [sdk.wheel_hub(ctx, root, f"test_{index}", (index + 1, 2, 3)) for index in range(4)]
    settings = ctx.scene.ptc_vehicle

    def rejects(message, candidate, hub=hubs[0], **kwargs):
        try:
            sdk.assign_wheel_mesh(ctx, root, hub, candidate, **kwargs)
        except ValueError as error:
            assert message in str(error), error
        else:
            raise AssertionError(f"Expected assignment to reject {candidate}")

    foreign = sdk.assign_root(ctx, sdk.empty(ctx, "Other vehicle"), "assignment-foreign")
    loose = mesh("Local mesh on foreign vehicle")
    loose.parent = foreign
    rejects("belongs to vehicle", loose)
    foreign_body = sdk.replace_visual(ctx, mesh("Foreign body"), foreign, "body")
    detached = foreign_body.copy()
    ctx.collection.objects.link(detached)
    detached.parent = None
    rejects("carries role", detached)
    rejects("still parented as a body visual", body)
    parent_mesh = mesh("Mesh with children")
    sdk.empty(ctx, "Child", parent_mesh)
    rejects("reparent its children", parent_mesh)
    rejects("Choose a source mesh", None)

    assigned = []
    settings.root = root
    for index, hub in enumerate(hubs):
        pivot = sdk.spin_pivot(hub)
        tire = mesh(f"Separated wheel {index}")
        if index < 2:
            sdk.tag(tire, body[sdk.ROLE], body[sdk.IDENTITY])
        tire.data.uv_layers.new(name="Wheel UV")
        tire.data.materials.append(bpy.data.materials.new(f"Rubber {index}"))
        tire.location = hub.location
        tire.rotation_euler = (0.3, 0.2, 0.1)
        tire.scale = (1.2, 0.8, 1.1)
        ctx.view_layer.update()
        world, hub_world, pivot_world = (obj.matrix_world.copy() for obj in (tire, hub, pivot))
        data, dimensions = tire.data, tire.dimensions.copy()
        if index in (1, 3):
            tire.parent = pivot
            tire.matrix_world = world
            ctx.view_layer.update()
        select(hubs[(index + 1) % len(hubs)])
        settings.wheel, settings.visual = hub, tire
        assert bpy.ops.ptc_vehicle.author(operation="ASSIGN_TIRE") == {"FINISHED"}
        assert tire.parent == pivot and tire.data == data
        assert tire[sdk.ROLE] == "wheel_visual"
        assert tire[sdk.IDENTITY] == f"{hub[sdk.IDENTITY]}.spin.wheel_visual"
        assert (tire.dimensions - dimensions).length < 1e-5
        assert len(tire.data.materials) == len(tire.data.uv_layers) == 1
        for obj, before in ((tire, world), (hub, hub_world), (pivot, pivot_world)):
            assert matrix_close(obj.matrix_world, before)
        hub["ptc_driven"] = False
        assigned.append((hub, tire, world))

    other = mesh("Replacement")
    first, original, _ = assigned[0]
    rejects("already assigned", other)
    rejects("parent is", assigned[1][1], replace=True)
    assert original[sdk.ROLE] == "wheel_visual" and other.parent is None
    sdk.assign_wheel_mesh(ctx, root, first, other, replace=True)
    assert original[sdk.ROLE] == "archived" and original.hide_get()
    sdk.assign_wheel_mesh(ctx, root, first, original, replace=True)
    assert other[sdk.ROLE] == "archived" and not original.hide_get()
    assert set(sdk.validate(root)) == {
        root,
        body,
        *hubs,
        *(sdk.spin_pivot(h) for h in hubs),
        *(tire for _, tire, _ in assigned),
    }
    settings.spin = math.pi / 3
    assert bpy.ops.ptc_vehicle.author(operation="PREVIEW") == {"FINISHED"}
    ctx.view_layer.update()
    for hub, tire, world in assigned:
        ghost = bpy.data.objects[f"Preview · {tire.name}"]
        pivot = sdk.spin_pivot(hub).matrix_world
        rotation = Quaternion((1, 0, 0), settings.spin).to_matrix().to_4x4()
        assert ghost.visible_get() and ghost.data == tire.data
        assert matrix_close(ghost.matrix_world, pivot @ rotation @ pivot.inverted() @ world)
        assert not matrix_close(ghost.matrix_world, world)
    assert bpy.ops.ptc_vehicle.author(operation="CLEAR") == {"FINISHED"}
    assert not any(sdk.PREVIEW in obj for obj in ctx.scene.objects)
    assert all(matrix_close(tire.matrix_world, world) for _, tire, world in assigned)
    print("PTC Vehicle wheel assignment regression passed", flush=True)


def matrix_close(first: Matrix, second: Matrix):
    return all(abs(first[i][j] - second[i][j]) < 1e-5 for i in range(4) for j in range(4))


def export_checks():
    ctx = bpy.context
    scene = ctx.scene
    root, archived, anchor, hubs = fixture(4)
    fixtures = [fixture(count) for count in (6, 8)]
    other = mesh("Unrelated")
    select(hubs[0])
    configured = scene.ptc_vehicle
    configured.root = fixtures[-1][0]
    assert configured.root != hubs[0]
    assert bpy.ops.ptc_vehicle.author(operation="RESOLVE") == {"FINISHED"}
    assert configured.root == root
    select(other)
    ctx.view_layer.update()
    assert sdk.owning_root(other) is None and configured.root == root
    assert not sdk.root_poll(configured, other) and not sdk.root_poll(configured, hubs[0])
    assert bpy.ops.ptc_vehicle.author(operation="LOCATE", component_name=anchor.name) == {
        "FINISHED"
    }
    assert ctx.view_layer.objects.active == anchor
    select(other)
    parent = bpy.data.collections.new("Mechanics")
    nested = bpy.data.collections.new("Inside mechanics")
    sibling = bpy.data.collections.new("Unrelated excluded")
    scene.collection.children.link(parent)
    parent.children.link(nested)
    parent.children.link(sibling)
    for collection in list(anchor.users_collection):
        collection.objects.unlink(anchor)
    nested.objects.link(anchor)
    bpy.ops.mesh.primitive_cube_add(location=(1, 2, 3), rotation=(0, 0, 0.3))
    cargo = ctx.active_object
    cargo.scale = (0.7, 0.4, 0.2)
    ctx.view_layer.update()
    before = cargo.matrix_world.copy()
    sdk.author_cargo(ctx, root, cargo, "rear", "Rear Cargo")
    ctx.view_layer.update()
    assert all(abs(a - b) < 1e-6 for x, y in zip(before, cargo.matrix_world) for a, b in zip(x, y))
    for collection in list(cargo.users_collection):
        collection.objects.unlink(cargo)
    nested.objects.link(cargo)
    side = sdk.empty(ctx, "Side", position=(2, 0, 0), shape="CUBE")
    sdk.author_cargo(ctx, root, side, "side", "Side Cargo")
    coupling = sdk.empty(ctx, "Tow anchor", position=(1, -3, 0.5))
    hitch = mesh("Hitch geometry")
    sdk.reparent(hitch, coupling)
    ctx.view_layer.update()
    hitch_world = hitch.matrix_world.copy()
    sdk.author_coupling(root, coupling, "tow", "Tow anchor", "tow")
    receive = sdk.empty(ctx, "Receiver anchor")
    sdk.author_coupling(root, receive, "receive", "Receiver", "receive")
    ctx.view_layer.update()
    assert matrix_close(hitch_world, hitch.matrix_world)
    coupling.instance_collection = bpy.data.collections.new("Coupling reference")
    coupling.instance_type = "COLLECTION"
    coupling.hide_set(True)
    select(other)
    outer = ctx.view_layer.layer_collection.children[parent.name]
    inner = outer.children[nested.name]
    sibling_layer = outer.children[sibling.name]
    outer.hide_viewport = True
    inner.exclude = True
    sibling_layer.exclude = True
    nested.hide_viewport = True
    hubs[0].hide_set(True)
    hubs[1].hide_viewport = True

    def state():
        return (
            outer.exclude,
            inner.exclude,
            outer.hide_viewport,
            sibling_layer.exclude,
            nested.hide_viewport,
            hubs[0].hide_get(),
            hubs[1].hide_viewport,
            archived.hide_get(),
            archived.hide_render,
            cargo.hide_render,
            coupling.instance_type,
            coupling.hide_get(),
            tuple(obj.name for obj in ctx.selected_objects),
            ctx.view_layer.objects.active,
        )

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "vehicle.glb"
        expected = state()
        sdk.export_vehicle(ctx, root, str(path))
        assert state() == expected
        good = path.read_bytes()
        length = struct.unpack_from("<I", good, 12)[0]
        nodes = json.loads(good[20 : 20 + length])["nodes"]
        cargo_nodes = {
            n["extras"]["ptc_id"]: n for n in nodes if n["extras"]["ptc_role"] == "cargo"
        }
        assert cargo_nodes.keys() == {"rear", "side"}
        assert all("mesh" not in node for node in cargo_nodes.values())
        rear = cargo_nodes["rear"]
        assert all(abs(a - b) < 1e-6 for a, b in zip(rear["translation"], (1, 3, -2)))
        assert all(abs(a - b) < 1e-6 for a, b in zip(rear["scale"], (0.7, 0.2, 0.4)))

        indexed = {n["extras"]["ptc_id"]: n for n in nodes}
        exported_anchor = indexed["tow"]
        assert "mesh" not in exported_anchor and "mesh" not in indexed["receive"]
        assert exported_anchor["translation"] == [1, 0.5, 3]
        (visual,) = (nodes[i] for i in exported_anchor["children"])
        assert "mesh" in visual and visual["extras"]["ptc_role"] == "coupling_visual"
        assert indexed["receive"]["extras"]["ptc_requires_power"] is True
        called = False

        def fail(**kwargs):
            nonlocal called
            called = True
            assert anchor.visible_get() and hubs[0].visible_get()
            assert not archived.select_get() and not other.select_get()
            assert sibling_layer.exclude
            Path(kwargs["filepath"]).write_bytes(b"partial")
            raise RuntimeError("injected export failure")

        try:
            sdk.export_vehicle(ctx, root, str(path), exporter=fail)
        except RuntimeError as error:
            assert str(error) == "injected export failure"
        else:
            raise AssertionError("Injected export error was ignored")
        assert called and state() == expected and path.read_bytes() == good
        for other_root, _, _, _ in fixtures:
            sdk.export_vehicle(ctx, other_root, str(path))
        assert state() == expected
        outer.exclude = True
        expected = state()
        sdk.export_vehicle(ctx, root, str(path))
        assert state() == expected
    print("PTC Vehicle export regression passed", flush=True)


def graphical_checks(drawn):
    ctx = bpy.context
    root, archived, anchor, hubs = fixture(8)
    region = next(r for r in ctx.area.regions if r.type == "UI") if ctx.area else None
    area = next(a for a in ctx.window.screen.areas if a.type == "VIEW_3D")
    area.spaces.active.show_region_ui = True
    region = region or next(r for r in area.regions if r.type == "UI")
    cases = [
        (None, None),
        (root, root),
        (hubs[0], hubs[0]),
        (root, mesh("Untagged")),
        (root, hubs[0]),
        (root, sdk.spin_pivot(hubs[0]).children[0]),
        (root, archived),
        (root, anchor),
    ]
    archived.hide_set(False)
    pending = iter(cases)
    current = None

    def advance():
        nonlocal current
        if current is not None and current not in drawn:
            raise RuntimeError(f"Sidebar did not complete draw for {current}")
        try:
            configured, selected = next(pending)
        except StopIteration:
            print("PTC Vehicle graphical sidebar regression passed", flush=True)
            bpy.ops.wm.quit_blender()
            return None
        ctx.scene.ptc_vehicle.root = configured
        select(selected)
        current = (configured.name if configured else None, selected.name if selected else None)
        region.active_panel_category = "PTC Vehicle"
        area.tag_redraw()
        return 0.6

    bpy.app.timers.register(advance, first_interval=0.6)


if "--ui" in options:
    drawn = set()
    original_draw = sdk.PTCVEHICLE_PT_sidebar.draw

    def draw(panel, context):
        original_draw(panel, context)
        root, obj = context.scene.ptc_vehicle.root, context.active_object
        drawn.add((root.name if root else None, obj.name if obj else None))

    sdk.PTCVEHICLE_PT_sidebar.draw = draw
    sdk.register()
    graphical_checks(drawn)
else:
    sdk.register()
    export_checks()
    wheel_assignment_checks()

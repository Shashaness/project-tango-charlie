"""Test embedded PTC distributions in a clean Blender 5.0.1 process."""

import argparse
import json
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

import addon_utils
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ptc_authoring_inventory import snapshot  # noqa: E402
from ptc_embed_sdk import HEADER, MODULES, embed, fingerprint, inventory, save_asset  # noqa: E402
from ptc_embedded_lifecycle import embedded_export_path  # noqa: E402

ASSETS = Path(__file__).resolve().parents[1] / "assets/blender"
AIRCRAFT, VEHICLE, CHARACTER = "ptc.aircraft", "ptc.vehicle", "ptc.character"
PANELS = {
    AIRCRAFT: ("TC167_PT_actions", "Aircraft"),
    VEHICLE: ("PTCVEHICLE_PT_sidebar", "Vehicle"),
    CHARACTER: ("PTC_PT_character", "Character"),
}
OPERATORS = {
    AIRCRAFT: bpy.ops.tc167.clip,
    VEHICLE: bpy.ops.ptc_vehicle.author,
    CHARACTER: bpy.ops.ptc.character_command,
}
SEQUENCE = (
    ("unrelated.blend", None),
    ("TC167.blend", AIRCRAFT),
    ("jeep_white.blend", VEHICLE),
    ("ATAT_773.blend", VEHICLE),
    ("female_pilot.blend", CHARACTER),
    ("jeep_white.blend", VEHICLE),
    ("unrelated.blend", None),
)


def open_file(path, *, trusted=True):
    assert bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=trusted) == {"FINISHED"}


def assert_registration(*expected):
    for sdk_id, (class_name, tab) in PANELS.items():
        panel = getattr(bpy.types, class_name, None)
        assert (panel is not None) == (sdk_id in expected), (sdk_id, bpy.data.filepath)
        if panel:
            assert panel.bl_category == tab and panel.poll(bpy.context)
            assert OPERATORS[sdk_id].poll()
        else:
            try:
                active = OPERATORS[sdk_id].poll()
            except AttributeError:
                active = False
            assert not active
    for sdk_id, prop in ((VEHICLE, "ptc_vehicle"), (CHARACTER, "ptc_character")):
        assert hasattr(bpy.types.Scene, prop) == (sdk_id in expected)
    lifecycle_handlers = [
        cb for cb in bpy.app.handlers.load_pre if getattr(cb, "ptc_lifecycle", None)
    ]
    assert len(lifecycle_handlers) <= 1
    assert sum(cb.__name__ == "before_save" for cb in bpy.app.handlers.save_pre) == (
        VEHICLE in expected
    )
    assert sum(cb.__name__ == "display_preview" for cb in bpy.app.handlers.frame_change_post) == (
        AIRCRAFT in expected
    )


def exercise(path, sdk_id, folder):
    output = folder / path.with_suffix(".glb").name
    assert embedded_export_path() == output
    scene = bpy.context.scene
    if sdk_id == AIRCRAFT:
        assert bpy.ops.tc167.clip(action_name="TC_Pose_Fighter") == {"FINISHED"}
        assert bpy.ops.tc167.validate_configuration(endpoints=True) == {"FINISHED"}
        assert bpy.ops.tc167.export_glb() == {"FINISHED"}
    elif sdk_id == VEHICLE:
        settings = scene.ptc_vehicle
        root = scene.objects["Vehicle Root"]
        bpy.context.view_layer.objects.active = root
        assert bpy.ops.ptc_vehicle.author(operation="RESOLVE") == {"FINISHED"}
        settings.output = ""
        assert bpy.ops.ptc_vehicle.author(operation="CHECK") == {"FINISHED"}
        assert bpy.ops.ptc_vehicle.author(operation="EXPORT") == {"FINISHED"}
        if path.name == "ATAT_773.blend":
            assert any(obj.get("ptc_role") == "coupling" for obj in scene.objects)
            anchor = bpy.data.objects.new("Scratch coupling", None)
            scene.collection.objects.link(anchor)
            bpy.context.view_layer.objects.active = anchor
            settings.identity = "regression.coupling"
            settings.cargo_name = "Scratch coupling"
            settings.coupling_interface = "receive"
            try:
                assert bpy.ops.ptc_vehicle.author(operation="COUPLING") == {"FINISHED"}
                assert anchor.parent == root and anchor["ptc_role"] == "coupling"
            finally:
                bpy.data.objects.remove(anchor, do_unlink=True)
    elif sdk_id == CHARACTER:
        settings = scene.ptc_character
        mesh = next(obj for obj in scene.objects if obj.get("ptc_character_version") == 1)
        bpy.context.view_layer.objects.active = mesh
        assert bpy.ops.ptc.character_command(command="assign") == {"FINISHED"}
        assert bpy.ops.ptc.character_command(command="validate") == {"FINISHED"}
        settings.output = ""
        assert bpy.ops.ptc.character_command(command="export") == {"FINISHED"}
        assert bpy.ops.ptc.character_command(command="validate_glb") == {"FINISHED"}
        settings.clip = "Walk"
        assert bpy.ops.ptc.character_command(command="preview") == {"FINISHED"}
        assert settings.rig.animation_data.action.name == "Walk"
    assert output.is_file()
    print(f"Export and authoring checks passed for {path.name}", flush=True)


def distribution_checks(folder):
    open_file(folder / "unrelated.blend", trusted=False)
    unrelated = bpy.data.texts.new("Artist notes")
    unrelated.write("Preserve these notes.")
    selected = [VEHICLE, CHARACTER]
    assert embed(selected)
    assert not embed(selected)
    assert {row["id"]: row["version"] for row in inventory()} == {
        sdk_id: MODULES[sdk_id].version for sdk_id in selected
    }
    assert all(row["fingerprint_valid"] and row["status"] == "current" for row in inventory())

    text = bpy.data.texts[MODULES[VEHICLE].text]
    text.write("# noncanonical edit\n")
    assert any(row["status"] == "invalid fingerprint" for row in inventory())
    _, _, body = text.as_string().partition("\n")
    header = json.loads(text.as_string().splitlines()[0][len(HEADER) :])
    header["source_sha256"] = fingerprint(body)
    text.clear()
    text.write(HEADER + json.dumps(header) + "\n" + body)
    assert any(row["status"] == "outdated" for row in inventory())

    duplicate = bpy.data.texts.new(text.name)
    duplicate.write(text.as_string())
    assert sum(row["duplicate"] for row in inventory()) == 2
    try:
        embed(selected)
    except ValueError as error:
        assert "duplicate" in str(error)
    else:
        raise AssertionError("Embedding silently accepted duplicate SDKs")
    assert embed(selected, prune_duplicates=True)
    assert not embed(selected)
    assert len(inventory()) == 2
    assert unrelated.as_string() == "Preserve these notes."

    mixed = folder / "multi-module.blend"
    shutil.copy2(folder / "unrelated.blend", mixed)
    save_asset(mixed)
    open_file(mixed, trusted=False)
    assert_registration()
    manual = {}
    exec(bpy.data.texts[MODULES[VEHICLE].text].as_string(), manual)
    assert_registration(VEHICLE)
    exec(bpy.data.texts[MODULES[VEHICLE].text].as_string(), {})
    assert_registration(VEHICLE)
    manual["deactivate_embedded"]()  # The earlier activation cannot unregister its replacement.
    assert_registration(VEHICLE)
    current = {}
    exec(bpy.data.texts[MODULES[VEHICLE].text].as_string(), current)
    current["deactivate_embedded"]()
    assert_registration()

    open_file(mixed)
    assert_registration(VEHICLE, CHARACTER)
    assert bpy.data.texts["Artist notes"].as_string() == "Preserve these notes."
    open_file(folder / "unrelated.blend")
    assert_registration()


def preservation_checks(folder):
    for filename, sdk_id in (("ATAT_773.blend", VEHICLE), ("female_pilot.blend", CHARACTER)):
        path = folder / filename
        open_file(path, trusted=False)
        before = snapshot()
        bpy.data.texts[MODULES[sdk_id].text].write("# old distribution")
        assert embed([sdk_id])
        save_asset(path)
        open_file(path, trusted=False)
        assert snapshot() == before, filename
        print(f"Protected-data round trip passed for {filename}", flush=True)


def export_path_checks(folder, assets):
    for filename, sdk_id in dict(SEQUENCE).items():
        if not sdk_id:
            continue
        category = "characters" if sdk_id == CHARACTER else "vehicles"
        source = assets / category / filename
        open_file(source)
        assert_registration(sdk_id)
        assert embedded_export_path() == assets.parent / "models" / category / (
            source.with_suffix(".glb").name
        )
        if sdk_id != AIRCRAFT:
            prop = "ptc_character" if sdk_id == CHARACTER else "ptc_vehicle"
            assert not getattr(bpy.context.scene, prop).output
        override = folder / "override.glb"
        assert embedded_export_path(str(override)) == override.resolve()

    archive = folder / "assets/blender/archives"
    archive.mkdir(parents=True)
    archived = archive / "TC167.blend"
    shutil.copy2(folder / "TC167.blend", archived)
    open_file(archived, trusted=False)
    assert embedded_export_path() == archived.with_suffix(".glb")
    try:
        embedded_export_path(str(folder / "assets/models/vehicles/TC167.glb"))
    except ValueError as error:
        assert "archived" in str(error)
    else:
        raise AssertionError("Archived source accepted an active runtime destination")


def prepare(folder, assets):
    bpy.ops.wm.read_factory_settings(use_empty=False)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "unrelated.blend"))
    for name, sdk_id in dict(SEQUENCE).items():
        if not sdk_id:
            continue
        candidates = (assets / "characters" / name, assets / "vehicles" / name)
        source = next(path for path in candidates if path.is_file())
        shutil.copy2(source, folder / name)


def headless(folder):
    for module in ("ptc_vehicle_sdk", "ptc_character_sdk"):
        assert not addon_utils.check(module)[1]
    errors = []
    for position, (name, sdk_id) in enumerate(SEQUENCE):
        path = folder / name
        open_file(path)
        assert_registration(*([sdk_id] if sdk_id else []))
        if sdk_id and position <= 4:
            assert inventory()[0]["status"] == "current"
            try:
                exercise(path, sdk_id, folder)
            except (AssertionError, RuntimeError) as error:
                errors.append((name, str(error)))
    distribution_checks(folder)
    preservation_checks(folder)
    if errors:
        raise RuntimeError(f"Embedded authoring export failures: {errors}")
    print("Embedded authoring headless regression passed", flush=True)


def gui(workspace, screenshots):
    folder = Path(workspace.name)
    screenshots.mkdir(parents=True, exist_ok=True)
    steps = iter(enumerate(SEQUENCE))
    pending = None
    export_errors = []

    def advance():
        nonlocal pending
        try:
            if pending is None:
                index, (name, sdk_id) = next(steps)
                open_file(folder / name)
                assert_registration(*([sdk_id] if sdk_id else []))
                window = bpy.context.window_manager.windows[0]
                area = max(
                    (area for area in window.screen.areas if area.type == "VIEW_3D"),
                    key=lambda area: area.width * area.height,
                )
                with bpy.context.temp_override(window=window, area=area):
                    area.spaces.active.show_region_ui = True
                pending = index, name, sdk_id, window, area, False
                area.tag_redraw()
                return 1.0
            index, name, sdk_id, window, area, tab_selected = pending
            region = next(region for region in area.regions if region.type == "UI")
            screenshot = screenshots / f"{index + 1:02d}_{Path(name).stem}.png"
            if sdk_id and not tab_selected:
                if sdk_id == VEHICLE:
                    bpy.context.scene.ptc_vehicle.root = bpy.context.scene.objects["Vehicle Root"]
                with bpy.context.temp_override(window=window, area=area, region=region):
                    region.active_panel_category = PANELS[sdk_id][1]
                    window.cursor_warp(area.x + 40, area.y + 40)
                    region.tag_redraw()
                pending = index, name, sdk_id, window, area, True
                area.tag_redraw()
                return 1.0
            with bpy.context.temp_override(window=window, area=area, region=region):
                if sdk_id:
                    assert region.active_panel_category == PANELS[sdk_id][1]
                bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)
                assert bpy.ops.screen.screenshot(filepath=str(screenshot)) == {"FINISHED"}
                if sdk_id and index <= 4:
                    try:
                        exercise(folder / name, sdk_id, folder)
                    except (AssertionError, RuntimeError) as error:
                        export_errors.append((name, str(error)))
            pending = None
            return 0.5
        except StopIteration:
            print("Embedded authoring graphical file switching passed", flush=True)
            if export_errors:
                print(f"Embedded authoring graphical export failures: {export_errors}", flush=True)
            else:
                print("Embedded authoring graphical export checks passed", flush=True)
        except Exception:
            traceback.print_exc()
        workspace.cleanup()
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(advance, persistent=True, first_interval=0.5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets-dir", type=Path, default=ASSETS)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
    if args.screenshots:
        workspace = tempfile.TemporaryDirectory(prefix="ptc-embedded-gui-")
        prepare(Path(workspace.name), args.assets_dir)
        gui(workspace, args.screenshots)
    else:
        with tempfile.TemporaryDirectory(prefix="ptc-embedded-test-") as temporary:
            folder = Path(temporary)
            prepare(folder, args.assets_dir)
            export_path_checks(folder, args.assets_dir.resolve())
            headless(folder)


if __name__ == "__main__":
    main()

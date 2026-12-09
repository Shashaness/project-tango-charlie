"""Distribute canonical authoring SDKs using Blender Text datablocks.

Run Blender with --disable-autoexec --python-exit-code 1 --python this_file -- ...
"""

import argparse
import ast
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

TOOLS = Path(__file__).resolve().parent
HEADER = "# PTC Embedded SDK "
ENTRY_POINT = """
def activate_embedded():
    embedded_lifecycle.activate(register, unregister)


def deactivate_embedded():
    embedded_lifecycle.deactivate()


activate_embedded()
"""


@dataclass(frozen=True)
class Module:
    name: str
    asset_type: str
    version: str
    contract_version: int
    source: str
    text: str
    required_texts: tuple[str, ...] = ()


MODULES = {
    "ptc.aircraft": Module(
        "TC167 Authoring",
        "aircraft",
        "1.0.0",
        1,
        "tc167_authoring_controls.py",
        "TC167_Action_Controls.py",
        ("TC167_AUTHORING_MANIFEST.json",),
    ),
    "ptc.vehicle": Module(
        "PTC Vehicle",
        "vehicle",
        "1.1.0",
        1,
        "ptc_vehicle_sdk.py",
        "PTC_Vehicle_SDK.py",
    ),
    "ptc.character": Module(
        "PTC Character",
        "character",
        "1.2.0",
        1,
        "ptc_character_sdk.py",
        "PTC_Character_SDK.py",
    ),
    "ptc.building": Module(
        "PTC Building",
        "building",
        "1.2.0",
        1,
        "ptc_building_sdk.py",
        "PTC_Building_SDK.py",
    ),
}


def fingerprint(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def distribution(sdk_id):
    module = MODULES[sdk_id]
    lifecycle = (TOOLS / "ptc_embedded_lifecycle.py").read_text(encoding="utf-8")
    canonical = (TOOLS / module.source).read_text(encoding="utf-8")
    metadata = {
        "id": sdk_id,
        "name": module.name,
        "asset_type": module.asset_type,
        "version": module.version,
        "contract_version": module.contract_version,
        "text": module.text,
        "registration": "activate_embedded",
        "unregistration": "deactivate_embedded",
    }
    body = (
        f"PTC_EMBEDDED = {metadata!r}\n\n{lifecycle}\n"
        "embedded_lifecycle = EmbeddedLifecycle(PTC_EMBEDDED)\n\n"
        f"{canonical}\n{ENTRY_POINT}"
    )
    metadata["source_sha256"] = fingerprint(body)
    return HEADER + json.dumps(metadata, sort_keys=True) + "\n" + body


def known_text(name):
    # Blender gives duplicate Text datablocks a numeric suffix.
    base = re.sub(r"\.\d{3,}$", "", name)
    return next((sdk_id for sdk_id, module in MODULES.items() if module.text == base), None)


def inventory():
    rows = []
    for text in bpy.data.texts:
        source = text.as_string()
        header, _, body = source.partition("\n")
        sdk_id = known_text(text.name)
        if not header.startswith(HEADER):
            if sdk_id:
                rows.append({"text": text.name, "id": sdk_id, "status": "legacy"})
            continue
        try:
            metadata = json.loads(header[len(HEADER) :])
            if not isinstance(metadata, dict) or not isinstance(metadata["id"], str):
                raise ValueError("Invalid SDK identifier")
        except (ValueError, KeyError):
            rows.append({"text": text.name, "id": sdk_id, "status": "invalid header"})
            continue
        sdk_id = metadata["id"]
        claimed_fingerprint = metadata.get("source_sha256")
        valid = claimed_fingerprint == fingerprint(body)
        manifest = {key: value for key, value in metadata.items() if key != "source_sha256"}
        # The declaration used by Blender must match the human-readable header.
        try:
            declaration = body.splitlines()[0].removeprefix("PTC_EMBEDDED = ")
            valid = valid and ast.literal_eval(declaration) == manifest
        except (IndexError, ValueError, SyntaxError):
            valid = False
        rows.append(
            {
                **metadata,
                "text": text.name,
                "fingerprint_valid": valid,
                "status": (
                    "invalid fingerprint"
                    if not valid
                    else "unknown SDK"
                    if sdk_id not in MODULES
                    else "outdated"
                    if source != distribution(sdk_id)
                    else "misconfigured"
                    if text.name != MODULES[sdk_id].text or not text.use_module
                    else "current"
                ),
            }
        )
    for row in rows:
        row["duplicate"] = sum(other["id"] == row["id"] for other in rows) > 1
    return rows


def embed(sdk_ids, *, prune_duplicates=False):
    current = inventory()
    plan = []
    for sdk_id in dict.fromkeys(sdk_ids):
        module = MODULES[sdk_id]
        missing = [name for name in module.required_texts if name not in bpy.data.texts]
        if missing:
            raise ValueError(f"{module.name} requires Blender Texts: {', '.join(missing)}")
        matches = [row for row in current if row["id"] == sdk_id]
        duplicates = [row["text"] for row in matches if row["text"] != module.text]
        if duplicates and not prune_duplicates:
            raise ValueError(
                f"{sdk_id}: review duplicate Texts {duplicates}; use --prune-duplicates."
            )
        slot = bpy.data.texts.get(module.text)
        if slot and not any(row["text"] == slot.name for row in matches):
            raise ValueError(f"{module.text}: existing Text declares a different SDK.")
        source = distribution(sdk_id)
        plan.append((module, slot, source, duplicates))

    changed = False
    for module, slot, source, duplicates in plan:
        for name in duplicates:
            bpy.data.texts.remove(bpy.data.texts[name])
            changed = True
        if slot is None:
            slot = bpy.data.texts.new(module.text)
        if slot.as_string() != source or not slot.use_module:
            slot.clear()
            slot.write(source)
            slot.use_module = True
            changed = True
    return changed


def save_asset(path):
    with path.open("rb") as stream:
        compressed = stream.read(4) != b"BLEN"
    with TemporaryDirectory(prefix=".ptc-embed-", dir=path.parent) as temporary:
        staged = Path(temporary) / path.name
        result = bpy.ops.wm.save_as_mainfile(
            filepath=str(staged),
            copy=True,
            relative_remap=False,
            compress=compressed,
        )
        if result != {"FINISHED"}:
            raise RuntimeError(f"Blender could not save {path}")
        staged.chmod(path.stat().st_mode & 0o777)
        os.replace(staged, path)


def main(args):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("report", "validate", "embed"))
    parser.add_argument("files", metavar="FILE", nargs="+", type=Path)
    parser.add_argument("--module", action="append", choices=MODULES)
    parser.add_argument("--prune-duplicates", action="store_true")
    options = parser.parse_intermixed_args(args)
    if options.operation == "embed" and not options.module:
        parser.error("embed requires at least one explicit --module")
    if options.operation != "embed" and (options.module or options.prune_duplicates):
        parser.error("--module and --prune-duplicates are only supported by embed")

    errors = []
    for path in options.files:
        path = path.resolve(strict=True)
        if path.suffix.lower() != ".blend":
            parser.error(f"Expected a .blend file: {path}")
        if bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False) != {"FINISHED"}:
            raise RuntimeError(f"Blender could not open {path}")
        if options.operation == "embed":
            if (TOOLS.parent / "assets/source") in path.parents:
                parser.error(f"Save a working copy outside assets/source before embedding: {path}")
            if embed(options.module, prune_duplicates=options.prune_duplicates):
                save_asset(path)
        rows = inventory()
        print(json.dumps({"file": str(path), "sdks": rows}, sort_keys=True))
        if options.operation == "validate" and (
            not rows or any(row["status"] != "current" or row["duplicate"] for row in rows)
        ):
            errors.append(str(path))
    if errors:
        raise ValueError(f"Embedded SDK validation failed for {', '.join(errors)}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])

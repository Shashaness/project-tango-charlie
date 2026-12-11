"""Opt-in local manifest for a compiled flat building."""

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@lru_cache(maxsize=2)
def read_package(path):
    if path.stat().st_size > 128 * 1024:
        raise ValueError("Building manifest exceeds its size budget")
    package = json.loads(path.read_text(encoding="utf-8"))
    asset = path.parent / "building.glb"
    if package["version"] != 1 or file_digest(asset) != package["room"]["asset_sha256"]:
        raise ValueError("Incompatible authored building package or asset fingerprint")
    return package, asset


def package_for(identity=None):
    source = os.environ.get("PTC_BUILDING_MANIFEST")
    if not source:
        return None
    result = read_package(Path(source).expanduser().resolve())
    if identity is not None and result[0]["room"]["building"] != identity:
        return None
    return result

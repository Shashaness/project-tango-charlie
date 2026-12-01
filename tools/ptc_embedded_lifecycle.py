"""Shared lifecycle bundled into each PTC authoring Text."""

import traceback
from pathlib import Path

import addon_utils
import bpy
from bpy.app.handlers import persistent

_REGISTRY_KEY = "ptc_embedded_authoring_v1"
_LEGACY_MODULES = {
    "ptc_vehicle_sdk": "PTCVEHICLE_PT_sidebar",
    "ptc_character_sdk": "PTC_PT_character",
}


@persistent
def unload_embedded_sdks(_filepath):
    for sdk in tuple(bpy.app.driver_namespace.get(_REGISTRY_KEY, {}).values()):
        try:
            sdk.deactivate()
        except Exception:
            traceback.print_exc()


unload_embedded_sdks.ptc_lifecycle = _REGISTRY_KEY


class EmbeddedLifecycle:
    def __init__(self, metadata):
        self.metadata = metadata
        self.sdk_id = metadata["id"]
        self.text_uid = None
        self.unregister = None

    def applies(self, context):
        text = bpy.data.texts.get(self.metadata["text"])
        return (
            context.scene is not None
            and text is not None
            and text.session_uid == self.text_uid
            and bpy.app.driver_namespace.get(_REGISTRY_KEY, {}).get(self.sdk_id) is self
        )

    def draw_info(self, layout):
        metadata = self.metadata
        info = layout.box()
        info.label(text=f"{metadata['name']} {metadata['version']} · Embedded")
        info.label(
            text=f"{metadata['asset_type'].replace('_', ' ').title()}"
            f" · Asset contract {metadata['contract_version']}"
        )

    def deactivate(self):
        registry = bpy.app.driver_namespace.get(_REGISTRY_KEY, {})
        if registry.get(self.sdk_id) is self:
            try:
                self.unregister()
            finally:
                registry.pop(self.sdk_id, None)
                self.text_uid = None
                self.unregister = None

    def activate(self, register, unregister):
        text = bpy.data.texts.get(self.metadata["text"])
        if text is None:
            raise RuntimeError("Run this SDK from its embedded Blender Text.")
        registry = bpy.app.driver_namespace.setdefault(_REGISTRY_KEY, {})
        previous = registry.get(self.sdk_id)
        if previous:
            previous.deactivate()

        # Retire only the known PTC add-ons for this Blender session. Preserve preferences.
        for module, panel in _LEGACY_MODULES.items():
            registered = getattr(bpy.types, panel, None)
            if registered is not None and registered.__module__ == module:
                addon_utils.disable(module, default_set=False)

        self.text_uid = text.session_uid
        self.unregister = unregister
        registry[self.sdk_id] = self
        try:
            register()
        except Exception:
            try:
                self.deactivate()
            except Exception:
                traceback.print_exc()
            raise

        handlers = bpy.app.handlers.load_pre
        if not any(
            getattr(handler, "ptc_lifecycle", None) == _REGISTRY_KEY for handler in handlers
        ):
            handlers.append(unload_embedded_sdks)


def default_export_path(blend_path):
    """Mirror a categorized source in models, or export beside a standalone file."""
    source = Path(blend_path)
    if not source.name:
        raise ValueError("Save the Blender file or choose a GLB destination.")
    category = source.parent
    blender = category.parent
    if (
        blender.name == "blender"
        and blender.parent.name == "assets"
        and category.name not in {"archive", "archives"}
    ):
        return blender.parent / "models" / category.name / source.with_suffix(".glb").name
    return source.with_suffix(".glb")


def embedded_export_path(filepath=""):
    source = bpy.data.filepath
    destination = (
        Path(bpy.path.abspath(filepath)).expanduser().resolve()
        if filepath
        else default_export_path(source)
    )
    source_parents = Path(source).parents
    archived = any(
        path.name in {"archive", "archives"}
        and path.parent.name == "blender"
        and path.parent.parent.name == "assets"
        for path in source_parents
    )
    if archived and any(
        path.name == "models" and path.parent.name == "assets" for path in destination.parents
    ):
        raise ValueError("Export archived Blender files outside runtime assets.")
    return destination

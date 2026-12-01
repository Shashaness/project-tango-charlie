"""Record protected Blender asset data with scripting and dependency execution disabled."""

import hashlib
import json
import sys
from pathlib import Path

import bpy


def freeze(value):
    if isinstance(value, bpy.types.ID):
        return (
            value.bl_rna.identifier,
            value.name,
            value.library.filepath if value.library else "",
        )
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if hasattr(value, "items"):
        return {key: freeze(item) for key, item in value.items()}
    return [freeze(item) for item in value]


def custom(item):
    try:
        properties = item.items()
    except TypeError:
        return {}
    return {key: freeze(value) for key, value in properties}


def simple_rna(item):
    """Capture scalar and array RNA settings, including constraints and node defaults."""
    values = {}
    for prop in item.bl_rna.properties:
        if prop.identifier in {"rna_type", "session_uid"} or prop.type == "COLLECTION":
            continue
        value = getattr(item, prop.identifier)
        if prop.type == "POINTER" and value is not None and not isinstance(value, bpy.types.ID):
            continue
        values[prop.identifier] = sorted(value) if isinstance(value, set) else freeze(value)
    return values


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def mesh_data(mesh):
    return [
        [(tuple(v.co), [(g.group, g.weight) for g in v.groups]) for v in mesh.vertices],
        [tuple(e.vertices) for e in mesh.edges],
        [(tuple(p.vertices), p.material_index, p.use_smooth) for p in mesh.polygons],
        [
            (attr.name, attr.domain, attr.data_type, [simple_rna(value) for value in attr.data])
            for attr in mesh.attributes
        ],
        [(uv.name, [tuple(d.vector) for d in uv.uv]) for uv in mesh.uv_layers],
        [freeze(material) for material in mesh.materials],
        custom(mesh),
        (
            [
                (key.name, [tuple(point.co) for point in key.data])
                for key in mesh.shape_keys.key_blocks
            ]
            if mesh.shape_keys
            else []
        ),
    ]


def action_data(action):
    return [
        tuple(action.frame_range),
        custom(action),
        [(slot.handle, slot.identifier) for slot in action.slots],
        [
            (
                layer.name,
                simple_rna(strip),
                [
                    (
                        bag.slot_handle,
                        [
                            (
                                simple_rna(curve),
                                [simple_rna(key) for key in curve.keyframe_points],
                                [simple_rna(mod) for mod in curve.modifiers],
                                [simple_rna(point) for point in curve.sampled_points],
                            )
                            for curve in bag.fcurves
                        ],
                    )
                    for bag in strip.channelbags
                ],
            )
            for layer in action.layers
            for strip in layer.strips
        ],
    ]


def bindings(obj):
    data = obj.animation_data
    if data is None:
        return None
    return [
        simple_rna(data),
        [
            (simple_rna(track), [simple_rna(strip) for strip in track.strips])
            for track in data.nla_tracks
        ],
        [
            (
                simple_rna(curve),
                curve.driver.expression,
                [
                    (
                        variable.name,
                        variable.type,
                        [simple_rna(target) for target in variable.targets],
                    )
                    for variable in curve.driver.variables
                ],
            )
            for curve in data.drivers
        ],
    ]


def object_data(obj):
    return [
        freeze(obj.parent),
        obj.parent_type,
        obj.parent_bone,
        freeze(obj.data),
        freeze(obj.matrix_parent_inverse),
        freeze(obj.matrix_basis),
        custom(obj),
        [group.name for group in obj.vertex_groups],
        [(slot.link, freeze(slot.material)) for slot in obj.material_slots],
        [(simple_rna(mod), custom(mod)) for mod in obj.modifiers],
        [simple_rna(constraint) for constraint in obj.constraints],
        bindings(obj),
        [
            (
                bone.name,
                simple_rna(bone),
                custom(bone),
                [simple_rna(constraint) for constraint in bone.constraints],
            )
            for bone in obj.pose.bones
        ]
        if obj.pose
        else [],
    ]


def material_data(material):
    tree = material.node_tree
    return [
        simple_rna(material),
        custom(material),
        [
            [
                (
                    simple_rna(node),
                    [simple_rna(socket) for socket in node.inputs],
                    [simple_rna(socket) for socket in node.outputs],
                )
                for node in tree.nodes
            ],
            [
                (
                    link.from_node.name,
                    link.from_socket.identifier,
                    link.to_node.name,
                    link.to_socket.identifier,
                )
                for link in tree.links
            ],
        ]
        if tree
        else None,
    ]


def snapshot():
    return {
        "scenes": {
            s.name: {
                "metadata": custom(s),
                "objects": sorted(s.objects.keys()),
                "units": simple_rna(s.unit_settings),
                "timing": [
                    s.frame_start,
                    s.frame_end,
                    s.frame_current,
                    s.render.fps,
                    s.render.fps_base,
                ],
            }
            for s in bpy.data.scenes
        },
        "objects": {
            o.name: {
                "type": o.type,
                "parent": o.parent.name if o.parent else None,
                "data": o.data.name if o.data else None,
                "metadata": custom(o),
                "sha256": digest(object_data(o)),
            }
            for o in bpy.data.objects
        },
        "meshes": {
            m.name: {
                "vertices": len(m.vertices),
                "edges": len(m.edges),
                "faces": len(m.polygons),
                "uv_layers": list(m.uv_layers.keys()),
                "sha256": digest(mesh_data(m)),
            }
            for m in bpy.data.meshes
        },
        "armatures": {
            a.name: {
                "bones": list(a.bones.keys()),
                "sha256": digest(
                    [
                        custom(a),
                        [
                            (
                                b.name,
                                b.parent.name if b.parent else None,
                                freeze(b.matrix_local),
                                simple_rna(b),
                                custom(b),
                            )
                            for b in a.bones
                        ],
                    ]
                ),
            }
            for a in bpy.data.armatures
        },
        "actions": {
            a.name: {"frame_range": list(a.frame_range), "sha256": digest(action_data(a))}
            for a in bpy.data.actions
        },
        "materials": {m.name: digest(material_data(m)) for m in bpy.data.materials},
        "images": {
            i.name: {
                "path": i.filepath,
                "colorspace": i.colorspace_settings.name,
                "packed": [hashlib.sha256(p.packed_file.data).hexdigest() for p in i.packed_files],
            }
            for i in bpy.data.images
        },
        "texts": {
            t.name: {
                "sha256": hashlib.sha256(t.as_string().encode()).hexdigest(),
                "registered": t.use_module,
            }
            for t in bpy.data.texts
        },
    }


def main(args):
    output, *files = args
    report = {}
    for name in files:
        path = Path(name)
        bpy.ops.wm.open_mainfile(filepath=str(path.resolve()), use_scripts=False)
        with path.open("rb") as stream:
            sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        report[name] = {"sha256": sha256, "data": snapshot()}
    Path(output).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :])

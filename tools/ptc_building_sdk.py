"""Building authoring and structural validation for the PTC building contract."""

import itertools
import json
import math
import re
import textwrap
from dataclasses import asdict, dataclass

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)
from mathutils import Matrix, Vector

bl_info = {
    "name": "PTC Building",
    "author": "Project Tango Charlie",
    "version": (1, 2, 0),
    "blender": (5, 0, 0),
    "location": "3D View > Sidebar > Building",
    "category": "3D View",
}
SCHEMA = "ptc.building@1"
MAX_ID = 80
MAX_LIST = 8
MAX_JSON = 512
FIELDS = {
    "ptc_id",
    "ptc_role",
    "ptc_roles",
    "ptc_visibility",
    "ptc_space_id",
    "ptc_proxy_kind",
    "ptc_collision_mask",
    "ptc_portal_id",
    "ptc_side",
    "ptc_anchor_role",
}
MESH_ROLES = {"visual", "collision", "support", "door", "authoring"}
EMPTY_ROLES = {"anchor", "space", "workstation"}
VISIBILITY = {"exterior", "interior", "shared", "none"}
MASK = {"pedestrian", "vehicle", "interaction", "camera"}
ANCHORS = {"approach", "arrival", "workstation", "spawn", "placement", "navigation"}
SIDES = {"inside", "outside"}
REPORT = None
VALIDATION_REPORTS = {}


@dataclass(frozen=True)
class Issue:
    rule: str
    severity: str
    object: str
    field: str
    explanation: str


def identifier(value):
    return (
        isinstance(value, str)
        and re.fullmatch(rf"[A-Za-z0-9][A-Za-z0-9_.:-]{{0,{MAX_ID - 1}}}", value) is not None
    )


def properties(obj):
    return {name: obj[name] for name in obj.keys() if name.startswith("ptc_")}


def read_fields(values, enums, ids, lists, report):
    """Validate Blender ID properties or exported extras, retaining only typed values."""
    result = {}
    for key, value in values.items():
        if key in enums:
            if not isinstance(value, str) or value not in enums[key]:
                report("enum", key, f"Choose one of {', '.join(sorted(enums[key]))}.")
                continue
        elif key in ids:
            if not identifier(value):
                report("identifier", key, "Use a stable ASCII identifier of 1–80 characters.")
                continue
        elif key in lists:
            try:
                decoded = (
                    json.loads(value) if isinstance(value, str) and len(value) <= MAX_JSON else None
                )
                if (
                    not isinstance(decoded, list)
                    or not 1 <= len(decoded) <= MAX_LIST
                    or any(
                        not isinstance(entry, str) or entry not in lists[key] for entry in decoded
                    )
                    or len(set(decoded)) != len(decoded)
                ):
                    raise ValueError
            except (ValueError, RecursionError):
                report("list", key, "Use a bounded JSON string containing unique supported names.")
                continue
            value = decoded
        elif key.startswith("ptc_"):
            report("unknown_metadata", key, "Remove or migrate the unsupported PTC field.")
            continue
        else:
            continue
        result[key] = value
    return result


def component_metadata(values, report):
    """Compile the same component tags from a Blender object or a GLB node."""
    if not FIELDS.intersection(values):
        report("classification_missing", "ptc_role", "Assign an explicit role and component ID.")
    tags = read_fields(
        values,
        {
            "ptc_role": MESH_ROLES | EMPTY_ROLES,
            "ptc_visibility": VISIBILITY,
            "ptc_proxy_kind": {"box"},
            "ptc_side": SIDES,
            "ptc_anchor_role": ANCHORS,
        },
        {"ptc_id", "ptc_space_id", "ptc_portal_id"},
        {"ptc_roles": MESH_ROLES | EMPTY_ROLES, "ptc_collision_mask": MASK},
        report,
    )
    singular = tags.pop("ptc_role", None)
    roles = tags.get("ptc_roles", [singular] if singular else [])
    if singular and singular not in roles:
        report("contradictory_roles", "ptc_roles", "Include the singular role in the plural list.")
    tags["ptc_roles"] = sorted(roles)
    for key in ("ptc_id", "ptc_roles"):
        if not tags.get(key):
            report("required", key, "Assign a valid component ID and at least one role.")
    return tags


def transform_valid(matrix):
    if not all(math.isfinite(v) for row in matrix for v in row):
        return False
    if any(abs(matrix[3][i] - (i == 3)) > 1e-6 for i in range(4)):
        return False
    axes = [matrix.to_3x3().col[i] for i in range(3)]
    if min(axis.length for axis in axes) <= 1e-8:
        return False
    axes = [axis.normalized() for axis in axes]
    return all(abs(a.dot(b)) <= 1e-5 for a, b in itertools.combinations(axes, 2)) and (
        axes[0].dot(axes[1].cross(axes[2])) > 0
    )


def active_root(scene, selected):
    obj = selected
    while obj:
        if "ptc_schema" in obj or "ptc_building_id" in obj:
            return obj
        obj = obj.parent
    roots = [obj for obj in scene.objects if "ptc_schema" in obj or "ptc_building_id" in obj]
    return roots[0] if len(roots) == 1 else None


def suggestions(name, kind):
    if name in {"door.inside", "door.outside"}:
        return ["door visual candidate; needs explicit portal association"]
    if name == "floor" or name.startswith("floor."):
        return ["support candidate; elevation comes from geometry"]
    if name == "walls":
        return ["visual wall candidate; requires reviewed collision proxies"]
    if kind == "EMPTY" and name in {"ingredients", "water", "oven", "counter", "table"}:
        return ["workstation candidate"]
    return []


def inspect(scene, selected=None, *, selection_only=False):
    """Inventory without editing objects, tags, selection, datablocks or disk."""
    root = active_root(scene, selected)
    objects = (
        ([selected] if selected is not None else [])
        if selection_only
        else ([root, *root.children_recursive] if root else list(scene.objects))
    )
    return {
        "root": root.name if root else None,
        "objects": [
            {
                "name": obj.name,
                "type": obj.type,
                "parent": obj.parent.name if obj.parent else None,
                "collections": sorted(c.name for c in obj.users_collection),
                "world_matrix": [list(row) for row in obj.matrix_world],
                "suggestions": suggestions(obj.name, obj.type),
                "tagged_fields": sorted(properties(obj)),
            }
            for obj in objects
        ],
    }


def validate(scene, selected=None):
    """Check structural metadata only. No physical clearance or package approval."""
    issues = []
    root = active_root(scene, selected)

    def emit(rule, field, explanation, obj=None):
        issues.append(Issue(rule, "error", obj.name if obj else "", field, explanation))

    if root is None:
        emit("root_missing", "ptc_building_id", "Select one explicitly tagged building root.")
        emit("schema_missing", "ptc_schema", f"A root must declare {SCHEMA}.")
        emit(
            "portal_missing", "ptc_portal_id", "No explicit portal endpoints have been established."
        )
        for obj in scene.objects:
            if suggestions(obj.name, obj.type) and not FIELDS.intersection(properties(obj)):
                emit(
                    "classification_missing",
                    "ptc_role",
                    "Name is a suggestion only; assign explicit semantics.",
                    obj,
                )
        return issues

    root_tags = read_fields(
        properties(root),
        {
            "ptc_schema": {SCHEMA},
            "ptc_movement_profile": {"walk_only"},
            "ptc_collision_profile": {"flat_v1"},
        },
        {"ptc_building_id"},
        {},
        lambda rule, field, text: emit(rule, field, text, root),
    )
    for key in ("ptc_schema", "ptc_building_id"):
        if key not in root_tags:
            emit("required", key, "Assign a valid building identity and schema.", root)
    definition_id = root_tags.get("ptc_building_id")
    if definition_id and any(
        obj != root and obj.get("ptc_building_id") == definition_id for obj in scene.objects
    ):
        emit(
            "duplicate_building_id",
            "ptc_building_id",
            "Building definition ID already exists in this scene.",
            root,
        )
    if root.type != "EMPTY":
        emit("root_type", "type", "Use an Empty as the building definition root.", root)

    components = []
    ids = set()
    if not transform_valid(root.matrix_world):
        emit(
            "transform",
            "matrix_world",
            "Use a finite nonsingular transform without reflection or shear.",
            root,
        )
    for obj in root.children_recursive:

        def report(rule, field, text, obj=obj):
            emit(rule, field, text, obj)

        if owner(obj) != root:
            report("building_ownership", "parent", "Nested building definitions are unsupported.")
            continue
        tags = component_metadata(properties(obj), report)
        if not transform_valid(obj.matrix_world):
            report(
                "transform",
                "matrix_world",
                "Use a finite nonsingular transform without reflection or shear.",
            )
        identity = tags.get("ptc_id")
        if identity is not None:
            if identity == "exterior":
                report(
                    "reserved_id", "ptc_id", "Exterior is the reserved regional space reference."
                )
            if identity in ids:
                report("duplicate_id", "ptc_id", f"Already used in this building: {identity}.")
            ids.add(identity)
        roles = set(tags["ptc_roles"])
        components.append((obj, tags, roles))
        allowed = (
            MESH_ROLES if obj.type == "MESH" else EMPTY_ROLES if obj.type == "EMPTY" else set()
        )
        if roles - allowed or (roles & {"space", "authoring"} and len(roles) != 1):
            report(
                "role_type",
                "ptc_roles",
                "Keep mesh roles on meshes and anchor/space roles on appropriate empties.",
            )
        if "door" in roles and "visual" not in roles:
            report(
                "door_visual", "ptc_roles", "A door representation must also have the visual role."
            )
        visibility = tags.get("ptc_visibility", "none")
        if ("visual" in roles) != (visibility != "none"):
            report("visibility", "ptc_visibility", "Assign visible scopes only to visual geometry.")
        if "collision" in roles:
            if not {"ptc_proxy_kind", "ptc_collision_mask"} <= tags.keys():
                report(
                    "proxy_fields", "ptc_proxy_kind", "Specify supported proxy kind and query mask."
                )
        elif {"ptc_proxy_kind", "ptc_collision_mask"} & tags.keys():
            report("proxy_role", "ptc_proxy_kind", "Proxy fields require the collision role.")
        anchor = tags.get("ptc_anchor_role")
        if ("anchor" in roles) != bool(anchor) or (
            "workstation" in roles and anchor != "workstation"
        ):
            report(
                "anchor_role",
                "ptc_anchor_role",
                "Assign an anchor kind consistent with the anchor roles.",
            )
        attached = bool(tags.get("ptc_portal_id") or tags.get("ptc_side"))
        endpoint = anchor in {"approach", "arrival"}
        if attached or endpoint or "door" in roles:
            if not (
                tags.get("ptc_portal_id") and tags.get("ptc_side") and (endpoint or "door" in roles)
            ):
                report(
                    "portal_association",
                    "ptc_portal_id",
                    "Link a door visual or endpoint anchor to both portal and side.",
                )
        if (
            "door" in roles
            and attached
            and visibility
            != {"inside": "interior", "outside": "exterior"}.get(tags.get("ptc_side"))
        ):
            report(
                "portal_visibility",
                "ptc_visibility",
                "Match the door's render scope to its portal side.",
            )
        if obj.type == "MESH" and roles & {"collision", "support"} and not obj.data.polygons:
            report("geometry_missing", "data", "Use a mesh with actual support or proxy faces.")

    spaces = {"exterior"} | {
        tags["ptc_id"]
        for obj, tags, roles in components
        if obj.type == "EMPTY" and roles == {"space"} and "ptc_id" in tags
    }
    portals = {}
    doors = {}
    support = exterior_collision = False
    for obj, tags, roles in components:
        space = tags.get("ptc_space_id")
        needs_space = (
            bool(roles & {"collision", "support", "anchor"})
            or tags.get("ptc_visibility") == "interior"
        )
        if (needs_space and space is None) or (space is not None and space not in spaces):
            emit(
                "space_reference",
                "ptc_space_id",
                "Reference exterior or an explicit space ID in this building.",
                obj,
            )
        if tags.get("ptc_visibility") == "interior" and space == "exterior":
            emit(
                "interior_space", "ptc_space_id", "Interior visuals require an interior space.", obj
            )
        side, portal = tags.get("ptc_side"), tags.get("ptc_portal_id")
        if portal:
            endpoints = portals.setdefault(portal, {})
            if side and (space not in spaces or ((side == "outside") != (space == "exterior"))):
                emit(
                    "portal_space",
                    "ptc_space_id",
                    "Bind the endpoint or visual to the matching side's space.",
                    obj,
                )
            if side and "door" in roles:
                sides = doors.setdefault(portal, set())
                if side in sides:
                    emit(
                        "duplicate_portal_door",
                        "ptc_side",
                        f"{portal} already has a door visual on the {side} side.",
                        obj,
                    )
                sides.add(side)
            kind = tags.get("ptc_anchor_role") if "anchor" in roles else None
            if side and kind in {"approach", "arrival"}:
                pair = (side, kind)
                if pair in endpoints:
                    emit(
                        "duplicate_endpoint",
                        "ptc_anchor_role",
                        f"Duplicate endpoint for {portal}: {side} {kind}.",
                        obj,
                    )
                else:
                    endpoints[pair] = space
        if obj.type == "MESH" and obj.data.polygons:
            support |= "support" in roles and space in spaces - {"exterior"}
            exterior_collision |= (
                "collision" in roles
                and space == "exterior"
                and "ptc_proxy_kind" in tags
                and "ptc_collision_mask" in tags
            )

    if not support:
        emit(
            "support_missing", "ptc_role", "Add a walkable support mesh in an interior space.", root
        )
    if not exterior_collision:
        emit(
            "exterior_collision_missing",
            "ptc_role",
            "Add a classified exterior collision proxy.",
            root,
        )
    if not portals:
        emit(
            "portal_missing",
            "ptc_portal_id",
            "Declare at least one portal with explicit endpoints.",
            root,
        )
    for portal, endpoints in portals.items():
        for side in sorted(SIDES - doors.get(portal, set())):
            emit(
                "portal_door_missing",
                "ptc_portal_id",
                f"{portal} needs a door visual on the {side} side.",
                root,
            )
        for side, kind in itertools.product(sorted(SIDES), ("approach", "arrival")):
            if (side, kind) not in endpoints:
                emit(
                    "endpoint_missing",
                    "ptc_portal_id",
                    f"{portal} needs a {side} {kind} anchor.",
                    root,
                )
        for side in SIDES:
            if (
                (side, "approach") in endpoints
                and (side, "arrival") in endpoints
                and endpoints[side, "approach"] != endpoints[side, "arrival"]
            ):
                emit(
                    "portal_space_pair",
                    "ptc_space_id",
                    f"{portal} {side} anchors must share a space.",
                    root,
                )
    return issues


def run_report(scene, selected, operation):
    return {
        "sdk_version": ".".join(map(str, bl_info["version"])),
        "scope": operation,
        "inventory": inspect(scene, selected, selection_only=operation == "SELECTION"),
        "issues": [asdict(issue) for issue in validate(scene, selected)]
        if operation == "VALIDATE"
        else [],
        "checks": "structural only" if operation == "VALIDATE" else "inspection only",
    }


SEVERITIES = {"error": "ERROR", "warning": "ERROR", "info": "INFO"}
SEVERITY_FILTERS = {"error": "errors", "warning": "warnings", "info": "information"}
VALIDATION_SCOPE = (
    "Structural metadata only. Physical collision/clearance, navigation and runtime "
    "package approval are outside this report."
)
CORRECTIONS = {
    "root_missing": "Use Create Building Root and enter a unique definition ID.",
    "schema_missing": "Create Building Root sets the current schema on a new root.",
    "portal_missing": (
        "In Portal Authoring, use Assign Portal Door and Create or Assign Portal Endpoint. "
        "Use one portal ID for both sides."
    ),
    "classification_missing": (
        "Review the object. For a mesh use Assign Exterior, Assign Interior, or another Geometry "
        "control. For a workstation Empty use Create or Assign Anchor."
    ),
    "required": "Use Assign Semantic Identity for a missing component ID and classify its role.",
    "duplicate_building_id": "Use a unique definition ID when creating the building root.",
    "duplicate_id": "Use Assign Semantic Identity with Replace Conflicts, then update references.",
    "reserved_id": "Use Assign Semantic Identity. Keep exterior reserved for the outdoor space.",
    "endpoint_missing": (
        "Use Create or Assign Portal Endpoint with the listed portal ID, side, space and purpose."
    ),
    "duplicate_endpoint": "Review the duplicate in Portal Authoring and correct its association.",
    "duplicate_portal_door": "Review the duplicate and use Assign Portal Door to correct its ID.",
    "portal_door_missing": "Use Assign Portal Door for the indicated portal and side.",
    "support_missing": "Use Assign Walkable Support on an interior mesh with faces.",
    "exterior_collision_missing": (
        "Use Create Box Proxy from Bounds or Assign Collision Proxy with the exterior space."
    ),
    "visibility": "Use Assign Exterior, Assign Interior, Assign Shared or Assign Authoring Only.",
    "space_reference": "Create Interior Space if needed, then use Assign to Space.",
    "portal_association": "Use Assign Portal Door or Create or Assign Portal Endpoint.",
    "portal_visibility": "Use Assign Portal Door to set the side and presentation scope together.",
    "portal_space": "In Portal Authoring, use an interior space inside and exterior outside.",
    "anchor_role": "Use Create or Assign Anchor and choose the correct purpose.",
    "building_ownership": "Keep the definitions as separate hierarchies in the Outliner.",
}


def suggested_action(issue):
    if issue["field"] == "ptc_id" and issue["rule"] in {"required", "identifier"}:
        return "Use Assign Semantic Identity and enter a unique, stable component ID."
    if issue["field"] in {"ptc_building_id", "ptc_schema"} and issue["rule"] == "required":
        return CORRECTIONS["root_missing"]
    return CORRECTIONS.get(issue["rule"], issue["explanation"])


def format_validation_report(report):
    lines = [
        "PTC Building — Structural Validation",
        VALIDATION_SCOPE,
        f"{len(report['issues'])} findings",
    ]
    for issue in report["issues"]:
        lines.extend(
            (
                "",
                f"{issue['severity'].upper()} — {issue['rule']}",
                f"Object: {issue['object'] or 'Scene / building'}",
                f"Field: {issue['field'] or '—'}",
                f"Explanation: {issue['explanation']}",
                f"Suggested action: {suggested_action(issue)}",
            )
        )
    return "\n".join(lines)


class PTCBUILDING_PG_finding(bpy.types.PropertyGroup):
    severity: StringProperty()
    rule: StringProperty()
    object_name: StringProperty()


class PTCBUILDING_UL_findings(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        return [
            self.bitflag_filter_item if getattr(data, SEVERITY_FILTERS[item.severity]) else 0
            for item in getattr(data, propname)
        ], []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname):
        row = layout.row()
        row.label(text=item.severity.capitalize(), icon=SEVERITIES.get(item.severity, "INFO"))
        row.label(text=item.rule)
        row.label(text=item.object_name or "Scene / building")


class PTCBUILDING_OT_copy_report(bpy.types.Operator):
    bl_idname = "ptc_building.copy_report"
    bl_label = "Copy Report"
    bl_description = "Copy all findings as readable text, including findings hidden by filters"

    def execute(self, context):
        report = VALIDATION_REPORTS.get(context.scene.session_uid)
        if report is None:
            return {"CANCELLED"}
        context.window_manager.clipboard = format_validation_report(report)
        return {"FINISHED"}


class PTCBUILDING_OT_show_report(bpy.types.Operator):
    bl_idname = "ptc_building.show_report"
    bl_label = "Building Validation Report"

    findings: CollectionProperty(type=PTCBUILDING_PG_finding, options={"SKIP_SAVE"})
    active: IntProperty(options={"SKIP_SAVE"})
    refresh: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})
    errors: BoolProperty(name="Errors", default=True, options={"SKIP_SAVE"})
    warnings: BoolProperty(name="Warnings", default=True, options={"SKIP_SAVE"})
    information: BoolProperty(name="Information", default=True, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.scene is not None

    def invoke(self, context, event):
        if self.refresh:
            bpy.ops.ptc_building.inspect("EXEC_DEFAULT", operation="VALIDATE")
        report = VALIDATION_REPORTS.get(context.scene.session_uid)
        if report is None:
            return {"CANCELLED"}
        self.findings.clear()
        self.active = 0
        for issue in report["issues"]:
            item = self.findings.add()
            item.severity, item.rule, item.object_name = (
                issue["severity"],
                issue["rule"],
                issue["object"],
            )
        return context.window_manager.invoke_props_dialog(self, width=720, confirm_text="Close")

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        report = VALIDATION_REPORTS.get(context.scene.session_uid)
        if report is None:
            layout.label(text="Run Validate Building to generate a report.")
            return
        for line in textwrap.wrap(VALIDATION_SCOPE, width=78):
            layout.label(text=line)
        counts = {level: 0 for level in SEVERITIES}
        for item in self.findings:
            counts[item.severity] += 1
        filters = layout.row(align=True)
        filters.prop(self, "errors", text=f"Errors ({counts['error']})", toggle=True)
        filters.prop(self, "warnings", text=f"Warnings ({counts['warning']})", toggle=True)
        filters.prop(self, "information", text=f"Information ({counts['info']})", toggle=True)
        issues = report["issues"]
        if issues:
            layout.template_list(
                "PTCBUILDING_UL_findings", "", self, "findings", self, "active", rows=7
            )
            if 0 <= self.active < len(issues):
                issue = issues[self.active]
                if getattr(self, SEVERITY_FILTERS[issue["severity"]]):
                    box = layout.box()
                    for title, value in (
                        ("Severity", issue["severity"].capitalize()),
                        ("Rule", issue["rule"]),
                        ("Object", issue["object"] or "Scene / building"),
                        ("Field", issue["field"] or "—"),
                        ("Explanation", issue["explanation"]),
                        ("Suggested action", suggested_action(issue)),
                    ):
                        for line in textwrap.wrap(f"{title}: {value}", width=78):
                            box.label(text=line)
                    if issue["object"]:
                        box.operator(
                            PTCBUILDING_OT_select_issue.bl_idname, text="Select Object"
                        ).object_name = issue["object"]
        else:
            layout.label(text="No structural findings", icon="CHECKMARK")
        layout.operator(PTCBUILDING_OT_copy_report.bl_idname, icon="COPYDOWN")


class PTCBUILDING_OT_inspect(bpy.types.Operator):
    bl_idname = "ptc_building.inspect"
    bl_label = "Inspect PTC Building"

    operation: EnumProperty(
        items=[
            ("BUILDING", "Inspect Building", ""),
            ("SELECTION", "Inspect Selection", ""),
            ("VALIDATE", "Validate Building", ""),
        ]
    )

    def execute(self, context):
        global REPORT
        result = run_report(context.scene, context.active_object, self.operation)
        REPORT = (context.scene.session_uid, result)
        print(json.dumps(result, sort_keys=True))
        if self.operation == "VALIDATE":
            VALIDATION_REPORTS[context.scene.session_uid] = result
        else:
            self.report({"INFO"}, f"Inspected {len(result['inventory']['objects'])} objects")
        return {"FINISHED"}


class PTCBUILDING_OT_select_issue(bpy.types.Operator):
    bl_idname = "ptc_building.select_issue"
    bl_label = "Select Offending Object"

    object_name: StringProperty()

    def execute(self, context):
        obj = context.view_layer.objects.get(self.object_name)
        if obj is None:
            self.report({"WARNING"}, "Object is no longer in the active view layer.")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            self.report({"WARNING"}, "Switch to Object Mode to select the reported object.")
            return {"CANCELLED"}
        obj.select_set(True)
        if not obj.select_get():
            self.report({"WARNING"}, "Object is hidden or selection is disabled.")
            return {"CANCELLED"}
        for other in context.selected_objects:
            if other != obj:
                other.select_set(False)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


AUTHOR_ACTIONS = {
    "ROOT": "Create Building Root",
    "ADOPT": "Assign Selection to Building",
    "SPACE": "Create Interior Space",
    "IDENTITY": "Assign Semantic Identity",
    "MEMBERSHIP": "Assign to Space",
    "VISUAL": "Assign Visual Scope",
    "AUTHORING": "Assign Authoring Only",
    "SUPPORT": "Assign Walkable Support",
    "PROXY": "Assign Collision Proxy",
    "BOX": "Create Box Proxy from Bounds",
    "DOOR": "Assign Portal Door",
    "ENDPOINT": "Create or Assign Portal Endpoint",
    "ANCHOR": "Create or Assign Anchor",
}
PREVIEW_MODES = {
    "EXTERIOR": "Exterior",
    "INTERIOR": "Interior",
    "COLLISION": "Collision Proxies",
    "ANCHORS": "Portals and Anchors",
    "END": "End Preview",
}
PREVIEWS = {}


def choices(values):
    return [(value, value.replace("_", " ").title(), "") for value in sorted(values)]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def owner(obj):
    while obj is not None:
        if "ptc_building_id" in obj or "ptc_schema" in obj:
            return obj
        obj = obj.parent
    return None


def editable(obj, scene):
    return (
        obj.is_editable
        and obj.library is None
        and obj.override_library is None
        and tuple(obj.users_scene) == (scene,)
    )


def activate_object(context, obj):
    for previous in context.selected_objects:
        previous.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def make_object(context, name, tags, *, parent=None, mesh=None, position=None, heading=0):
    obj = bpy.data.objects.new(name, mesh)
    context.scene.collection.objects.link(obj)
    obj.parent = parent
    if mesh is None:
        obj.empty_display_type = "ARROWS"
        obj.empty_display_size = 0.25
    if position is not None:
        rotation = Matrix.Rotation(heading, 4, "Z")
        rotation.translation = position
        if parent is not None:
            obj.matrix_parent_inverse = parent.matrix_world.inverted()
        obj.matrix_basis = rotation
    for key, value in tags.items():
        obj[key] = value
    activate_object(context, obj)
    return obj


def check_id(value, objects, key, current=None):
    require(identifier(value) and value != "exterior", "Enter a valid, non-reserved semantic ID.")
    require(
        not any(obj != current and obj.get(key) == value for obj in objects),
        f"ID {value!r} is already used.",
    )


def adopt_selection(context, root):
    candidates = []
    context.view_layer.update()
    for obj in context.selected_objects:
        if obj == root or owner(obj) == root:
            continue
        require(
            obj.parent is None, f"Select the top-level parent of {obj.name} to keep its hierarchy."
        )
        subtree = [obj, *obj.children_recursive]
        require(
            all(owner(child) is None and editable(child, context.scene) for child in subtree),
            f"{obj.name} contains linked data or another building.",
        )
        require(
            not any(child.constraints for child in subtree),
            f"{obj.name} contains constrained objects. Review their parenting separately.",
        )
        candidates.append(
            (obj, root.matrix_world.inverted() @ obj.matrix_world @ obj.matrix_basis.inverted())
        )
    require(candidates, "Select at least one unassigned top-level object.")
    for obj, inverse in candidates:
        obj.parent = root
        obj.matrix_parent_inverse = inverse


def update_tags(obj, changes, *, replace=False):
    for key, value in changes.items():
        old = obj.get(key)
        if old is not None and old != value and not replace:
            raise ValueError(f"{obj.name}: {key} conflicts. Review and enable Replace Conflicts.")
    for key, value in changes.items():
        if value is None:
            if key in obj:
                del obj[key]
        else:
            obj[key] = value


def box_mesh(context, root, source, name):
    require(source.type == "MESH" and source.data.polygons, "Select a source mesh with faces.")
    context.view_layer.update()
    to_root = root.matrix_world.inverted() @ source.matrix_world
    corners = [to_root @ Vector(corner) for corner in source.bound_box]
    bounds = [(min(c[i] for c in corners), max(c[i] for c in corners)) for i in range(3)]
    require(
        all(
            math.isfinite(low) and math.isfinite(high) and high - low > 1e-6 for low, high in bounds
        ),
        "The selected mesh needs finite bounds with positive volume.",
    )
    vertices = list(itertools.product(*bounds))
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    return mesh


def author(context, settings):
    action = settings.action
    obj = context.active_object
    scene = context.scene
    identity = settings.identity.strip()
    if action == "ROOT":
        check_id(identity, scene.objects, "ptc_building_id")
        make_object(context, identity, {"ptc_schema": SCHEMA, "ptc_building_id": identity})
        return

    root = active_root(scene, obj)
    require(
        root is not None and root.type == "EMPTY" and editable(root, scene),
        "Select an editable building root or one of its components.",
    )
    context.view_layer.update()
    require(transform_valid(root.matrix_world), "Correct the building root transform first.")
    if action == "ADOPT":
        adopt_selection(context, root)
        return

    members = root.children_recursive
    create = action in {"SPACE", "BOX"} or (
        action in {"ANCHOR", "ENDPOINT"} and settings.create_new
    )
    if not create or action == "BOX":
        require(
            obj is not None and obj != root and owner(obj) == root and editable(obj, scene),
            "Select an editable component of this building. Adopt it first if needed.",
        )
    existing = None if create else obj
    identity = identity or (existing.get("ptc_id", "") if existing else "")
    check_id(identity, members, "ptc_id", existing)
    changes = {"ptc_id": identity}
    if action == "IDENTITY":
        update_tags(obj, changes, replace=settings.replace)
        return

    role_changes = []
    if action == "SPACE":
        role_changes = ["space"]
    if action == "AUTHORING":
        role_changes = ["authoring"]
        changes["ptc_visibility"] = "none"
    if action in {"VISUAL", "DOOR"}:
        role_changes = ["visual"]
        changes["ptc_visibility"] = settings.visibility
    if action == "SUPPORT":
        role_changes = ["support"]
    if action in {"PROXY", "BOX"}:
        role_changes = ["collision"]
        require(settings.mask, "Choose at least one collision query class.")
        changes.update(ptc_proxy_kind="box", ptc_collision_mask=json.dumps(sorted(settings.mask)))
    if action in {"ANCHOR", "ENDPOINT"}:
        purpose = settings.endpoint if action == "ENDPOINT" else settings.anchor
        role_changes = ["anchor"] + (["workstation"] if purpose == "workstation" else [])
        changes["ptc_anchor_role"] = purpose
    if action in {"DOOR", "ENDPOINT"}:
        portal = settings.portal.strip()
        require(identifier(portal), "Enter a stable portal ID shared by both sides and endpoints.")
        changes.update(ptc_portal_id=portal, ptc_side=settings.side)
        if action == "DOOR":
            role_changes.append("door")
            changes["ptc_visibility"] = "exterior" if settings.side == "outside" else "interior"
        slot_key = "ptc_anchor_role" if action == "ENDPOINT" else "ptc_visibility"
        require(
            not any(
                member != existing
                and member.get("ptc_portal_id") == portal
                and member.get("ptc_side") == settings.side
                and member.get(slot_key) == changes[slot_key]
                for member in members
            ),
            "This portal side already has that representation or endpoint.",
        )

    if action in {"MEMBERSHIP", "SUPPORT", "PROXY", "BOX", "DOOR", "ENDPOINT", "ANCHOR"} or (
        action == "VISUAL" and settings.visibility == "interior"
    ):
        space = settings.space.strip()
        spaces = [
            member
            for member in members
            if member.type == "EMPTY"
            and declared_roles(member) == {"space"}
            and member.get("ptc_id") == space
        ]
        require(space == "exterior" or len(spaces) == 1, "Enter exterior or an explicit space ID.")
        require(
            changes.get("ptc_visibility", existing.get("ptc_visibility") if existing else None)
            != "interior"
            or space != "exterior",
            "Interior visuals require an interior space.",
        )
        side = changes.get("ptc_side") or (existing.get("ptc_side") if existing else None)
        require(
            side not in SIDES or (side == "outside") == (space == "exterior"),
            "The selected space must match the portal side.",
        )
        if action == "SUPPORT":
            require(space != "exterior", "Choose the interior space for this walkable support.")
        changes["ptc_space_id"] = space

    if action in {"VISUAL", "AUTHORING", "SUPPORT", "PROXY", "DOOR"}:
        require(obj.type == "MESH", "Select a mesh for this operation.")
        if action in {"SUPPORT", "PROXY"}:
            require(obj.data.polygons, "Select a mesh with faces.")
    if action in {"ANCHOR", "ENDPOINT"} and not create:
        require(obj.type == "EMPTY", "Select an Empty to adopt as an anchor.")
    if create:
        mesh = box_mesh(context, root, obj, identity) if action == "BOX" else None
        position = context.scene.cursor.location if action in {"ANCHOR", "ENDPOINT"} else None
        if position is not None:
            require(
                math.isfinite(settings.heading) and all(math.isfinite(coord) for coord in position),
                "Choose a finite cursor location and heading.",
            )
        changes["ptc_roles"] = json.dumps(sorted(role_changes))
        make_object(
            context,
            identity,
            changes,
            parent=root,
            mesh=mesh,
            position=position,
            heading=settings.heading,
        )
        return

    if role_changes:
        old_roles = declared_roles(obj)
        roles = old_roles | set(role_changes)
        remove = set()
        if action == "AUTHORING":
            remove = old_roles - {"authoring"}
            for key in FIELDS - {"ptc_id", "ptc_role", "ptc_roles", "ptc_visibility"}:
                changes[key] = None
        elif "authoring" in old_roles:
            remove.add("authoring")
        if "anchor" in role_changes and changes["ptc_anchor_role"] != "workstation":
            remove |= old_roles & {"workstation"}
        if action == "ANCHOR" and obj.get("ptc_portal_id"):
            changes.update(ptc_portal_id=None, ptc_side=None)
        require(
            not remove or settings.replace, "Roles conflict. Review and enable Replace Conflicts."
        )
        roles -= remove
        require(
            "space" not in roles or roles == {"space"}, "A space Empty cannot also be an anchor."
        )
        if obj.get("ptc_role") and obj["ptc_role"] not in roles:
            changes["ptc_role"] = None
        if roles != old_roles or ("ptc_roles" not in obj and len(roles) > 1):
            changes["ptc_roles"] = json.dumps(sorted(roles))
        require(
            "door" not in roles
            or changes.get("ptc_visibility", obj.get("ptc_visibility"))
            == {"inside": "interior", "outside": "exterior"}.get(
                changes.get("ptc_side", obj.get("ptc_side"))
            ),
            "Change a door's side and scope together through Portal Authoring.",
        )
        # Additive role changes are safe; individual field replacements still require consent.
        roles_json = changes.pop("ptc_roles", None)
        update_tags(obj, changes, replace=settings.replace)
        if roles_json is not None:
            obj["ptc_roles"] = roles_json
    else:
        update_tags(obj, changes, replace=settings.replace)


def declared_roles(obj):
    return set(component_metadata(properties(obj), lambda *args: None)["ptc_roles"])


class PTCBUILDING_OT_author(bpy.types.Operator):
    bl_idname = "ptc_building.author"
    bl_label = "PTC Building Authoring"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(items=[(key, label, "") for key, label in AUTHOR_ACTIONS.items()])
    identity: StringProperty(name="Semantic ID", maxlen=81)
    space: StringProperty(name="Space ID", default="exterior", maxlen=81)
    visibility: EnumProperty(name="Scope", items=choices(VISIBILITY - {"none"}))
    mask: EnumProperty(
        name="Query Classes",
        items=choices(MASK),
        options={"ENUM_FLAG"},
        default={"pedestrian", "vehicle"},
    )
    portal: StringProperty(name="Portal ID", maxlen=81)
    side: EnumProperty(name="Side", items=choices(SIDES))
    endpoint: EnumProperty(name="Endpoint", items=choices({"approach", "arrival"}))
    anchor: EnumProperty(name="Purpose", items=choices(ANCHORS - {"approach", "arrival"}))
    create_new: BoolProperty(name="Create at 3D Cursor", default=True)
    heading: FloatProperty(name="World Heading", subtype="ANGLE")
    replace: BoolProperty(
        name="Replace Conflicts", description="Allow explicit changes to existing semantic fields"
    )

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def invoke(self, context, _event):
        if self.action == "ADOPT":
            return context.window_manager.invoke_confirm(self, _event)
        obj = context.active_object
        if obj and self.action not in {"ROOT", "SPACE", "BOX"}:
            self.space = obj.get("ptc_space_id", "exterior")
        return context.window_manager.invoke_props_dialog(
            self, title=AUTHOR_ACTIONS[self.action], width=430
        )

    def draw(self, context):
        layout = self.layout
        if self.action in {"ANCHOR", "ENDPOINT"}:
            layout.prop(self, "create_new")
            if self.create_new:
                layout.prop(self, "heading")
        layout.prop(
            self,
            "identity",
            text="Building Definition ID"
            if self.action == "ROOT"
            else "Semantic ID (blank keeps existing)",
        )
        if self.action in {
            "MEMBERSHIP",
            "VISUAL",
            "SUPPORT",
            "PROXY",
            "BOX",
            "DOOR",
            "ENDPOINT",
            "ANCHOR",
        }:
            layout.prop(self, "space")
        if self.action in {"BOX", "PROXY"}:
            layout.prop(self, "mask")
            layout.label(text="Collision proposal, pending physical review.", icon="INFO")
        if self.action in {"DOOR", "ENDPOINT"}:
            layout.prop(self, "portal")
            layout.prop(self, "side")
        if self.action == "ENDPOINT":
            layout.prop(self, "endpoint")
        if self.action == "ANCHOR":
            layout.prop(self, "anchor")
        if self.action not in {"ROOT", "SPACE", "BOX"}:
            layout.prop(self, "replace")

    def execute(self, context):
        restore_previews()
        try:
            author(context, self)
        except (RuntimeError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def restore_previews(*_args):
    for view_layer, states, active in PREVIEWS.values():
        try:
            for obj, hidden, selected in states:
                try:
                    if view_layer.objects.get(obj.name) == obj:
                        obj.hide_set(hidden, view_layer=view_layer)
                        obj.select_set(selected, view_layer=view_layer)
                except (ReferenceError, RuntimeError):
                    continue
            view_layer.objects.active = active
        except (ReferenceError, RuntimeError):
            pass
    PREVIEWS.clear()


class PTCBUILDING_OT_preview(bpy.types.Operator):
    bl_idname = "ptc_building.preview"
    bl_label = "Building Viewport Preview"

    mode: EnumProperty(items=[(key, label, "") for key, label in PREVIEW_MODES.items()])

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        restore_previews()
        if self.mode == "END":
            return {"FINISHED"}
        root = active_root(context.scene, context.active_object)
        if root is None:
            self.report({"ERROR"}, "Select the building to preview.")
            return {"CANCELLED"}
        view = context.view_layer
        states = [
            (obj, obj.hide_get(view_layer=view), obj.select_get(view_layer=view))
            for obj in view.objects
        ]
        PREVIEWS[view.as_pointer()] = (view, states, view.objects.active)
        try:
            for obj in root.children_recursive:
                if obj.name not in view.objects:
                    continue
                roles = declared_roles(obj)
                if self.mode == "COLLISION":
                    visible = "collision" in roles
                elif self.mode == "ANCHORS":
                    visible = "anchor" in roles or "door" in roles
                else:
                    visible = "visual" in roles and obj.get("ptc_visibility") in {
                        "shared",
                        self.mode.lower(),
                    }
                obj.hide_set(not visible, view_layer=view)
        except (RuntimeError, ValueError) as exc:
            restore_previews()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def authoring_controls(layout):
    for label, actions in (
        ("Building Definition", ("ROOT", "ADOPT", "SPACE", "IDENTITY", "MEMBERSHIP")),
        ("Geometry", ("VISUAL", "AUTHORING", "SUPPORT", "PROXY", "BOX")),
        ("Portal Authoring and Anchors", ("DOOR", "ENDPOINT", "ANCHOR")),
    ):
        panel = layout.box()
        panel.label(text=label)
        for action in actions:
            if action == "VISUAL":
                column = panel.column(align=True)
                for scope in ("exterior", "interior", "shared"):
                    op = column.operator(
                        PTCBUILDING_OT_author.bl_idname, text=f"Assign {scope.title()}"
                    )
                    op.action = action
                    op.visibility = scope
            else:
                panel.operator(
                    PTCBUILDING_OT_author.bl_idname, text=AUTHOR_ACTIONS[action]
                ).action = action
    panel = layout.box()
    panel.label(text="Viewport Preview")
    for mode, label in PREVIEW_MODES.items():
        panel.operator(PTCBUILDING_OT_preview.bl_idname, text=label).mode = mode


class PTCBUILDING_PT_sidebar(bpy.types.Panel):
    bl_idname = "PTCBUILDING_PT_sidebar"
    bl_label = "PTC Building"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Building"

    @classmethod
    def poll(cls, context):
        lifecycle = globals().get("embedded_lifecycle")
        return context.scene is not None and (lifecycle is None or lifecycle.applies(context))

    def draw(self, context):
        layout = self.layout
        lifecycle = globals().get("embedded_lifecycle")
        if lifecycle is not None:
            lifecycle.draw_info(layout)
        else:
            layout.label(text=f"SDK {'.'.join(map(str, bl_info['version']))}")
        obj = context.active_object
        root = active_root(context.scene, obj)
        layout.label(text=root.name if root else "No building root")
        if root:
            layout.label(text=f"Building  {root.get('ptc_building_id', 'Unassigned')}")
            layout.label(text=f"Schema  {root.get('ptc_schema', 'Unassigned')}")
        if obj:
            box = layout.box()
            box.label(text=obj.name)
            for label, key in (
                ("Identity", "ptc_id"),
                ("Roles", "ptc_roles"),
                ("Visibility", "ptc_visibility"),
                ("Space", "ptc_space_id"),
                ("Portal", "ptc_portal_id"),
                ("Side", "ptc_side"),
                ("Anchor", "ptc_anchor_role"),
            ):
                fallback = obj.get("ptc_role", "Unassigned") if key == "ptc_roles" else "Unassigned"
                box.label(text=f"{label}  {obj.get(key, fallback)}")
            if obj.get("ptc_anchor_role"):
                heading = math.degrees(obj.matrix_world.to_quaternion().to_euler().z)
                box.label(text=f"World heading  {heading:.1f}°")
            for suggestion in suggestions(obj.name, obj.type):
                box.label(text=f"Suggestion: {suggestion}")
        for operation, label in (
            ("BUILDING", "Inspect Building"),
            ("SELECTION", "Inspect Selection"),
        ):
            layout.operator(PTCBUILDING_OT_inspect.bl_idname, text=label).operation = operation
        layout.operator(
            PTCBUILDING_OT_show_report.bl_idname, text="Validate Building"
        ).refresh = True
        validation = VALIDATION_REPORTS.get(context.scene.session_uid)
        if validation is None:
            layout.label(text="Validation pending")
        else:
            layout.label(text=f"Last validation: {len(validation['issues'])} structural findings")
            layout.operator(
                PTCBUILDING_OT_show_report.bl_idname, text="Show Last Report"
            ).refresh = False

        authoring_controls(layout)


CLASSES = (
    PTCBUILDING_PG_finding,
    PTCBUILDING_UL_findings,
    PTCBUILDING_OT_copy_report,
    PTCBUILDING_OT_show_report,
    PTCBUILDING_OT_inspect,
    PTCBUILDING_OT_select_issue,
    PTCBUILDING_OT_author,
    PTCBUILDING_OT_preview,
    PTCBUILDING_PT_sidebar,
)


def preview_handlers():
    return (
        bpy.app.handlers.load_pre,
        bpy.app.handlers.undo_pre,
        bpy.app.handlers.redo_pre,
        bpy.app.handlers.save_pre,
    )


def register():
    for handlers in preview_handlers():
        if restore_previews not in handlers:
            handlers.append(restore_previews)
    for cls in CLASSES:
        if not cls.is_registered:
            bpy.utils.register_class(cls)


def unregister():
    global REPORT
    REPORT = None
    VALIDATION_REPORTS.clear()
    restore_previews()
    for handlers in preview_handlers():
        if restore_previews in handlers:
            handlers.remove(restore_previews)
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)


if "embedded_lifecycle" not in globals() and __name__ == "__main__":
    register()

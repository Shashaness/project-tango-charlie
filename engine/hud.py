"""Read-only flight instruments drawn in framebuffer pixels with core OpenGL."""

import math
from textwrap import wrap

import numpy as np
from OpenGL import GL

from engine.mesh import Mesh
from game.atmospheric_physics import PARAMETERS
from game.defensive_avionics import ThreatState
from game.flight_instruments import attitude_angles, heading_degrees, normal_g_load, vertical_speed
from game.flight_state import Environment, FlightStatus, VehicleMode
from game.missile_fire_control import LockState
from game.missile_seeker import SeekerType

MIN_MARKER_SPEED = 0.05
HUD_COLOR = (0.3, 1.0, 0.55)
PROCEDURAL_COLOR = (1.0, 0.55, 0.1)
VELOCITY_COLOR = (1.0, 0.8, 0.2)
# Tiny 3x5 debug font: only instrumentation labels, numbers and punctuation.
FONT = dict(
    zip(
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ.% -",
        (
            "111/101/101/101/111",
            "010/110/010/010/111",
            "111/001/111/100/111",
            "111/001/111/001/111",
            "101/101/111/001/001",
            "111/100/111/001/111",
            "111/100/111/101/111",
            "111/001/010/010/010",
            "111/101/111/101/111",
            "111/101/111/001/111",
            "010/101/111/101/101",
            "110/101/110/101/110",
            "111/100/100/100/111",
            "110/101/101/101/110",
            "111/100/110/100/111",
            "111/100/110/100/100",
            "111/100/101/101/111",
            "101/101/111/101/101",
            "111/010/010/010/111",
            "001/001/001/101/111",
            "101/101/110/101/101",
            "100/100/100/100/111",
            "101/111/111/101/101",
            "101/111/111/111/101",
            "111/101/101/101/111",
            "111/101/111/100/100",
            "111/101/101/111/001",
            "110/101/110/101/101",
            "111/100/111/001/111",
            "111/010/010/010/010",
            "101/101/101/101/111",
            "101/101/101/101/010",
            "101/101/111/111/101",
            "101/101/010/101/101",
            "101/101/010/010/010",
            "111/001/010/100/111",
            "000/000/000/000/010",
            "101/001/010/100/101",
            "000/000/000/000/000",
            "000/000/111/000/000",
        ),
    )
)

FONT["—"] = "000/000/1111/000/000"
FONT["_"] = "000/000/000/000/111"
FONT["/"] = "001/001/010/100/100"
FONT["+"] = "000/010/111/010/000"
FONT[":"] = "000/010/000/010/000"
FONT[">"] = "100/010/001/010/100"
FONT["°"] = "110/110/000/000/000"


def compass_ticks(heading, half_span=50):
    """Unwrapped offsets keep the tape continuous through geographic north.

    Args:
        heading: Compass heading in degrees clockwise from north.
        half_span: Visible compass half-span in degrees.

    Yields:
        (offset degrees, tick label) pairs across the visible compass span.
    """
    cardinals = {0: "N", 90: "E", 180: "S", 270: "W"}
    for angle in range(
        math.ceil((heading - half_span) / 10) * 10,
        math.floor((heading + half_span) / 10) * 10 + 1,
        10,
    ):
        normalized = angle % 360
        label = cardinals.get(normalized, f"{normalized:03d}") if angle % 30 == 0 else None
        yield angle - heading, label


def project_direction(direction, camera, width, height):
    """Project a direction at infinity and compute edge cues.

    Translation is intentionally excluded: this indicates velocity direction,
    not an arbitrary finite point ahead of the vehicle. Rear/offscreen travel
    is represented by a perimeter chevron, never a false on-screen circle.

    Args:
        direction: World-space direction vector to project.
        camera: Observational camera supplying view/projection matrices.
        width: Viewport width in pixels.
        height: Viewport height in pixels.

    Returns:
        ((pixel X, pixel Y), edge flag), or None for invalid/degenerate direction.
    """
    direction = np.asarray(direction, dtype=float)
    if direction.shape != (3,) or not np.isfinite(direction).all():
        return None
    length = np.linalg.norm(direction)
    if not math.isfinite(length) or length < MIN_MARKER_SPEED or width <= 0 or height <= 0:
        return None
    clip = (
        camera.projection_matrix() @ camera.view_matrix() @ np.array((*(direction / length), 0.0))
    )
    if not np.isfinite(clip).all():
        return None
    front = clip[3] > 1e-6
    ndc = clip[:2] / clip[3] if front else clip[:2]
    margin_x, margin_y = min(24 / width, 0.4), min(24 / height, 0.4)
    limits = np.array((1 - margin_x, 1 - margin_y))
    edge = not front or np.any(np.abs(ndc) > limits)
    if edge:
        if np.linalg.norm(ndc) < 1e-8:
            ndc = np.array((0.0, -1.0))
        ndc = ndc / max(np.abs(ndc) / limits)
    return ((ndc[0] + 1) * width / 2, (ndc[1] + 1) * height / 2), edge


def project_position(position, camera, width, height):
    """Project a finite world point into HUD pixels.

    Args:
        position: XYZ position in meters.
        camera: Observational camera supplying view/projection matrices.
        width: Viewport width in pixels.
        height: Viewport height in pixels.

    Returns:
        ((pixel X, pixel Y), edge flag), or None when projection is undefined.
    """
    point = np.asarray(position, dtype=float)
    if point.shape != (3,) or not np.isfinite(point).all() or width <= 0 or height <= 0:
        return None
    direction = point - camera.position
    clip = camera.projection_matrix() @ camera.view_matrix() @ np.array((*point, 1.0))
    if not np.isfinite(clip).all():
        return None
    if clip[3] <= camera.near or np.any(np.abs(clip[:2] / max(clip[3], 1e-8)) > 1):
        return project_direction(direction, camera, width, height)
    ndc = clip[:2] / clip[3]
    return ((ndc[0] + 1) * width / 2, (ndc[1] + 1) * height / 2), False


def instrument_groups(vehicle, fcc=None, debug=False):
    """Build observational instrument groups and optional force diagnostics.

    Args:
        vehicle: Vehicle whose pose, motion, and configuration provide simulation state.
        fcc: Flight control computer supplying bounded commands and assist state.
        debug: Whether detailed diagnostic instrumentation is included.

    Returns:
        Dictionary of named groups containing ordered display-label lists.
    """
    atmospheric = vehicle.flight_state.environment is Environment.ATMOSPHERE
    aero = vehicle.aerodynamics
    speed = aero.airspeed if atmospheric else vehicle.speed
    heading = heading_degrees(vehicle)
    heading_text = "---" if heading is None else f"{int(round(heading)) % 360:03d}"
    left = [
        f"SPD {speed:.1f} M/S",
        f"ALT {vehicle.position[1]:.1f} M",
        f"VSI {vertical_speed(vehicle):+.1f} M/S",
        f"HDG {heading_text}",
        f"G {normal_g_load(vehicle):+.1f}",
        f"AOA {math.degrees(aero.alpha):+.1f} DEG" if atmospheric else "AOA ---",
        f"BETA {math.degrees(aero.beta):+.1f} DEG" if atmospheric else "BETA ---",
    ]
    right = [
        f"THR {vehicle.engine_throttle * 100:.0f}%",
        f"VEC {vehicle.thrust_vector * 100:.0f}%"
        if vehicle.flight_state.mode is VehicleMode.VTOL
        else "VEC ---",
        f"MODE {vehicle.flight_state.mode.name}",
        f"ENV {vehicle.flight_state.environment.name}",
        "SAS ON" if fcc is None or fcc.stability_assist_enabled else "SAS OFF",
        "HOV ON" if fcc is not None and fcc.hover_assist_enabled else "HOV OFF",
    ]
    designation = getattr(vehicle, "unit_designation", None)
    if designation is not None:
        right.append(f"UNIT {designation}")
    transformation = getattr(vehicle, "transformation", None)
    if transformation is not None and transformation.active:
        right[2] = f"MODE {transformation.source.name} > {transformation.target.name}"
        right.append(f"XFORM {transformation.progress * 100:.0f}%")
    battledroid = vehicle.flight_state.mode is VehicleMode.BATTLEDROID
    vtol = vehicle.flight_state.mode is VehicleMode.VTOL
    if vtol:
        ground = vehicle.ground_contact
        label = (
            "CRASHED"
            if vehicle.flight_state.status is FlightStatus.CRASHED
            else "LANDED"
            if vehicle.is_grounded
            else "LANDING"
            if atmospheric and ground.landing_approach
            else "AIRBORNE"
        )
        right.append(label)
    if battledroid:
        right.append("GROUND" if vehicle.is_grounded else "AIRBORNE")
        if vehicle.is_grounded:
            left.append(f"WALK {np.linalg.norm(vehicle.velocity[[0, 2]]):.1f} M/S")
    warnings = []
    airfield = []
    if atmospheric and vehicle.flight_state.mode is VehicleMode.FIGHTER:
        from game.airfield_operations import FlapState, GearState

        ops = vehicle.airfield
        gear = (
            "DOWN"
            if ops.gear is GearState.DEPLOYED
            else "UP"
            if ops.gear is GearState.RETRACTED
            else "TRANSIT"
        )
        airfield.extend(
            [
                f"GEAR {gear}",
                f"FLAPS {'DOWN' if ops.flaps is FlapState.DEPLOYED else 'UP'}",
                "GROUNDED" if vehicle.flight_state.status is FlightStatus.GROUNDED else "AIRBORNE",
            ]
        )
        if ops.brakes_active:
            airfield.append("BRAKES ACTIVE")
        if (
            not vehicle.is_grounded
            and vehicle.velocity[1] < 0
            and vehicle.position[1] < ops.parameters.configuration_warning_height
            and ops.gear is not GearState.DEPLOYED
        ):
            warnings.append("GEAR NOT DOWN")
        if ops.flaps is FlapState.DEPLOYED and vehicle.speed > ops.parameters.flap_warning_speed:
            warnings.append("FLAPS SPEED")
    if atmospheric and vehicle.flight_state.mode is VehicleMode.FIGHTER:
        alpha = abs(math.degrees(aero.alpha))
        if alpha >= PARAMETERS.stall_angle_deg:
            warnings.append("STALL")
        elif alpha >= PARAMETERS.stall_angle_deg * PARAMETERS.high_aoa_warning_fraction:
            warnings.append("HIGH AOA")
    if (battledroid or vtol) and vehicle.ground_contact.hard_landing_time > 0:
        warnings.append("HARD LANDING")
    if vehicle.flight_state.status is FlightStatus.CRASHED:
        reset = (
            "F2 RESET"
            if vehicle.flight_state.mode in (VehicleMode.VTOL, VehicleMode.BATTLEDROID)
            else "R RESET / F4 RUNWAY"
        )
        warnings.append(vehicle.flight_state.status.name + " - " + reset)
    if fcc is not None and fcc.hover_assist_enabled and not fcc.hover_correction_active:
        warnings.append("HOV PILOT / LIMITED")
    detail = []
    if debug:
        detail = [
            f"CL {aero.lift_coefficient:.2f}",
            f"CD {aero.drag_coefficient:.2f}",
            f"LIFT {np.linalg.norm(aero.lift_force) / 1000:.1f} KN",
            f"DRAG {np.linalg.norm(aero.drag_force) / 1000:.1f} KN",
            f"THRUST {np.linalg.norm(aero.thrust_force) / 1000:.1f} KN",
            f"PILOT THR {vehicle.throttle * 100:.0f}%",
        ]
        if battledroid:
            g = vehicle.ground_contact
            detail = [
                f"GROUNDED {int(vehicle.is_grounded)} DEPTH {g.depth:.3f} M",
                f"VSI {vehicle.velocity[1]:+.2f}"
                f" HSPD {np.linalg.norm(vehicle.velocity[[0, 2]]):.2f}",
                f"NORMAL {g.normal[0]:.1f} {g.normal[1]:.1f} {g.normal[2]:.1f}",
                f"FRICTION {np.linalg.norm(g.friction_force) / 1000:.1f} KN",
                f"THRUSTER {np.linalg.norm(aero.thrust_force + aero.maneuver_force) / 1000:.1f} KN",
                f"WANT {g.desired_velocity[0]:+.1f} {g.desired_velocity[2]:+.1f}",
                f"ACTUAL {vehicle.velocity[0]:+.1f} {vehicle.velocity[2]:+.1f}",
            ]
        if vtol and atmospheric:
            g = vehicle.ground_contact
            detail.extend(
                (
                    f"FOOT L {g.left_foot_height:.3f} R {g.right_foot_height:.3f}",
                    f"CLR {g.clearance:.3f} DEPTH {g.depth:.3f}",
                    f"SUPPORT {np.linalg.norm(g.reaction_force) / 1000:.1f} KN",
                    f"FRICTION {np.linalg.norm(g.friction_force) / 1000:.1f} KN",
                )
            )
        animator = getattr(vehicle, "locomotion", None)
        if battledroid and animator is not None:
            animation = getattr(vehicle, "animation", None)
            if animation is not None:
                detail.append(f"STATE {animation.state} IMPACT {animation.severity:.2f}")
            detail.extend(
                (
                    f"LOC {animator.state}",
                    f"FWD {animator.forward_speed:+.1f} LAT {animator.lateral_speed:+.1f}",
                    f"GAIT {animator.gait_phase:.2f} CAD {animator.cadence:.2f}",
                    f"ANIM {animator.blend:.2f}",
                )
            )
    if getattr(vehicle, "animation_debug", False) and transformation is not None:
        right.append(getattr(transformation, "diagnostics", "Legacy Python pose authority").upper())
        for error in getattr(transformation, "errors", []):
            right.append("ANIM ERROR " + error.upper())
    return dict(left=left, right=right, warnings=warnings, debug=detail, airfield=airfield)


def instrument_labels(vehicle, fcc=None, debug=False):
    """Flatten the instrument groups into display labels.

    Args:
        vehicle: Vehicle whose pose, motion, and configuration provide simulation state.
        fcc: Flight control computer supplying bounded commands and assist state.
        debug: Whether detailed diagnostic instrumentation is included.

    Returns:
        Ordered list of instrument label strings.
    """
    return [label for group in instrument_groups(vehicle, fcc, debug).values() for label in group]


class HUD:
    """Build and render observational cockpit symbology from vehicle and combat state."""

    def __init__(self):
        """Initialize empty HUD resource handles and default framebuffer dimensions."""
        self.width, self.height = 1280, 720
        self.terrain_debug = None
        self.geographic_mapped = False
        self.mesh = None

    def initialize(self):
        self.mesh = Mesh([(0, 0, 0, *HUD_COLOR)] * 3)

    def resize(self, width, height):
        self.width, self.height = width, height

    def geometry(self, vehicle, camera, fcc=None, debug=False, combat=None):
        """Build HUD line and triangle vertices in screen coordinates.

        Args:
            vehicle: Vehicle whose pose, motion, and configuration provide simulation state.
            camera: Observational camera supplying view/projection matrices.
            fcc: Flight control computer supplying bounded commands and assist state.
            debug: Whether detailed diagnostic instrumentation is included.
            combat: Optional combat state supplying targets, tracks, and weapon telemetry.

        Returns:
            NumPy vertex array for the current HUD frame.
        """
        vertices = []

        def triangle(a, b, c, color):
            vertices.extend(((*point, 0, *color) for point in (a, b, c)))

        def line(a, b, color=HUD_COLOR, thickness=1.5):
            """Append two screen-space triangles representing a line of pixel thickness.

            Args:
                a: Start framebuffer pixel coordinate.
                b: End framebuffer pixel coordinate.
                color: RGB display color.
                thickness: Line thickness in pixels.
            """
            a, b = np.array(a, dtype=float), np.array(b, dtype=float)
            delta = b - a
            normal = (
                np.array((-delta[1], delta[0])) / max(np.linalg.norm(delta), 1e-8) * thickness / 2
            )
            triangle(a + normal, a - normal, b - normal, color)
            triangle(a + normal, b - normal, b + normal, color)

        def cross(x, y, size=12):
            """Append a segmented cross marker around a framebuffer pixel position.

            Args:
                x: Horizontal framebuffer coordinate in pixels.
                y: Vertical framebuffer coordinate in pixels.
                size: Marker arm extent in pixels.
            """
            for a, b in (
                ((x - size, y), (x - 4, y)),
                ((x + 4, y), (x + size, y)),
                ((x, y - size), (x, y - 4)),
                ((x, y + 4), (x, y + size)),
            ):
                line(a, b)

        cross(self.width / 2, self.height / 2)
        marker = project_direction(vehicle.velocity, camera, self.width, self.height)
        if marker is not None:
            (x, y), edge = marker
            if edge:
                radial = np.array((x - self.width / 2, y - self.height / 2))
                radial /= np.linalg.norm(radial)
                side = np.array((-radial[1], radial[0]))
                tip = np.array((x, y))
                line(tip - radial * 10 + side * 5, tip, VELOCITY_COLOR)
                line(tip, tip - radial * 10 - side * 5, VELOCITY_COLOR)
            else:
                for index in range(24):
                    a, b = index * math.tau / 24, (index + 1) * math.tau / 24
                    line(
                        (x + 8 * math.cos(a), y + 8 * math.sin(a)),
                        (x + 8 * math.cos(b), y + 8 * math.sin(b)),
                        VELOCITY_COLOR,
                    )
                line((x - 14, y), (x - 8, y), VELOCITY_COLOR)
                line((x + 8, y), (x + 14, y), VELOCITY_COLOR)
        # Chase looks down at the craft: an extra small cue shows true nose bearing.
        if camera.mode == "CHASE":
            heading = project_direction(vehicle.forward, camera, self.width, self.height)
            if heading is not None and not heading[1]:
                (x, y), _ = heading
                line((x - 5, y - 4), (x, y + 3))
                line((x, y + 3), (x + 5, y - 4))
        scale = min(3.0, self.width / 420, self.height / 260)

        def text(label, x, top, color=HUD_COLOR):
            """Append tiny bitmap-font glyph triangles to the HUD vertex buffer.

            Args:
                label: HUD label string.
                x: Horizontal framebuffer coordinate in pixels.
                top: Glyph top coordinate in framebuffer pixels.
                color: RGB glyph color.
            """
            for column, character in enumerate(label):
                for iy, bits in enumerate(FONT[character].split("/")):
                    for ix, bit in enumerate(bits):
                        if bit == "1":
                            px, py = x + (column * 4 + ix) * scale, top - (iy + 1) * scale
                            triangle((px, py), (px + scale, py), (px + scale, py + scale), color)
                            triangle((px, py), (px + scale, py + scale), (px, py + scale), color)

        groups = instrument_groups(vehicle, fcc, debug)
        heading = heading_degrees(vehicle)
        center = self.width / 2
        tape_width = min(self.width * 0.30, 100 * scale)
        tape_y = self.height - 13 * scale
        # Direct orientation sampling needs no additional lag/smoothing state.
        if heading is not None:
            label = f"{int(math.floor(heading + 0.5)) % 360:03d}°"
            text(label, center - len(label) * 2 * scale, self.height - 12)
            for offset, label in compass_ticks(heading):
                x = center + offset * tape_width / 100
                line((x, tape_y), (x, tape_y + (3 if label else 1.5) * scale))
                if (
                    label is not None
                    and abs(offset) + len(label) * 2 * scale * 100 / tape_width <= 50
                ):
                    text(label, x - len(label) * 2 * scale, tape_y - 2 * scale)
        else:
            text("---°", center - 8 * scale, self.height - 12)
        line((center - 2 * scale, tape_y + 5 * scale), (center, tape_y + 3 * scale))
        line((center + 2 * scale, tape_y + 5 * scale), (center, tape_y + 3 * scale))
        geographic = vehicle.geographic_position
        if geographic is not None:
            color = HUD_COLOR if self.geographic_mapped else PROCEDURAL_COLOR
            for row, label in enumerate(
                (f"LAT {geographic.latitude:.4f}", f"LON {geographic.longitude:.4f}")
            ):
                text(
                    label,
                    (self.width - len(label) * 4 * scale) / 2,
                    self.height - (24 + row * 8) * scale,
                    color,
                )
        if debug and self.terrain_debug is not None:
            t = self.terrain_debug
            groups["debug"].extend(
                [
                    f"TERRAIN LOD {t['lod']} PATCH {t['patches']}",
                    f"TRI {t['triangles']} AGL {t['agl']:.0f}"
                    f"{' EST' if t.get('agl_estimated') else ''}"
                    f" TILES {t['tiles']}",
                ]
            )
            if "latitude" in t:
                groups["debug"].extend(
                    [
                        f"GEO {t['latitude']:.4f} {t['longitude']:.4f} {t['tile']}",
                        f"SRC {t['source']} CPU {t['cpu_cached']}"
                        f" GPU {t['cached']} Q {t['pending']}",
                        "LOD "
                        + " ".join(
                            f"{level}:{count}"
                            for level, count in sorted(t["lod_distribution"].items())
                        ),
                        f"CACHE CPU {t['cpu_bytes'] / 1048576:.1f}M"
                        f" GPU {t['gpu_bytes'] / 1048576:.1f}M WARN {t['warnings']}",
                    ]
                )
        for row, label in enumerate(groups["left"]):
            text(label, 12, self.height - 12 - row * 8 * scale)
        for row, label in enumerate(groups["right"]):
            text(
                label, self.width - 12 - len(label) * 4 * scale, self.height - 12 - row * 8 * scale
            )
        for row, label in enumerate(groups["airfield"]):
            text(
                label,
                self.width - 12 - len(label) * 4 * scale,
                12 + (len(groups["airfield"]) + 3 - row) * 8 * scale,
            )
        for row, label in enumerate(groups["warnings"]):
            text(
                label,
                (self.width - len(label) * 4 * scale) / 2,
                self.height * 0.78 - row * 8 * scale,
                VELOCITY_COLOR,
            )
        for row, label in enumerate(groups["debug"]):
            debug_x = (
                self.width * 0.25 if vehicle.flight_state.mode is VehicleMode.BATTLEDROID else 12
            )
            text(label, debug_x, (len(groups["debug"]) - row) * 8 * scale + 12)

        if combat is not None:
            radar = combat.radar
            track = radar.track
            target = radar.current_target
            target_color = (0.2, 0.85, 1.0)
            lead_color = (1.0, 0.35, 1.0)
            manager = radar.target_manager
            missile_control = combat.missile_fire_control
            locked = missile_control.lock_state is LockState.LOCKED
            if locked:
                target_color = (1.0, 0.7, 0.15)

            def edge_cue(point, color):
                """Append a directional chevron at the projected framebuffer edge.

                Args:
                    point: Framebuffer pixel coordinate of the edge marker.
                    color: RGB display color.
                """
                tip = np.array(point)
                radial = tip - np.array((self.width / 2, self.height / 2))
                length = np.linalg.norm(radial)
                if length < 1e-8:
                    return
                radial /= length
                side = np.array((-radial[1], radial[0]))
                line(tip - radial * 12 + side * 6, tip, color, 2)
                line(tip, tip - radial * 12 - side * 6, color, 2)

            if target is not None and target.alive:
                projected = project_position(target.position, camera, self.width, self.height)
                if projected is not None:
                    (x, y), edge = projected
                    if edge:
                        edge_cue((x, y), target_color)
                    else:
                        size = 16
                        if locked:
                            points = ((x, y + size), (x + size, y), (x, y - size), (x - size, y))
                            for index in range(4):
                                line(points[index], points[(index + 1) % 4], target_color, 2)
                        for a, b in (
                            ((x - size, y - size), (x + size, y - size)),
                            ((x + size, y - size), (x + size, y + size)),
                            ((x + size, y + size), (x - size, y + size)),
                            ((x - size, y + size), (x - size, y - size)),
                        ):
                            line(a, b, target_color)
            if radar.solution is not None:
                lead = project_direction(
                    radar.solution.required_direction, camera, self.width, self.height
                )
                if lead is not None:
                    (x, y), edge = lead
                    if edge:
                        edge_cue((x, y), lead_color)
                    else:
                        diamond = ((x, y + 10), (x + 10, y), (x, y - 10), (x - 10, y))
                        for index in range(4):
                            line(diamond[index], diamond[(index + 1) % 4], lead_color, 2)
            target_index = "--" if manager.index is None else f"{manager.index:02d}"
            combat_labels = [f"TGT {target_index}/{manager.count:02d}"]
            if track is not None:
                combat_labels.extend(
                    (
                        f"ID {track.target_id:02d}",
                        f"RNG {track.range:.0f} M",
                        f"CLS {track.closure:+.1f} M/S",
                    )
                )
            if track is not None and not track.in_range:
                combat_labels.append("RADAR RANGE")
            elif track is not None and radar.solution is None:
                combat_labels.append("NO SOLUTION")
            if debug and radar.solution is not None:
                combat_labels.append(f"TOF {radar.solution.intercept_time:.2f} S")
            for row, label in enumerate(combat_labels):
                text(label, 12, self.height - 12 - (9 + row) * 8 * scale, target_color)
            if radar.shoot:
                text("SHOOT", (self.width - 5 * 4 * scale) / 2, self.height / 2 + 35, lead_color)
            if combat.hit_flash > 0:
                text("HIT", (self.width - 3 * 4 * scale) / 2, self.height / 2 - 25, lead_color)
            elif combat.miss_flash > 0:
                text("MISS", (self.width - 4 * 4 * scale) / 2, self.height / 2 - 25, lead_color)
            status = getattr(combat, "status", None)
            if status is not None:
                text(
                    f"HOSTILES {status.hostile_count:02d} KILLS {combat.kills:02d}",
                    12,
                    self.height - 12 - 16 * 8 * scale,
                    target_color,
                )
                if status.player_hit_flash > 0:
                    text(
                        f"WARNING {status.player_hit_weapon} HIT {status.player_hits}",
                        self.width * 0.35,
                        self.height * 0.62,
                        (1, 0.2, 0.2),
                    )
                avionics = getattr(vehicle, "avionics", None)
                if avionics is not None and avionics.incoming:
                    text(
                        f"MISSILE WARNING {len(avionics.incoming)}",
                        self.width * 0.35,
                        self.height * 0.67,
                        (1, 0.2, 0.2),
                    )
                    estimates = [
                        t.time_to_impact for t in avionics.incoming if t.time_to_impact is not None
                    ]
                    if estimates:
                        text(
                            f"TTI {min(estimates):.1f} S",
                            self.width * 0.43,
                            self.height * 0.64,
                            (1, 0.4, 0.2),
                        )
            if debug and target is not None and getattr(target, "hostile", False):
                pilot = target.pilot
                cmd = pilot.commands
                labels = [
                    f"AI {pilot.state.name}",
                    f"RNG {pilot.range_to_player:.0f} SPD {target.speed:.1f}",
                    f"AOA {math.degrees(target.aerodynamics.alpha):+.1f}"
                    f" THR {target.throttle * 100:.0f}%",
                    f"CMD P {cmd.pitch:+.2f} R {cmd.roll:+.2f} Y {cmd.yaw:+.2f}",
                    "THREAT MISSILE" if pilot.missile_threat else "THREAT NONE",
                    "TERRAIN RECOVER" if pilot.terrain_danger else "TERRAIN SAFE",
                    f"DIR {pilot.desired_direction[0]:+.2f} {pilot.desired_direction[1]:+.2f}"
                    f" {pilot.desired_direction[2]:+.2f}",
                ]
                fc = target.combat.missile_fire_control
                labels.extend(
                    (
                        f"{fc.selected_type.name} {fc.lock_state.name} {fc.lock_progress:.2f} S",
                        f"FLR {target.defenses.flares} CHF {target.defenses.chaff}"
                        f" ECM {int(target.ecm_enabled)}",
                    )
                )
                for row, label in enumerate(labels):
                    text(
                        label,
                        self.width * 0.52,
                        self.height * 0.87 - row * 8 * scale,
                        (1, 0.4, 0.5),
                    )
            prefix = "IR" if missile_control.selected_type is SeekerType.IR else "RDR"
            lock_text = {
                LockState.NO_TARGET: "NO TARGET",
                LockState.ACQUIRING: prefix + " ACQ",
                LockState.LOCKED: prefix + " LOCK",
                LockState.OUT_OF_RANGE: "NO RNG",
            }[missile_control.lock_state]
            missile_labels = [
                f"WPN {missile_control.selected_type.name}",
                f"RDR {missile_control.inventories[SeekerType.RADAR]:02d}"
                f" IR {missile_control.inventories[SeekerType.IR]:02d}",
                lock_text,
                "IN RNG" if missile_control.in_envelope else "NO RNG",
            ]
            if combat.missiles:
                latest = combat.missiles[-1]
                missile_labels.extend(("MSL ACTIVE", f"TOF {latest.age:.1f} S"))
            if debug:
                missile_labels.append(f"ACQ {missile_control.lock_progress:.1f} S")
            for row, label in enumerate(missile_labels):
                text(
                    label,
                    self.width - 12 - len(label) * 4 * scale,
                    self.height - 12 - (8 + row) * 8 * scale,
                    target_color,
                )

        defenses = getattr(vehicle, "defenses", None)
        if defenses is not None:
            text(f"FLR {defenses.flares:02d} CHF {defenses.chaff:02d}", self.width - 170, 20)
            text("ECM ON" if defenses.ecm_enabled else "ECM OFF", self.width - 170, 36)
        avionics = getattr(vehicle, "avionics", None)
        if avionics is not None:
            origin = np.array((self.width * 0.12, self.height * 0.25))
            r = min(45.0, self.width * 0.06, self.height * 0.08)
            for i in range(32):
                a, b = i * math.tau / 32, (i + 1) * math.tau / 32
                line(
                    origin + r * np.array((math.sin(a), math.cos(a))),
                    origin + r * np.array((math.sin(b), math.cos(b))),
                )
            line(origin + (-4, 0), origin + (4, 0))
            line(origin + (0, -4), origin + (0, 4))
            text("RWR", origin[0] - 12, origin[1] + r + 8)
            for threat in avionics.rwr:
                point = origin + r * 0.8 * np.array(
                    (math.sin(threat.bearing), math.cos(threat.bearing))
                )
                color = (
                    (1, 0.15, 0.15)
                    if threat.state is ThreatState.MISSILE
                    else ((1, 0.7, 0.1) if threat.state is ThreatState.LOCK else (0.2, 0.85, 1))
                )
                size = (
                    6
                    if threat.state is ThreatState.MISSILE
                    else (5 if threat.state is ThreatState.LOCK else 3)
                )
                line(point + (-size, 0), point + (size, 0), color, 2)
                line(point + (0, -size), point + (0, size), color, 2)
                if threat.state is not ThreatState.TRACK:
                    line(point + (-size, -size), point + (size, size), color, 2)
            if debug:
                missiles = [t.source for t in avionics.incoming]
                if not missiles and combat is not None:
                    missiles = combat.missiles
                if missiles:
                    missile = missiles[-1]
                    tracked = missile.current_seeker_target
                    kind = getattr(tracked, "kind", None)
                    label = (
                        "LOST"
                        if missile.seeker_state.name in ("LOST", "SEARCHING")
                        else (kind.name if kind is not None else "AIRCRAFT")
                    )
                    score = getattr(missile.seeker, "candidate_scores", {}).get(tracked, 0.0)
                    for i, label_text in enumerate(
                        (
                            f"TYPE {missile.seeker_type.name} TRACK {label}",
                            f"SCORE {score:.2f} ORIG {missile.original_target.target_id}",
                        )
                    ):
                        text(label_text, self.width * 0.4, 70 + i * 16, (1, 0.6, 0.2))

        # Dedicated attitude reference uses VEHICLE basis, never the observing camera.
        # It reports world-up orientation without commanding attitude corrections.
        center = np.array((self.width / 2, self.height * 0.23))
        radius = min(60.0, self.width * 0.12, self.height * 0.14)
        pitch, bank = attitude_angles(vehicle)
        for index in range(40):
            a, b = index * math.tau / 40, (index + 1) * math.tau / 40
            line(
                center + radius * np.array((math.cos(a), math.sin(a))),
                center + radius * np.array((math.cos(b), math.sin(b))),
            )
        line(center + (-12, 0), center + (12, 0), VELOCITY_COLOR)
        line(center + (0, -4), center + (0, 4), VELOCITY_COLOR)
        if bank is not None:
            horizon_axis = np.array((math.cos(bank), math.sin(bank)))
            world_up = np.array((-math.sin(bank), math.cos(bank)))
            for reference in (-30, -20, -10, 0, 10, 20, 30):
                offset = (reference - math.degrees(pitch)) * radius / 45
                if abs(offset) < radius * 0.85:
                    width = radius * 0.70 if reference == 0 else radius * 0.35
                    middle = center + world_up * offset
                    line(middle - horizon_axis * width, middle + horizon_axis * width)
                    if reference == 0:
                        # Directional ground-side ticks distinguish an inverted horizon.
                        for side in (-1, 1):
                            endpoint = middle + horizon_axis * width * side
                            line(endpoint, endpoint - world_up * radius * 0.13, VELOCITY_COLOR)
            pointer = center + world_up * radius
            line(pointer, pointer - world_up * 8 + horizon_axis * 4)
            line(pointer, pointer - world_up * 8 - horizon_axis * 4)
        for angle in (-60, -30, 0, 30, 60):
            radians = math.radians(angle)
            radial = np.array((math.sin(radians), math.cos(radians)))
            line(center + radial * radius, center + radial * (radius + 5))
        bank_text = "---" if bank is None else f"{math.degrees(bank):+.0f}"
        attitude_label = f"P {math.degrees(pitch):+.0f} B {bank_text}"
        text(
            attitude_label,
            (self.width - len(attitude_label) * 4 * scale) / 2,
            center[1] - radius - 8,
        )

        if vehicle.flight_state.mode is VehicleMode.VTOL:
            # This indicates THRUST FORCE: upward force means downward nozzle/exhaust.
            # It is a local forward/up diagram, not an absolute world-space direction.
            origin = np.array((self.width * 0.85, self.height * 0.23))
            length = min(45, self.width * 0.08, self.height * 0.1)
            line(origin, origin + (length, 0))
            line(origin, origin + (0, length))
            vector = vehicle.thrust_vector
            direction = np.array((1 - vector, vector), dtype=float)
            direction /= np.linalg.norm(direction)
            tip = origin + direction * length
            line(origin, tip, VELOCITY_COLOR, 2.5)
            side = np.array((-direction[1], direction[0]))
            line(tip, tip - direction * 7 + side * 4, VELOCITY_COLOR)
            line(tip, tip - direction * 7 - side * 4, VELOCITY_COLOR)
            text("FWD", origin[0] + length + 3, origin[1] + 3)
            text("UP", origin[0] - 4 * scale, origin[1] + length + 8 * scale)
        return np.ascontiguousarray(vertices, dtype=np.float32)

    def render(self, vehicle, camera, shader, fcc=None, debug=False, combat=None):
        """Upload and draw the HUD with the current OpenGL context.

        Args:
            vehicle: Vehicle whose pose, motion, and configuration provide simulation state.
            camera: Observational camera supplying view/projection matrices.
            shader: Active shader receiving transform uniforms.
            fcc: Flight control computer supplying bounded commands and assist state.
            debug: Whether detailed diagnostic instrumentation is included.
            combat: Optional combat state supplying targets, tracks, and weapon telemetry.
        """
        if self.width <= 0 or self.height <= 0:
            return
        vertices = self.geometry(vehicle, camera, fcc, debug, combat)
        self.draw_overlay(vertices, shader)

    def render_control_prompt(self, shader, label, *, row_offset=0, color=HUD_COLOR):
        """Draw the current interaction or driving status."""
        if self.width <= 0 or self.height <= 0 or not label:
            return
        scale = min(3.0, self.width / 420, self.height / 260)
        vertices = []
        top = self.height - (24 + row_offset * 9) * scale
        self._bitmap_text(vertices, label, 8 * scale, top, scale, color)
        self.draw_overlay(np.asarray(vertices, dtype=np.float32), shader)

    @staticmethod
    def _bitmap_text(vertices, label, left, top, scale, color):
        for column, character in enumerate(label.upper()):
            for row, line in enumerate(FONT.get(character, FONT[" "]).split("/")):
                for index, bit in enumerate(line):
                    if bit != "1":
                        continue
                    x = left + (column * 4 + index) * scale
                    y = top - (row + 1) * scale
                    HUD._rectangle(vertices, x, y, scale, scale, color)

    @staticmethod
    def _rectangle(vertices, x, y, width, height, color):
        vertices.extend(
            (x + dx * width, y + dy * height, 0, *color)
            for dx, dy in ((0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1))
        )

    def render_navigation(self, shader, fix, notice):
        """Draw the helmet band and return the number of prompt rows reserved."""
        from game.navigation import tape

        if self.width <= 0 or self.height <= 0:
            return 0
        scale = min(3.0, self.width / 420, self.height / 260)
        width, top = self.width, self.height
        color = (0.68, 0.96, 0.85)
        panel = []
        self._rectangle(panel, 0, top - 49 * scale, width, 49 * scale, (0.04, 0.09, 0.10))
        self.draw_glass(panel, shader)
        vertices = []

        def put(label, x, row, align=0, size=1):
            step = scale * size
            self._bitmap_text(
                vertices,
                label,
                x - align * len(label) * 4 * step,
                top - row * scale,
                step,
                color,
            )

        center = width / 2
        put("TERRESTRIAL NAVIGATION", 8 * scale, 5)
        put("NAV ONLINE", width - 8 * scale, 5, 1)
        x, y, z = fix.position
        put(f"X {x:+.3f} M", 8 * scale, 30)
        put(f"Z {z:+.3f} M", 8 * scale, 38)
        put(f"Y {y:+.3f} M", width - 8 * scale, 30, 1)
        put(f"REF {fix.reference}", width - 8 * scale, 38, 1)
        if fix.heading is not None:
            for offset, label in tape(fix.heading):
                location = center + offset * width * 0.00375
                self._rectangle(
                    vertices,
                    location,
                    top - 25 * scale,
                    scale * 0.45,
                    scale * (4 if label else 2),
                    color,
                )
                if label:
                    put(label, location, 12, 0.5)
        vertices.extend(
            (
                (center, top - 26 * scale, 0, *color),
                (center - 2 * scale, top - 29 * scale, 0, *color),
                (center + 2 * scale, top - 29 * scale, 0, *color),
            )
        )
        numeric = "---" if fix.heading is None else f"{round(fix.heading, 1) % 360:05.1f}°"
        put(numeric, center, 31, 0.5, 1.3)
        if notice:
            put(notice, center, 41, 0.5)
        self.draw_overlay(np.asarray(vertices, dtype=np.float32), shader)
        return 4

    def draw_glass(self, vertices, shader, alpha=0.68):
        was_enabled = GL.glIsEnabled(GL.GL_BLEND)
        previous = GL.glGetFloatv(GL.GL_BLEND_COLOR)
        factors = tuple(
            GL.glGetIntegerv(mode)
            for mode in (
                GL.GL_BLEND_SRC_RGB,
                GL.GL_BLEND_DST_RGB,
                GL.GL_BLEND_SRC_ALPHA,
                GL.GL_BLEND_DST_ALPHA,
            )
        )
        try:
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendColor(0, 0, 0, alpha)
            GL.glBlendFunc(GL.GL_CONSTANT_ALPHA, GL.GL_ONE_MINUS_CONSTANT_ALPHA)
            self.draw_overlay(np.asarray(vertices, dtype=np.float32), shader)
        finally:
            GL.glBlendColor(*previous)
            GL.glBlendFuncSeparate(*factors)
            if not was_enabled:
                GL.glDisable(GL.GL_BLEND)

    def render_helmet_information(self, shader, content, page, banner, context=None):
        from engine.helmet_information import TABS, paginate

        if self.width <= 0 or self.height <= 0:
            return
        scale = min(3.0, self.width / 420, self.height / 260)
        edge = 7 * scale
        width = min(self.width - 2 * edge, 185 * scale)
        columns = max(1, int((width - 2 * edge) / (4 * scale)))
        rows = max(1, min(10, int((self.height * 0.47 / scale - 30) / 8)))
        tab, labels = content
        visible, index, pages = paginate(labels, columns, rows, page)
        height = (30 + len(visible) * 8) * scale
        x, y = edge, edge
        top = y + height
        color = (0.68, 0.96, 0.85)
        muted = (0.50, 0.73, 0.69)
        background = []
        self._rectangle(background, x, y, width, height, (0.04, 0.09, 0.10))
        if tab in TABS:
            third = width / len(TABS)
            self._rectangle(
                background,
                x + third * TABS.index(tab),
                top - 13 * scale,
                third,
                13 * scale,
                (0.13, 0.26, 0.25),
            )
        self.draw_glass(background, shader)
        vertices = []
        self._rectangle(vertices, x, top - 14 * scale, width, 0.4 * scale, muted)
        if tab == "JOURNAL":
            self._bitmap_text(vertices, tab, x + edge, top - 4 * scale, scale, color)
        else:
            for i, label in enumerate(TABS):
                self._bitmap_text(
                    vertices,
                    label,
                    x + (i + 0.5) * third - len(label) * 2 * scale,
                    top - 4 * scale,
                    scale,
                    color if label == tab else muted,
                )
        for i, label in enumerate(visible):
            self._bitmap_text(
                vertices,
                label,
                x + edge,
                top - (18 + 8 * i) * scale,
                scale,
                muted if label.startswith("DONE /") else color,
            )
        footer = "[F7] TABS" if tab != "JOURNAL" else ""
        if pages > 1:
            footer += f"  PGUP/PGDN {index}/{pages}"
        self._bitmap_text(vertices, footer, x + edge, y + 8 * scale, scale, muted)
        self.draw_overlay(np.asarray(vertices, dtype=np.float32), shader)
        notification_top = self.height - 55 * scale
        center_left = (self.width - width) / 2
        context_top = notification_top
        palette = (color, muted)
        if banner:
            bottom = self.draw_helmet_notification(
                shader, banner, center_left, notification_top, width, scale, columns, palette
            )
            if x + width + edge > center_left:
                context_top = bottom - edge
        if context:
            self.draw_helmet_notification(
                shader, context, x, context_top, width, scale, columns, palette,
                floor=top + edge,
            )

    def draw_helmet_notification(
        self, shader, card, left, top, width, scale, columns, palette, *, floor=0
    ):
        title, label, opacity = card
        color, muted = palette
        labels = [
            line for paragraph in label.splitlines() for line in wrap(paragraph, width=columns)
        ]
        rows = int(((top - floor) / scale - 15) // 8)
        if rows < 1 or opacity <= 0:
            return top
        if len(labels) > rows:
            labels = labels[:rows]
            labels[-1] = labels[-1][: columns - 3].rstrip() + "..."
        height = (15 + len(labels) * 8) * scale
        bottom = top - height
        bg, text = [], []
        self._rectangle(bg, left, bottom, width, height, (0.04, 0.09, 0.10))
        self._rectangle(text, left, top - 0.5 * scale, width, 0.5 * scale, color)
        padding = 7 * scale
        heading, _, counter = title.partition("\t")
        self._bitmap_text(text, heading, left + padding, top - 5 * scale, scale, muted)
        if counter:
            right = left + width - padding - len(counter) * 4 * scale
            self._bitmap_text(text, counter, right, top - 5 * scale, scale, muted)
        for i, line in enumerate(labels):
            self._bitmap_text(text, line, left + padding, top - (13 + i * 8) * scale, scale, color)
        self.draw_glass(bg, shader, 0.68 * opacity)
        self.draw_glass(text, shader, opacity)
        return bottom

    def draw_overlay(self, vertices, shader):
        projection = np.eye(4, dtype=np.float32)
        projection[0, 0], projection[1, 1] = 2 / self.width, 2 / self.height
        projection[0, 3] = projection[1, 3] = -1
        depth_enabled = GL.glIsEnabled(GL.GL_DEPTH_TEST)
        depth_write = GL.glGetBooleanv(GL.GL_DEPTH_WRITEMASK)
        try:
            GL.glDisable(GL.GL_DEPTH_TEST)
            GL.glDepthMask(GL.GL_FALSE)
            shader.use()
            shader.set_matrix("model", np.eye(4, dtype=np.float32))
            shader.set_matrix("view", np.eye(4, dtype=np.float32))
            shader.set_matrix("projection", projection)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.mesh.vbo)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, vertices.nbytes, vertices, GL.GL_STREAM_DRAW)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
            self.mesh.count = len(vertices)
            self.mesh.draw()
        finally:
            GL.glDepthMask(depth_write)
            if depth_enabled:
                GL.glEnable(GL.GL_DEPTH_TEST)

    def close(self):
        if self.mesh is not None:
            self.mesh.close()
            self.mesh = None

"""Local-axis flight commands polled once per frame; opposite keys cancel."""

import glfw

WINDOW_KEYS = frozenset(
    value
    for name, value in vars(glfw).items()
    if name.startswith("KEY_") and isinstance(value, int) and value >= glfw.KEY_SPACE
)


class Input:
    """Sample keyboard mappings into normalized pilot axes and press-edge commands."""

    def __init__(self):
        self.quarantined = set()
        self.suspended = False
        self._neutralize()

    def _neutralize(self):
        """Clear gameplay commands and their edge state without clearing key quarantine."""
        self.space_pressed = self.atmosphere_pressed = self.reset_pressed = False
        self.runway_pressed = self.survey_pressed = False
        self.helmet_tab_pressed = self.helmet_page_up = self.helmet_page_down = False
        self._debug_down = set()
        self.dispense_flare = self.dispense_chaff = self.toggle_ecm = False
        self.select_radar = self.select_ir = False
        self.jump_pressed = False
        self.interact_pressed = self.pilot_jump = self.pilot_run = False
        self.toggle_parking_brake = False
        self.inspect_pressed = self.journal_pressed = self.hint_pressed = False
        self.journal_next_pressed = self.object_next_pressed = False
        self.pilot_advance = self.pilot_strafe = self.pilot_lateral = 0
        self._pilot_space_down = False
        self.launch_missile = False
        self.select_target = False
        self.fire_gun = False
        self.toggle_sas = self.toggle_hover = False
        self.toggle_configuration = False
        self.vector_command = 0
        self.brake = False
        self.wheel_brake = self.toggle_flaps = self.toggle_gear = False
        self.toggle_camera = self.toggle_axes = False
        self.collision_debug_pressed = self.coupling_release_pressed = False
        self._c_down = self._h_down = False
        self.thrust = self.yaw = self.pitch = self.roll = self.lift = self.strafe = 0

    def key_event(self, key, action, *, suspended):
        # GLFW events preserve a release and fresh press that both occur between polls.
        if action == glfw.RELEASE:
            self.quarantined.discard(key)
        elif suspended and action == glfw.PRESS and key in WINDOW_KEYS:
            self.quarantined.add(key)

    def poll(self, window, *, suspended=False):
        """Update pilot command fields and held-key history from the GLFW window.

        Args:
            window: GLFW window handle.
        """

        if suspended:
            self.suspended = True
            self._neutralize()
            self.quarantined = {
                key for key in WINDOW_KEYS if glfw.get_key(window, key) == glfw.PRESS
            }
            return
        self.suspended = False
        self.quarantined = {
            key for key in self.quarantined if glfw.get_key(window, key) == glfw.PRESS
        }

        def pressed(key):
            return key not in self.quarantined and glfw.get_key(window, key) == glfw.PRESS

        def axis(positive, negative):
            """Combine opposing held keys into one signed command.

            Args:
                positive: GLFW key code requesting the positive axis direction.
                negative: GLFW key code requesting the negative axis direction.

            Returns:
                Normalized axis value: -1, 0, or 1.
            """
            return int(pressed(positive)) - int(pressed(negative))

        if pressed(glfw.KEY_ESCAPE):
            glfw.set_window_should_close(window, True)
        self.fire_gun = pressed(glfw.KEY_SPACE)
        self.pilot_jump = self.fire_gun and not self._pilot_space_down
        self._pilot_space_down = self.fire_gun
        self.pilot_advance = axis(glfw.KEY_W, glfw.KEY_S)
        self.pilot_strafe = axis(glfw.KEY_D, glfw.KEY_A)
        self.pilot_run = any(pressed(key) for key in (glfw.KEY_LEFT_SHIFT, glfw.KEY_RIGHT_SHIFT))
        self.vector_command = axis(glfw.KEY_X, glfw.KEY_Z)
        self.brake = pressed(glfw.KEY_X)
        self.wheel_brake = pressed(glfw.KEY_6)
        self.thrust = axis(glfw.KEY_UP, glfw.KEY_DOWN)
        self.yaw = axis(glfw.KEY_Q, glfw.KEY_E)
        self.pilot_lateral = -self.yaw
        self.pitch = axis(glfw.KEY_S, glfw.KEY_W)
        self.roll = axis(glfw.KEY_D, glfw.KEY_A)
        self.lift = axis(glfw.KEY_R, glfw.KEY_F)
        self.strafe = axis(glfw.KEY_RIGHT, glfw.KEY_LEFT)
        c_down = pressed(glfw.KEY_C)
        h_down = pressed(glfw.KEY_H)
        self.toggle_camera = c_down and not self._c_down
        self.toggle_axes = h_down and not self._h_down
        self._c_down, self._h_down = c_down, h_down
        debug_keys = {
            key
            for key in (
                glfw.KEY_ENTER,
                glfw.KEY_T,
                glfw.KEY_I,
                glfw.KEY_O,
                glfw.KEY_U,
                glfw.KEY_N,
                glfw.KEY_P,
                glfw.KEY_F4,
                glfw.KEY_F6,
                glfw.KEY_F7,
                glfw.KEY_F9,
                glfw.KEY_F10,
                glfw.KEY_PAGE_UP,
                glfw.KEY_PAGE_DOWN,
                glfw.KEY_F1,
                glfw.KEY_F2,
                glfw.KEY_R,
                glfw.KEY_G,
                glfw.KEY_F3,
                glfw.KEY_V,
                glfw.KEY_TAB,
                glfw.KEY_M,
                glfw.KEY_L,
                glfw.KEY_B,
                glfw.KEY_J,
                glfw.KEY_1,
                glfw.KEY_2,
                glfw.KEY_K,
                glfw.KEY_7,
                glfw.KEY_8,
            )
            if pressed(key)
        }
        self.runway_pressed = glfw.KEY_F4 in debug_keys - self._debug_down
        self.space_pressed = glfw.KEY_F1 in debug_keys - self._debug_down
        self.atmosphere_pressed = glfw.KEY_F2 in debug_keys - self._debug_down
        self.reset_pressed = glfw.KEY_R in debug_keys - self._debug_down
        self.toggle_configuration = glfw.KEY_G in debug_keys - self._debug_down
        self.toggle_sas = glfw.KEY_F3 in debug_keys - self._debug_down
        self.toggle_hover = glfw.KEY_V in debug_keys - self._debug_down
        self.select_target = glfw.KEY_TAB in debug_keys - self._debug_down
        self.launch_missile = glfw.KEY_M in debug_keys - self._debug_down
        edges = debug_keys - self._debug_down
        self.interact_pressed = glfw.KEY_ENTER in edges
        self.survey_pressed = glfw.KEY_F6 in edges
        self.helmet_tab_pressed = glfw.KEY_F7 in edges
        self.collision_debug_pressed = glfw.KEY_F9 in edges
        self.coupling_release_pressed = glfw.KEY_F10 in edges
        self.helmet_page_up = glfw.KEY_PAGE_UP in edges
        self.helmet_page_down = glfw.KEY_PAGE_DOWN in edges
        self.inspect_pressed = glfw.KEY_T in edges
        self.journal_pressed = glfw.KEY_I in edges
        self.hint_pressed = glfw.KEY_U in edges
        self.journal_next_pressed = glfw.KEY_N in edges
        self.object_next_pressed = glfw.KEY_O in edges
        self.toggle_parking_brake = glfw.KEY_P in edges
        self.toggle_flaps = glfw.KEY_7 in edges
        self.toggle_gear = glfw.KEY_8 in edges
        self.jump_pressed = glfw.KEY_K in edges
        self.dispense_flare = glfw.KEY_L in edges
        self.dispense_chaff = glfw.KEY_B in edges
        self.toggle_ecm = glfw.KEY_J in edges
        self.select_radar = glfw.KEY_1 in edges
        self.select_ir = glfw.KEY_2 in edges
        self._debug_down = debug_keys

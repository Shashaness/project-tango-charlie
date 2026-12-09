"""Unicode text composer and dark-glass interior conversation overlay."""

from collections import deque

import glfw
import numpy as np
from OpenGL import GL
from PIL import Image, ImageDraw, ImageFont

from distributed.protocol import CONVERSATION_HISTORY, CONVERSATION_TEXT_BYTES
from engine.asset_paths import asset_path
from engine.mesh import Mesh
from engine.shader import Shader


class ConversationPanel:
    def __init__(self, connection):
        self.connection = connection
        self.state = None
        self.opening = self.ending = False
        self.awaiting = False
        self.error = ""
        self.text = ""
        self.cursor = 0
        self.scroll = 0
        self.history = deque(maxlen=CONVERSATION_HISTORY)
        self.texture = self.shader = self.mesh = None
        self.cache = None
        self.buttons = {}
        self.size = (0, 0)
        self.fonts = {}

    @property
    def focused(self):
        return self.opening or (self.state is not None and self.state["status"] != "closed")

    def reset(self):
        self.state = None
        self.opening = self.awaiting = self.ending = False
        self.history.clear()
        self.text = self.error = ""
        self.cursor = self.scroll = 0

    def open(self, target):
        self.reset()
        self.opening = self.connection.send_conversation(
            "conversation_open", target=target["id"], target_epoch=target["epoch"]
        )
        return self.opening

    def update(self):
        notice = ""
        for frame in self.connection.take_conversation_frames():
            if frame["type"] == "conversation_state":
                self.opening = False
                self.state = frame
                self.awaiting = False
                self.error = (
                    frame["code"].replace("_", " ").capitalize()
                    if frame["code"] not in {"accepted", "ended"}
                    else ""
                )
                if frame["status"] == "closed":
                    notice = self.error
                    self.reset()
            elif (
                frame["type"] == "conversation_event"
                and self.state
                and (
                    frame["conversation"] == self.state["conversation"]
                    and (not self.history or frame["sequence"] > self.history[-1]["sequence"])
                )
            ):
                self.history.append(frame)
                self.scroll = 0
        if self.ending and self.state and self.focused:
            self.command("end")
        return notice

    def command(self, action):
        state = self.state
        if state is None or not self.focused:
            if action == "end" and self.opening:
                self.ending = True
            return
        meta = dict(conversation=state["conversation"], revision=state["revision"])
        if action == "end":
            self.ending = not self.connection.send_conversation("conversation_close", **meta)
        elif state["status"] == "active" and not self.awaiting and self.text.strip():
            if self.connection.send_conversation(
                "conversation_send", text=self.text.strip(), **meta
            ):
                self.awaiting = True
                self.text = self.error = ""
                self.cursor = 0

    def insert(self, text):
        text = "".join(ch for ch in text if ch.isprintable())[:CONVERSATION_TEXT_BYTES]
        candidate = self.text[: self.cursor] + text + self.text[self.cursor :]
        if len(candidate.encode("utf-8")) <= CONVERSATION_TEXT_BYTES:
            self.text = candidate
            self.cursor += len(text)

    def on_char(self, window, codepoint):
        if self.focused and not self.opening:
            self.insert(chr(codepoint))

    def on_key(self, window, key, scancode, action, mods):
        if not self.focused or action not in (glfw.PRESS, glfw.REPEAT):
            return
        if key == glfw.KEY_ESCAPE and action == glfw.PRESS:
            self.command("end")
        elif key in (glfw.KEY_ENTER, glfw.KEY_KP_ENTER) and action == glfw.PRESS:
            self.command("send")
        elif key == glfw.KEY_V and mods & (glfw.MOD_CONTROL | glfw.MOD_SUPER):
            clipboard = glfw.get_clipboard_string(window)
            if clipboard:
                self.insert(
                    clipboard
                    if isinstance(clipboard, str)
                    else clipboard.decode("utf-8", "replace")
                )
        elif key == glfw.KEY_BACKSPACE and self.cursor:
            self.text = self.text[: self.cursor - 1] + self.text[self.cursor :]
            self.cursor -= 1
        elif key == glfw.KEY_DELETE:
            self.text = self.text[: self.cursor] + self.text[self.cursor + 1 :]
        elif key == glfw.KEY_LEFT:
            self.cursor = max(0, self.cursor - 1)
        elif key == glfw.KEY_RIGHT:
            self.cursor = min(len(self.text), self.cursor + 1)
        elif key == glfw.KEY_HOME:
            self.cursor = 0
        elif key == glfw.KEY_END:
            self.cursor = len(self.text)
        elif key == glfw.KEY_PAGE_UP:
            self.scroll_history(3)
        elif key == glfw.KEY_PAGE_DOWN:
            self.scroll_history(-3)

    def scroll_history(self, delta):
        self.scroll = max(0, self.scroll + delta)

    def on_mouse(self, window, button, action, mods):
        if not self.focused or button != glfw.MOUSE_BUTTON_LEFT or action != glfw.PRESS:
            return
        ww, wh = glfw.get_window_size(window)
        width, height = self.size
        if not ww or not wh:
            return
        x, y = glfw.get_cursor_pos(window)
        x, y = x * width / ww, y * height / wh
        for operation, (left, top, right, bottom) in self.buttons.items():
            if left <= x <= right and top <= y <= bottom:
                self.command(operation)
                return

    def font(self, size):
        if size not in self.fonts:
            for face in (
                "Arial Unicode.ttf",
                "DejaVuSans.ttf",
                "arial.ttf",
                "LiberationSans-Regular.ttf",
            ):
                try:
                    self.fonts[size] = ImageFont.truetype(face, size)
                    break
                except OSError:
                    continue
            else:
                self.fonts[size] = ImageFont.load_default(size=size)
        return self.fonts[size]

    def wrap(self, text, maximum, font):
        if not text:
            return [""]
        lines = []
        line = ""
        for char in text:
            if line and font.getlength((line + char).replace("\x1f", "|")) > maximum:
                space = line.rfind(" ")
                if space >= 0:
                    lines.append(line[:space])
                    line = line[space + 1 :]
                if line and font.getlength((line + char).replace("\x1f", "|")) > maximum:
                    lines.append(line)
                    line = ""
            line += char
        return [*lines, line]

    def bitmap(self, width, height, x, y, scale):
        image = Image.new("RGBA", (width, height))
        draw = ImageDraw.Draw(image)
        pad = round(14 * scale)
        size = max(12, round(15 * scale))
        font = self.font(size)
        line = round(size * 1.35)
        chat_size = size + 4
        chat_font = self.font(chat_size)
        chat_line = max(round(chat_size * 1.35), sum(chat_font.getmetrics()))
        content = width - 2 * pad

        def text(value, left, top, color="white", face=font):
            draw.text((left, top), value, font=face, fill=color)

        draw.rounded_rectangle(
            (0, 0, width - 1, height - 1),
            radius=pad,
            fill=(11, 21, 27, 224),
            outline=(103, 166, 169, 230),
        )
        text("CONVERSATION", pad, pad, "#85e3d4")
        names = {p["id"]: p["name"] for p in self.state["participants"]} if self.state else {}
        text(" / ".join(names.values()) if names else "Waiting for Bob…", pad, pad + line)
        for offset, notice in enumerate(
            self.wrap(
                "With OpenAI enabled, text is processed by an external AI provider.", content, font
            )
        ):
            text(notice, pad, pad + (2 + offset) * line, "#b8c9cc")

        composer = height - pad - 3 * line - 2 * chat_line
        top = pad + 5 * line
        rows = []
        for item in self.history:
            speaker = names.get(item["speaker"], "Participant")
            color = "#8dafff" if item["speaker"] == self.connection.avatar else "#f5cb8e"
            rows.extend((value, color) for value in self.wrap(speaker, content, chat_font))
            rows.extend((value, "white") for value in self.wrap(item["text"], content, chat_font))
            rows.append(("", "white"))
        capacity = max(1, (composer - top - 8) // chat_line)
        self.scroll = min(self.scroll, max(0, len(rows) - capacity))
        end = len(rows) - self.scroll
        visible = rows[max(0, end - capacity) : end]
        for index, (value, color) in enumerate(visible):
            text(value, pad, composer - 8 - (len(visible) - index) * chat_line, color, chat_font)

        draw.rectangle(
            (pad - 4, composer, width - pad + 4, composer + chat_line * 2 + 2),
            fill=(28, 45, 51, 245),
            outline=(88, 130, 132, 255),
        )
        edit = self.text[: self.cursor] + "\x1f" + self.text[self.cursor :]
        lines = self.wrap(edit, content, chat_font)
        cursor_row = next(i for i, value in enumerate(lines) if "\x1f" in value)
        for index, value in enumerate(lines[max(0, cursor_row - 1) : max(0, cursor_row - 1) + 2]):
            text(value.replace("\x1f", "|"), pad, composer + index * chat_line, face=chat_font)
        status = self.error or (
            "Bob is replying…"
            if self.awaiting or (self.state and self.state["status"] == "thinking")
            else "Scroll / PgUp / PgDn for history"
        )
        text(status, pad, composer + 2 * chat_line + 5, "#b8c9cc")
        self.buttons = {}
        bottom = height - pad - line - 5
        for name, label, left in (
            ("send", "Send · Enter", pad),
            ("end", "End · Esc", width // 2 + 4),
        ):
            right = width // 2 - 4 if name == "send" else width - pad
            draw.rounded_rectangle(
                (left, bottom, right, bottom + line + 5), radius=4, fill=(60, 83, 88, 242)
            )
            text(label, left + 5, bottom + 2)
            self.buttons[name] = (x + left, y + bottom, x + right, y + bottom + line + 5)
        return image

    def render(self, size):
        if not self.focused:
            return
        self.size = size
        w, h = size
        scale = min(1.45, w / 960, h / 600)
        margin = round(14 * scale)
        width, height = min(w - 2 * margin, round(410 * scale)), h - 2 * margin
        if width < 160 or height < 250:
            return
        x, y = w - width - margin, margin
        stamp = (
            size,
            self.state,
            self.error,
            self.awaiting,
            self.text,
            self.cursor,
            self.scroll,
            self.history[-1]["sequence"] if self.history else 0,
        )
        saved_program = GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM)
        active_texture = GL.glGetIntegerv(GL.GL_ACTIVE_TEXTURE)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        saved_texture = GL.glGetIntegerv(GL.GL_TEXTURE_BINDING_2D)
        blend = GL.glIsEnabled(GL.GL_BLEND)
        depth = GL.glIsEnabled(GL.GL_DEPTH_TEST)
        blend_modes = [
            GL.glGetIntegerv(key)
            for key in (
                GL.GL_BLEND_SRC_RGB,
                GL.GL_BLEND_DST_RGB,
                GL.GL_BLEND_SRC_ALPHA,
                GL.GL_BLEND_DST_ALPHA,
            )
        ]
        try:
            if self.shader is None:
                self.shader = Shader(
                    asset_path("shaders/basic.vert"), asset_path("shaders/conversation.frag")
                )
                self.mesh = Mesh([(0, 0, 0, 0, 0, 0)] * 6)
                self.texture = GL.glGenTextures(1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.texture)
            if stamp != self.cache:
                image = self.bitmap(width, height, x, y, scale)
                GL.glTexImage2D(
                    GL.GL_TEXTURE_2D,
                    0,
                    GL.GL_RGBA8,
                    width,
                    height,
                    0,
                    GL.GL_RGBA,
                    GL.GL_UNSIGNED_BYTE,
                    image.tobytes(),
                )
                for setting in (GL.GL_TEXTURE_MIN_FILTER, GL.GL_TEXTURE_MAG_FILTER):
                    GL.glTexParameteri(GL.GL_TEXTURE_2D, setting, GL.GL_LINEAR)
                x0, x1 = 2 * x / w - 1, 2 * (x + width) / w - 1
                y0, y1 = 1 - 2 * y / h, 1 - 2 * (y + height) / h
                self.mesh.update_vertices(
                    [
                        (x0, y0, 0, 0, 0, 0),
                        (x0, y1, 0, 0, 1, 0),
                        (x1, y1, 0, 1, 1, 0),
                        (x0, y0, 0, 0, 0, 0),
                        (x1, y1, 0, 1, 1, 0),
                        (x1, y0, 0, 1, 0, 0),
                    ]
                )
                self.cache = stamp
            GL.glDisable(GL.GL_DEPTH_TEST)
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
            self.shader.use()
            for name in ("model", "view", "projection"):
                self.shader.set_matrix(name, np.eye(4))
            self.mesh.draw()
        finally:
            GL.glBlendFuncSeparate(*blend_modes)
            if not blend:
                GL.glDisable(GL.GL_BLEND)
            if depth:
                GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glBindTexture(GL.GL_TEXTURE_2D, saved_texture)
            GL.glActiveTexture(active_texture)
            GL.glUseProgram(saved_program)

    def close(self):
        if self.texture is not None:
            GL.glDeleteTextures([self.texture])
        if self.mesh is not None:
            self.mesh.close()
        if self.shader is not None:
            self.shader.close()

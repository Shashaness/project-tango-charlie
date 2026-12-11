"""Independent interior renderer over shared OpenGL primitives."""

import math

import numpy as np
from OpenGL import GL

from engine.asset_paths import asset_path
from engine.gltf_animation import AnimationPlayer
from engine.mesh import Mesh, upload_base_color
from engine.model import trs
from engine.shader import Shader


def view_pose(position, yaw):
    return trs(position, (0, math.sin(yaw / 2), 0, math.cos(yaw / 2)))


class BuildingRenderer:
    def __init__(self, room):
        self.room = room
        self.shader = self.actor_shader = None
        self.meshes = {}
        self.textures = {}
        self.fallback_texture = 0
        self.actor_parts = {}
        self.actor_playback = {}
        self.exterior_draws = self.interior_draws = 0
        try:
            self.shader = Shader(
                *(asset_path(f"shaders/{name}") for name in room.definition.shader)
            )
            self.shader.use()
            self.use_base_color = GL.glGetUniformLocation(self.shader.program, "useBaseColor")
            self.base_factor = GL.glGetUniformLocation(self.shader.program, "baseFactor")
            GL.glUniform1i(GL.glGetUniformLocation(self.shader.program, "baseColor"), 0)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            # Keep the sampler complete on draws that use only vertex colors.
            self.fallback_texture = upload_base_color(
                np.full((1, 1, 4), 255, dtype=np.uint8), min_filter=GL.GL_LINEAR
            )
            if room.scopes is None:
                self.outside = self.prepare(room.exterior, ())
                self.inside = self.prepare(room.interior, room.definition.walls)
            else:
                outside, inside = room.scopes
                self.outside = self.prepare(room.exterior, (), included=set(outside))
                self.inside = self.prepare(room.interior, (), included=set(inside))
        except BaseException:
            self.close()
            raise

    def prepare(self, model, excluded, *, included=None):
        draws = []
        for node in model.nodes:
            if node.name in excluded or (included is not None and node.name not in included):
                continue
            for index in node.meshes:
                key = (id(model), index)
                primitive = model.primitives[index]
                material = primitive.material
                binding = material.base_color_texture
                if key not in self.meshes:
                    colors = (
                        np.column_stack((primitive.texcoords, np.zeros(len(primitive.positions))))
                        if binding is not None
                        else np.tile(material.base_color[:3], (len(primitive.positions), 1))
                    )
                    self.meshes[key] = Mesh(
                        np.column_stack((primitive.positions, colors)), primitive.indices
                    )
                if binding is not None and binding not in self.textures:
                    self.textures[binding] = upload_base_color(
                        binding.pixels,
                        min_filter=binding.min_filter,
                        mag_filter=binding.mag_filter,
                        wrap_s=binding.wrap_s,
                        wrap_t=binding.wrap_t,
                    )
                draws.append(
                    (
                        node.world_matrix.copy(),
                        self.meshes[key],
                        self.textures.get(binding, 0),
                        material.base_color[:3],
                    )
                )
        return tuple(draws)

    @staticmethod
    def use(shader, camera):
        shader.use()
        shader.set_matrix("view", camera.view_matrix())
        shader.set_matrix("projection", camera.projection_matrix())

    def exterior(self, camera):
        building = self.room.definition
        root = view_pose(building.position, math.radians(building.yaw))
        self.draw_static(camera, self.outside, root)
        self.exterior_draws += len(self.outside)

    def draw_static(self, camera, draws, root=None):
        self.use(self.shader, camera)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        try:
            for transform, mesh, texture, factor in draws:
                GL.glUniform1i(self.use_base_color, bool(texture))
                GL.glBindTexture(GL.GL_TEXTURE_2D, texture or self.fallback_texture)
                if texture:
                    GL.glUniform3f(self.base_factor, *factor)
                self.shader.set_matrix("model", transform if root is None else root @ transform)
                mesh.draw()
        finally:
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            GL.glUniform1i(self.use_base_color, 0)

    def interior(self, mode):
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)
        GL.glClearColor(*self.room.definition.background)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        self.draw_static(mode.camera, self.inside)
        draws = len(self.inside)
        pilot = mode.pilot
        visible = {pilot}
        self.animate(pilot, self.room.player, pilot.clip, mode.animation_dt)
        if not mode.camera.first_person:
            draws += self.actor(self.room.player, mode.camera, pilot.position, pilot.heading)
        bob = mode.bob
        if bob is not None:
            visible.add(bob)
            self.animate(bob, self.room.actor, bob.clip, mode.animation_dt)
            draws += self.actor(self.room.actor, mode.camera, bob.position, bob.heading)
        for key, asset, position, heading, clip in mode.replicated:
            visible.add(key)
            self.animate(key, asset, clip, mode.animation_dt)
            draws += self.actor(asset, mode.camera, position, heading)
        for key in self.actor_playback.keys() - visible:
            del self.actor_playback[key]
        self.interior_draws += draws
        return draws

    def reset_actor_playback(self):
        self.actor_playback.clear()

    def animate(self, key, asset, clip, dt):
        if key not in self.actor_playback:
            self.actor_playback[key] = AnimationPlayer(asset.model)
        asset.update(clip, dt, player=self.actor_playback[key])

    def actor(self, asset, camera, position, heading):
        vertices = list(asset.vertices())
        self.prepare_actors()
        for (data, _), (mesh, texture), (_, factor) in zip(
            vertices, self.actor_parts[asset], asset.base_colors, strict=True
        ):
            mesh.update_vertices(data)
            shader = self.actor_shader if texture else self.shader
            self.use(shader, camera)
            shader.set_matrix("model", view_pose(position, heading))
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, texture or self.fallback_texture)
            if texture:
                GL.glUniform3f(GL.glGetUniformLocation(shader.program, "baseFactor"), *factor)
            mesh.draw()
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        return len(vertices)

    def prepare_actors(self):
        if self.actor_shader is not None:
            return
        try:
            self.actor_shader = Shader(
                asset_path("shaders/basic.vert"), asset_path("shaders/character.frag")
            )
            for asset in (self.room.actor, self.room.player):
                parts = self.actor_parts[asset] = []
                vertices = asset.vertices()
                for (data, indices), (pixels, _) in zip(vertices, asset.base_colors, strict=True):
                    mesh = Mesh(data, indices)
                    parts.append((mesh, 0))
                    if pixels is not None:
                        parts[-1] = (mesh, upload_base_color(pixels))
        except BaseException:
            self.close_actors()
            raise

    def close_actors(self):
        self.reset_actor_playback()
        for parts in self.actor_parts.values():
            for mesh, texture in parts:
                mesh.close()
                if texture:
                    GL.glDeleteTextures([texture])
        self.actor_parts.clear()
        if self.actor_shader is not None:
            self.actor_shader.close()
            self.actor_shader = None

    def close(self):
        self.close_actors()
        for mesh in self.meshes.values():
            mesh.close()
        self.meshes.clear()
        if self.textures:
            GL.glDeleteTextures(list(self.textures.values()))
            self.textures.clear()
        if self.fallback_texture:
            GL.glDeleteTextures([self.fallback_texture])
            self.fallback_texture = 0
        if self.shader is not None:
            self.shader.close()
            self.shader = None


class LoadingScreen:
    """Responsive transition placeholder drawn by the existing window loop."""

    def render(self, size, elapsed):
        width, height = size
        GL.glClearColor(0.045, 0.055, 0.075, 1)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        span = max(1, width // 6)
        x = int((width - span) * (0.5 + 0.35 * math.sin(elapsed * 4)))
        GL.glEnable(GL.GL_SCISSOR_TEST)
        GL.glScissor(x, height // 2, span, max(1, height // 90))
        GL.glClearColor(0.36, 0.69, 0.90, 1)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        GL.glDisable(GL.GL_SCISSOR_TEST)

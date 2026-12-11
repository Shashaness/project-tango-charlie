"""An interleaved position/color mesh with optional triangle indices."""

import ctypes

import numpy as np
from OpenGL import GL


def upload_base_color(
    pixels,
    *,
    min_filter=GL.GL_LINEAR_MIPMAP_LINEAR,
    mag_filter=GL.GL_LINEAR,
    wrap_s=GL.GL_REPEAT,
    wrap_t=GL.GL_REPEAT,
):
    """Upload one embedded RGBA base-color image in the current context."""
    texture = GL.glGenTextures(1)
    try:
        GL.glBindTexture(GL.GL_TEXTURE_2D, texture)
        height, width = pixels.shape[:2]
        GL.glTexImage2D(
            GL.GL_TEXTURE_2D,
            0,
            GL.GL_RGBA8,
            width,
            height,
            0,
            GL.GL_RGBA,
            GL.GL_UNSIGNED_BYTE,
            pixels,
        )
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, min_filter)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, mag_filter)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, wrap_s)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, wrap_t)
        if min_filter not in (GL.GL_NEAREST, GL.GL_LINEAR):
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
    except Exception:
        GL.glDeleteTextures([texture])
        raise
    finally:
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
    return texture


class Mesh:
    """Own a VAO and buffers for interleaved position/color triangle geometry."""

    def __init__(self, vertices, indices=None, primitive=GL.GL_TRIANGLES):
        """Upload vertices and optional indices using the current OpenGL context.

        Args:
            vertices: Interleaved XYZ position and RGB color rows.
            indices: Optional triangle index array; None draws unindexed vertices.
            primitive: OpenGL primitive type, defaulting to triangles.
        """
        vertices = np.ascontiguousarray(vertices, dtype=np.float32)
        if vertices.ndim != 2 or vertices.shape[1] != 6 or not len(vertices):
            raise ValueError("Vertices must be a nonempty array of [x, y, z, r, g, b].")
        if indices is not None:
            indices = np.ascontiguousarray(indices, dtype=np.uint32).reshape(-1)
            if not len(indices) or np.any(indices >= len(vertices)):
                raise ValueError("Indices must refer to existing vertices.")

        self.primitive = primitive
        self.vao = self.vbo = self.ebo = 0
        self.count = len(indices) if indices is not None else len(vertices)
        try:
            self.vao = GL.glGenVertexArrays(1)
            self.vbo = GL.glGenBuffers(1)
            GL.glBindVertexArray(self.vao)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, vertices.nbytes, vertices, GL.GL_STATIC_DRAW)
            # Six float32 values per vertex: position at byte 0, color at byte 12.
            stride = 6 * vertices.itemsize
            for location, offset in ((0, 0), (1, 3 * vertices.itemsize)):
                GL.glEnableVertexAttribArray(location)
                GL.glVertexAttribPointer(
                    location, 3, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(offset)
                )
            if indices is not None:
                self.ebo = GL.glGenBuffers(1)
                GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.ebo)
                GL.glBufferData(
                    GL.GL_ELEMENT_ARRAY_BUFFER, indices.nbytes, indices, GL.GL_STATIC_DRAW
                )
        except Exception:
            self.close()
            raise
        finally:
            # The EBO binding is stored in the VAO; leave it attached.
            GL.glBindVertexArray(0)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)

    def update_vertices(self, vertices):
        """Replace interleaved vertices while retaining the VAO and index buffer."""
        vertices = np.ascontiguousarray(vertices, dtype=np.float32)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, vertices.nbytes, vertices, GL.GL_STREAM_DRAW)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        if not self.ebo:
            self.count = len(vertices)

    def draw(self):
        """Draw the uploaded triangle mesh with the current OpenGL context."""
        GL.glBindVertexArray(self.vao)
        if self.ebo:
            GL.glDrawElements(self.primitive, self.count, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
        else:
            GL.glDrawArrays(self.primitive, 0, self.count)
        GL.glBindVertexArray(0)

    def close(self):
        """Delete the mesh buffers and vertex array with a current OpenGL context."""
        if self.ebo:
            GL.glDeleteBuffers(1, [self.ebo])
            self.ebo = 0
        if self.vbo:
            GL.glDeleteBuffers(1, [self.vbo])
            self.vbo = 0
        if self.vao:
            GL.glDeleteVertexArrays(1, [self.vao])
            self.vao = 0

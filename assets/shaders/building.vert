#version 330 core
layout (location = 0) in vec3 position;
layout (location = 1) in vec3 color;
uniform mat4 model;
uniform mat4 view;
uniform mat4 projection;
out vec3 surfaceColor;
out vec3 positionWorld;
void main() {
    vec4 point = model * vec4(position, 1);
    positionWorld = point.xyz;
    surfaceColor = color;
    gl_Position = projection * view * point;
}

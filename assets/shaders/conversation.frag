#version 330 core

in vec3 vertexColor;
uniform sampler2D panel;
out vec4 fragmentColor;

void main()
{
    fragmentColor = texture(panel, vertexColor.xy);
}

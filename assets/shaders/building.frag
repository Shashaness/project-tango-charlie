#version 330 core
in vec3 surfaceColor;
in vec3 positionWorld;
uniform sampler2D baseColor;
uniform bool useBaseColor;
uniform vec3 baseFactor;
out vec4 fragmentColor;
void main() {
    vec3 normal = normalize(cross(dFdx(positionWorld), dFdy(positionWorld)));
    float diffuse = abs(dot(normal, normalize(vec3(0.35, 0.9, 0.25))));
    vec3 color = useBaseColor ? texture(baseColor, surfaceColor.xy).rgb * baseFactor : surfaceColor;
    fragmentColor = vec4(color * (0.48 + diffuse * 0.52), 1);
}

#version 450
layout(push_constant) uniform Draw {
    vec4 vertices[3];
    vec4 colors[3];
    uvec4 texels;
} draw;
layout(location=0) out vec2 uv;
layout(location=1) out vec4 color;
void main() {
    vec4 vertex = draw.vertices[gl_VertexIndex];
    gl_Position = vec4(vertex.xy, 0.0, 1.0);
    uv = vertex.zw;
    color = draw.colors[gl_VertexIndex];
}

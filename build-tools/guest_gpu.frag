#version 450
layout(push_constant) uniform Draw {
    vec4 vertices[3];
    vec4 colors[3];
    uvec4 texels;
} draw;
layout(location=0) in vec2 uv;
layout(location=1) in vec4 color;
layout(location=0) out vec4 shaded;
void main() {
    ivec2 cell = clamp(ivec2(uv * 2.0), ivec2(0), ivec2(1));
    shaded = color * unpackUnorm4x8(draw.texels[cell.y * 2 + cell.x]);
}

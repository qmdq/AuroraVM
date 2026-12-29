#version 320 es
layout(push_constant) uniform Rect {
    vec4 dst;
} pc;
layout(location=0) in vec2 position;
layout(location=0) out vec2 uv;
void main() {
    vec2 p = pc.dst.xy + position * pc.dst.zw;
    gl_Position = vec4(p, 0.0, 1.0);
    uv = position;
}

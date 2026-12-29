#version 320 es
precision highp float;
layout(binding=0) uniform sampler2D tex;
layout(location=0) in vec2 uv;
layout(location=0) out vec4 color;
void main() {
    color = vec4(texture(tex, uv).bgr, 1.0);
}

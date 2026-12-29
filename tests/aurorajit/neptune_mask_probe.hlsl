// Compile vsMain as vs_4_0 and psMain as ps_4_0 with D3DCompile.
// This is the D2D precision class that DXVK lowers to Float16 on Turnip.
cbuffer Transform : register(b0) { float4 transform; }
cbuffer Colors : register(b1) { float4 colors[4096]; }

struct Varyings {
    float4 position : SV_Position;
    min10float4 color : COLOR0;
};

Varyings vsMain(float2 position : POSITION, int2 index : TEXCOORD0)
{
    Varyings output;
    output.position = float4(position * transform.xz + transform.yw, 0.5, 1.0);
    output.color = (min10float4)colors[index.x];
    return output;
}

min10float4 psMain(Varyings input) : SV_Target
{
    return input.color;
}

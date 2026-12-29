// Compile as cs_5_0. Pass the resulting bytecode to neptune_alpha_probe.
Texture2D<float4> source : register(t0);
SamplerState pointSampler : register(s0);
RWTexture2D<float4> target : register(u0);

[numthreads(8, 8, 1)]
void main(uint3 thread : SV_DispatchThreadID)
{
    uint width, height;
    source.GetDimensions(width, height);
    target[thread.xy] = source.SampleLevel(pointSampler, (thread.xy + 0.5f) / float2(width, height), 0);
}

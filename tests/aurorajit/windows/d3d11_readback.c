/* Exercise the Windows D3D11 hardware driver without a swap chain or WARP. */
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d11.h>
#include <stdio.h>

int main(void)
{
    const UINT width = 64, height = 32;
    const FLOAT color[] = {1.0f, 0.0f, 1.0f, 1.0f};
    D3D11_TEXTURE2D_DESC desc = {
        .Width = width, .Height = height, .MipLevels = 1, .ArraySize = 1,
        .Format = DXGI_FORMAT_R8G8B8A8_UNORM, .SampleDesc = {1, 0},
        .Usage = D3D11_USAGE_DEFAULT, .BindFlags = D3D11_BIND_RENDER_TARGET,
    };
    ID3D11Device *device = NULL;
    ID3D11DeviceContext *ctx = NULL;
    ID3D11Texture2D *target = NULL, *staging = NULL;
    ID3D11RenderTargetView *rtv = NULL;
    D3D_FEATURE_LEVEL level;
    D3D11_MAPPED_SUBRESOURCE map;
    UINT matches = 0;
    const char *step = "D3D11CreateDevice(HARDWARE)";
    HRESULT hr = D3D11CreateDevice(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0,
                                   NULL, 0, D3D11_SDK_VERSION, &device,
                                   &level, &ctx);

    if (FAILED(hr)) {
        goto done;
    }
    printf("D3D11 hardware feature level 0x%x\n", level);
    step = "CreateTexture2D(render target)";
    hr = ID3D11Device_CreateTexture2D(device, &desc, NULL, &target);
    if (FAILED(hr)) {
        goto done;
    }
    step = "CreateRenderTargetView";
    hr = ID3D11Device_CreateRenderTargetView(device, (ID3D11Resource *)target,
                                            NULL, &rtv);
    if (FAILED(hr)) {
        goto done;
    }
    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    step = "CreateTexture2D(staging)";
    hr = ID3D11Device_CreateTexture2D(device, &desc, NULL, &staging);
    if (FAILED(hr)) {
        goto done;
    }
    ID3D11DeviceContext_ClearRenderTargetView(ctx, rtv, color);
    ID3D11DeviceContext_CopyResource(ctx, (ID3D11Resource *)staging,
                                    (ID3D11Resource *)target);
    step = "Map(staging)";
    hr = ID3D11DeviceContext_Map(ctx, (ID3D11Resource *)staging, 0,
                                  D3D11_MAP_READ, 0, &map);
    if (FAILED(hr)) {
        goto done;
    }
    if (map.RowPitch >= width * 4) {
        for (UINT y = 0; y < height; ++y) {
            const BYTE *row = (const BYTE *)map.pData + (SIZE_T)y * map.RowPitch;
            for (UINT x = 0; x < width; ++x) {
                const BYTE *p = row + x * 4;
                matches += p[0] == 255 && p[1] == 0 && p[2] == 255 && p[3] == 255;
            }
        }
    }
    ID3D11DeviceContext_Unmap(ctx, (ID3D11Resource *)staging, 0);
    printf("D3D11 hardware pixels %u/%u matched\n", matches, width * height);

done:
    if (FAILED(hr)) {
        fprintf(stderr, "%s failed with 0x%08lx\n", step, (unsigned long)hr);
    }
    if (staging) {
        ID3D11Texture2D_Release(staging);
    }
    if (rtv) {
        ID3D11RenderTargetView_Release(rtv);
    }
    if (target) {
        ID3D11Texture2D_Release(target);
    }
    if (ctx) {
        ID3D11DeviceContext_Release(ctx);
    }
    if (device) {
        ID3D11Device_Release(device);
    }
    return FAILED(hr) || matches != width * height;
}

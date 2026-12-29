// Reproduce a Direct2D mask clear with six-vertex strips and minimum-precision colors.
#include <array>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>
#include <dlfcn.h>
#include <d3d11.h>

template<typename T> struct Ref {
    T *p = nullptr;
    ~Ref() { if (p) p->Release(); }
    T *operator->() const { return p; }
};

#define CHECK(expr) do { HRESULT hr = (expr); if (FAILED(hr)) { \
    std::fprintf(stderr, "%s: %08x\n", #expr, unsigned(hr)); return 2; \
} } while (false)

static std::vector<char> read_shader(const char *file)
{
    std::ifstream input(file, std::ios::binary);
    return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        std::fprintf(stderr, "Usage: %s libdxvk_d3d11.so vs.dxbc ps.dxbc\n", argv[0]);
        return 2;
    }
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) {
        std::fprintf(stderr, "%s\n", dlerror());
        return 2;
    }
    auto create = reinterpret_cast<PFN_D3D11_CREATE_DEVICE>(dlsym(lib, "D3D11CreateDevice"));
    auto vs = read_shader(argv[2]), ps = read_shader(argv[3]);
    if (!create || vs.empty() || ps.empty()) return 2;
    Ref<ID3D11Device> dev;
    Ref<ID3D11DeviceContext> ctx;
    const D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
    CHECK(create(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, &level, 1,
                 D3D11_SDK_VERSION, &dev.p, nullptr, &ctx.p));
    Ref<ID3D11VertexShader> vertex;
    Ref<ID3D11PixelShader> pixel;
    Ref<ID3D11InputLayout> layout;
    const D3D11_INPUT_ELEMENT_DESC elements[] = {
        {"POSITION", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 0, D3D11_INPUT_PER_VERTEX_DATA, 0},
        {"TEXCOORD", 0, DXGI_FORMAT_R16G16_SINT, 0, 8, D3D11_INPUT_PER_VERTEX_DATA, 0},
    };
    CHECK(dev->CreateVertexShader(vs.data(), vs.size(), nullptr, &vertex.p));
    CHECK(dev->CreatePixelShader(ps.data(), ps.size(), nullptr, &pixel.p));
    CHECK(dev->CreateInputLayout(elements, 2, vs.data(), vs.size(), &layout.p));
    constexpr UINT w = 512, h = 384;
    struct Vertex { float x, y; short index, scale; };
    // Alternate opaque and transparent rectangles to expose stale interpolants.
    constexpr UINT base = 8, columns = w / 64, rows = h / 16;
    std::array<Vertex, base + 6 * columns * rows> strip = {};
    std::array<float, 4096*4> colors = {};
    for (UINT i = 0; i < columns * rows; ++i) {
        float x = (i % columns) * 64, y = (i / columns) * 16;
        short index = short(i);
        Vertex *v = strip.data() + base + i * 6;
        v[0] = v[1] = {x, y+1, index, 256};
        v[2] = {x, y+16, index, 256};
        v[3] = {x+64, y+1, index, 256};
        v[4] = v[5] = {x+64, y+16, index, 256};
        colors[i*4 + 3] = (i % 2) ? 1.f : 0.f;
    }
    const float transform[] = {2.f/w, -1.f, -2.f/h, 1.f};
    auto buffer = [&](const void *bytes, UINT length, UINT bind, ID3D11Buffer **out) {
        D3D11_BUFFER_DESC desc = {};
        desc.ByteWidth = length;
        desc.BindFlags = bind;
        desc.Usage = D3D11_USAGE_IMMUTABLE;
        D3D11_SUBRESOURCE_DATA data = {bytes, 0, 0};
        return dev->CreateBuffer(&desc, &data, out);
    };
    Ref<ID3D11Buffer> vb, cb0, cb1;
    CHECK(buffer(strip.data(), sizeof(strip), D3D11_BIND_VERTEX_BUFFER, &vb.p));
    CHECK(buffer(transform, sizeof(transform), D3D11_BIND_CONSTANT_BUFFER, &cb0.p));
    CHECK(buffer(colors.data(), sizeof(colors), D3D11_BIND_CONSTANT_BUFFER, &cb1.p));
    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = w;
    desc.Height = h;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_A8_UNORM;
    desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    desc.MiscFlags = D3D11_RESOURCE_MISC_SHARED;
    Ref<ID3D11Texture2D> target, staging;
    Ref<ID3D11RenderTargetView> view;
    CHECK(dev->CreateTexture2D(&desc, nullptr, &target.p));
    CHECK(dev->CreateRenderTargetView(target.p, nullptr, &view.p));
    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = desc.MiscFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    CHECK(dev->CreateTexture2D(&desc, nullptr, &staging.p));
    const UINT stride = sizeof(Vertex), offset = 0;
    const D3D11_VIEWPORT viewport = {0, 0, float(w), float(h), 0, 1};
    D3D11_RASTERIZER_DESC raster = {};
    raster.FillMode = D3D11_FILL_SOLID;
    raster.CullMode = D3D11_CULL_NONE;
    raster.DepthClipEnable = TRUE;
    Ref<ID3D11RasterizerState> state;
    CHECK(dev->CreateRasterizerState(&raster, &state.p));
    ctx->RSSetState(state.p);
    const float background[] = {0, 0, 0, 128.f/255.f};
    ctx->ClearRenderTargetView(view.p, background);
    ctx->OMSetRenderTargets(1, &view.p, nullptr);
    ctx->RSSetViewports(1, &viewport);
    ctx->IASetInputLayout(layout.p);
    ctx->IASetVertexBuffers(0, 1, &vb.p, &stride, &offset);
    ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP);
    ctx->VSSetShader(vertex.p, nullptr, 0);
    ctx->VSSetConstantBuffers(0, 1, &cb0.p);
    ctx->VSSetConstantBuffers(1, 1, &cb1.p);
    ctx->PSSetShader(pixel.p, nullptr, 0);
    for (UINT i = 0; i < columns * rows; ++i)
        ctx->Draw(6, base + 6 * i);
    ctx->ClearState();
    ctx->CopyResource(staging.p, target.p);
    D3D11_MAPPED_SUBRESOURCE map = {};
    CHECK(ctx->Map(staging.p, 0, D3D11_MAP_READ, 0, &map));
    unsigned inside = 0, outside = 0;
    for (UINT y = 0; y < h; ++y) {
        auto row = static_cast<const BYTE *>(map.pData) + y * map.RowPitch;
        for (UINT x = 0; x < w; ++x) {
            if (y % 16) inside += row[x] != ((x / 64) % 2 ? 255 : 0);
            else outside += row[x] != 128;
        }
    }
    ctx->Unmap(staging.p, 0);
    std::printf("A8 strip mismatches: inside=%u/184320 outside=%u/12288\n", inside, outside);
    return inside || outside;
}

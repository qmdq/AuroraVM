/* Sample local and DMA-BUF-imported D3D11 textures with the same shader. */
#include <array>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

#include <dlfcn.h>
#include <d3d11.h>
#include <dxgi.h>

template <typename T>
struct ComPtr {
    T *ptr = nullptr;
    ~ComPtr() { if (ptr) ptr->Release(); }
    T *operator->() const { return ptr; }
};

static constexpr UINT size = 32;

static BYTE pattern(UINT x, UINT y)
{
    return (7 * x + 13 * y) & 255;
}

static bool check(HRESULT hr, const char *operation)
{
    if (FAILED(hr))
        std::fprintf(stderr, "%s failed: 0x%08x\n", operation, unsigned(hr));
    return SUCCEEDED(hr);
}

static bool sample(ID3D11Device *device, ID3D11DeviceContext *context,
                   ID3D11Texture2D *source, const std::vector<char> &dxbc,
                   const char *label, bool alpha, int constant = -1)
{
    ComPtr<ID3D11ShaderResourceView> srv;
    ComPtr<ID3D11SamplerState> sampler;
    ComPtr<ID3D11ComputeShader> shader;
    ComPtr<ID3D11Texture2D> target, staging;
    ComPtr<ID3D11UnorderedAccessView> uav;
    D3D11_SAMPLER_DESC sampler_desc = {};
    sampler_desc.Filter = D3D11_FILTER_MIN_MAG_MIP_POINT;
    sampler_desc.AddressU = sampler_desc.AddressV = sampler_desc.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sampler_desc.ComparisonFunc = D3D11_COMPARISON_NEVER;
    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = desc.Height = size;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
    if (!check(device->CreateShaderResourceView(source, nullptr, &srv.ptr), "CreateShaderResourceView") ||
        !check(device->CreateSamplerState(&sampler_desc, &sampler.ptr), "CreateSamplerState") ||
        !check(device->CreateComputeShader(dxbc.data(), dxbc.size(), nullptr, &shader.ptr), "CreateComputeShader") ||
        !check(device->CreateTexture2D(&desc, nullptr, &target.ptr), "CreateTexture2D(target)") ||
        !check(device->CreateUnorderedAccessView(target.ptr, nullptr, &uav.ptr), "CreateUnorderedAccessView"))
        return false;

    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    if (!check(device->CreateTexture2D(&desc, nullptr, &staging.ptr), "CreateTexture2D(staging)"))
        return false;

    context->CSSetShader(shader.ptr, nullptr, 0);
    context->CSSetShaderResources(0, 1, &srv.ptr);
    context->CSSetSamplers(0, 1, &sampler.ptr);
    context->CSSetUnorderedAccessViews(0, 1, &uav.ptr, nullptr);
    context->Dispatch(size / 8, size / 8, 1);
    context->ClearState();
    context->CopyResource(staging.ptr, target.ptr);

    D3D11_MAPPED_SUBRESOURCE map = {};
    if (!check(context->Map(staging.ptr, 0, D3D11_MAP_READ, 0, &map), "Map(staging)"))
        return false;
    unsigned matches = 0;
    unsigned first_actual = 0, first_expected = 0;
    bool mismatch = false;
    const auto *data = static_cast<const BYTE *>(map.pData);
    for (UINT y = 0; y < size; ++y) {
        for (UINT x = 0; x < size; ++x) {
            const BYTE *pixel = data + y * map.RowPitch + x * 4;
            const BYTE value = constant < 0 ? pattern(x, y) : BYTE(constant);
            if (pixel[0] == (alpha ? 0 : value) && !pixel[1] && !pixel[2] &&
                pixel[3] == (alpha ? value : 255)) {
                ++matches;
            } else if (!mismatch) {
                mismatch = true;
                first_actual = (unsigned(pixel[0]) << 24) | (unsigned(pixel[1]) << 16) |
                               (unsigned(pixel[2]) << 8) | pixel[3];
                first_expected = alpha ? value : (unsigned(value) << 24) | 255;
            }
        }
    }
    context->Unmap(staging.ptr, 0);
    std::printf("%s: %u/%u matched\n", label, matches, size * size);
    if (mismatch)
        std::printf("  first mismatch: actual=%08x expected=%08x\n", first_actual, first_expected);
    return !mismatch;
}

static bool test(ID3D11Device *producer, ID3D11DeviceContext *producer_context,
                 ID3D11Device *consumer, ID3D11DeviceContext *consumer_context,
                 const std::vector<char> &dxbc, bool alpha)
{
    std::array<BYTE, size * size> data;
    for (UINT y = 0; y < size; ++y)
        for (UINT x = 0; x < size; ++x)
            data[y * size + x] = pattern(x, y);

    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = desc.Height = size;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = alpha ? DXGI_FORMAT_A8_UNORM : DXGI_FORMAT_R8_UNORM;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    const D3D11_SUBRESOURCE_DATA init = {data.data(), size, 0};
    ComPtr<ID3D11Texture2D> local, shared, imported;
    ComPtr<IDXGIResource> resource;
    HANDLE handle = nullptr;
    if (!check(producer->CreateTexture2D(&desc, &init, &local.ptr), "CreateTexture2D(local)"))
        return false;
    const bool local_ok = sample(producer, producer_context, local.ptr, dxbc,
                                 alpha ? "A8 local" : "R8 local", alpha);
    desc.MiscFlags = D3D11_RESOURCE_MISC_SHARED;
    if (!check(producer->CreateTexture2D(&desc, &init, &shared.ptr), "CreateTexture2D(shared)") ||
        !check(shared->QueryInterface(__uuidof(IDXGIResource), reinterpret_cast<void **>(&resource.ptr)), "QueryInterface") ||
        !check(resource->GetSharedHandle(&handle), "GetSharedHandle") || !handle)
        return false;
    const bool shared_ok = sample(producer, producer_context, shared.ptr, dxbc,
                                  alpha ? "A8 exportable" : "R8 exportable", alpha);
    if (!check(consumer->OpenSharedResource(handle, __uuidof(ID3D11Texture2D),
                                            reinterpret_cast<void **>(&imported.ptr)), "OpenSharedResource"))
        return false;
    const bool imported_ok = sample(consumer, consumer_context, imported.ptr, dxbc,
                                    alpha ? "A8 imported" : "R8 imported", alpha);
    return local_ok && shared_ok && imported_ok;
}

static bool test_alpha_target(ID3D11Device *producer, ID3D11DeviceContext *producer_context,
                              ID3D11Device *consumer, ID3D11DeviceContext *consumer_context,
                              const std::vector<char> &dxbc)
{
    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = desc.Height = size;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_A8_UNORM;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_RENDER_TARGET;
    desc.MiscFlags = D3D11_RESOURCE_MISC_SHARED;
    ComPtr<ID3D11Texture2D> target, imported;
    ComPtr<ID3D11RenderTargetView> rtv;
    ComPtr<IDXGIResource> resource;
    HANDLE handle = nullptr;
    if (!check(producer->CreateTexture2D(&desc, nullptr, &target.ptr), "CreateTexture2D(A8 target)") ||
        !check(producer->CreateRenderTargetView(target.ptr, nullptr, &rtv.ptr), "CreateRenderTargetView(A8)") ||
        !check(target->QueryInterface(__uuidof(IDXGIResource), reinterpret_cast<void **>(&resource.ptr)), "QueryInterface") ||
        !check(resource->GetSharedHandle(&handle), "GetSharedHandle") || !handle)
        return false;

    const FLOAT color[] = {1.0f, 0.5f, 0.0f, 64.0f / 255.0f};
    producer_context->ClearRenderTargetView(rtv.ptr, color);
    const bool clear_ok = sample(producer, producer_context, target.ptr, dxbc,
                                 "A8 render target clear", true, 64);
    if (!check(consumer->OpenSharedResource(handle, __uuidof(ID3D11Texture2D),
                                            reinterpret_cast<void **>(&imported.ptr)), "OpenSharedResource(A8 target)"))
        return false;
    const bool imported_ok = sample(consumer, consumer_context, imported.ptr, dxbc,
                                    "A8 render target imported", true, 64);
    return clear_ok && imported_ok;
}

int main(int argc, char **argv)
{
    if (argc != 3) {
        std::fprintf(stderr, "usage: %s <dxvk-d3d11.so> <sampling-compute.dxbc>\n", argv[0]);
        return 2;
    }
    std::ifstream shader_file(argv[2], std::ios::binary);
    const std::vector<char> dxbc((std::istreambuf_iterator<char>(shader_file)), {});
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib || dxbc.empty()) {
        std::fprintf(stderr, "Cannot read shader or load DXVK: %s\n", lib ? argv[2] : dlerror());
        return 2;
    }
    auto create = reinterpret_cast<PFN_D3D11_CREATE_DEVICE>(dlsym(lib, "D3D11CreateDevice"));
    if (!create)
        return 2;
    ComPtr<ID3D11Device> producer, consumer;
    ComPtr<ID3D11DeviceContext> producer_context, consumer_context;
    const D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
    if (!check(create(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, &level, 1,
                      D3D11_SDK_VERSION, &producer.ptr, nullptr, &producer_context.ptr), "Create producer") ||
        !check(create(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, &level, 1,
                      D3D11_SDK_VERSION, &consumer.ptr, nullptr, &consumer_context.ptr), "Create consumer"))
        return 2;
    const bool red_ok = test(producer.ptr, producer_context.ptr, consumer.ptr, consumer_context.ptr, dxbc, false);
    const bool alpha_ok = test(producer.ptr, producer_context.ptr, consumer.ptr, consumer_context.ptr, dxbc, true);
    const bool target_ok = test_alpha_target(producer.ptr, producer_context.ptr, consumer.ptr, consumer_context.ptr, dxbc);
    return !(red_ok && alpha_ok && target_ok);
}

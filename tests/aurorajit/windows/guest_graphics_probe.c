/* Probe the Windows graphics stack directly, using native ARM64 APIs. */
#include <stdint.h>
#include <stddef.h>
#include <vulkan/vulkan_core.h>

#define IMPORT __declspec(dllimport)
IMPORT void *LoadLibraryW(const uint16_t *name);
IMPORT void (*GetProcAddress(void *module, const char *name))(void);
IMPORT uint32_t GetLastError(void);
IMPORT void *GetStdHandle(int32_t which);
IMPORT int WriteFile(void *file, const void *data, uint32_t length, uint32_t *written, void *overlapped);
IMPORT __declspec(noreturn) void ExitProcess(uint32_t code);

typedef struct Guid {
    uint32_t a;
    uint16_t b, c;
    uint8_t d[8];
} Guid;

typedef struct DxgiDesc {
    uint16_t description[128];
    uint32_t vendor, device, subsystem, revision;
    size_t dedicated_video, dedicated_system, shared_system;
    uint32_t luid[2];
} DxgiDesc;

typedef struct DxgiDesc1 {
    DxgiDesc base;
    uint32_t flags;
} DxgiDesc1;

typedef void (*ComMethod)(void);
typedef struct ComObject { ComMethod *methods; } ComObject;
typedef int32_t (*GetAdapter)(ComObject *, ComObject **);
typedef int32_t (*GetDesc)(ComObject *, DxgiDesc *);
typedef int32_t (*QueryInterface)(ComObject *, const Guid *, ComObject **);
typedef uint32_t (*Release)(ComObject *);
typedef int32_t (*CreateFactory)(const Guid *, ComObject **);
typedef int32_t (*EnumAdapters1)(ComObject *, uint32_t, ComObject **);
typedef int32_t (*GetDesc1)(ComObject *, DxgiDesc1 *);
typedef int32_t (*CreateDevice)(ComObject *, uint32_t, void *, uint32_t, const uint32_t *,
                                uint32_t, uint32_t, ComObject **, uint32_t *, void *);

static void message(const char *text)
{
    uint32_t length = 0, written;
    while (text[length]) ++length;
    WriteFile(GetStdHandle(-11), text, length, &written, NULL);
}

static void hex(uint32_t number)
{
    char value[] = "0x00000000";
    for (unsigned i = 0; i < 8; ++i) {
        value[9 - i] = "0123456789ABCDEF"[number & 15];
        number >>= 4;
    }
    message(value);
}

static void description(const DxgiDesc *desc)
{
    char name[129];
    unsigned i = 0;
    for (; i < 128 && desc->description[i]; ++i)
        name[i] = desc->description[i] < 128 ? (char)desc->description[i] : '?';
    name[i] = 0;
    message(name);
    message(" vendor=");
    hex(desc->vendor);
    message(" device=");
    hex(desc->device);
}

static void dxgi_adapters(void)
{
    static const Guid factory1 = {0x770aae78, 0xf26f, 0x4dba, {0xa8,0x29,0x25,0x3c,0x83,0xd1,0xb3,0x87}};
    void *module = LoadLibraryW(L"dxgi.dll");
    CreateFactory create = module ? (CreateFactory)GetProcAddress(module, "CreateDXGIFactory1") : NULL;
    ComObject *factory = NULL;
    if (!create || create(&factory1, &factory) < 0) {
        message("DXGI factory unavailable\r\n");
        return;
    }
    for (uint32_t i = 0; i < 8; ++i) {
        ComObject *adapter = NULL;
        // IDXGIFactory1::EnumAdapters1 and IDXGIAdapter1::GetDesc1.
        if (((EnumAdapters1)factory->methods[12])(factory, i, &adapter) < 0) break;
        DxgiDesc1 desc;
        if (((GetDesc1)adapter->methods[10])(adapter, &desc) >= 0) {
            message("DXGI ");
            description(&desc.base);
            message(" flags=");
            hex(desc.flags);
            message(desc.flags & 2 ? " SOFTWARE\r\n" : "\r\n");
        }
        ((Release)adapter->methods[2])(adapter);
    }
    ((Release)factory->methods[2])(factory);
}

static void d3d_device(CreateDevice create, uint32_t driver, const char *label)
{
    static const Guid dxgi_device = {0x54ec77fa, 0x1377, 0x44e6, {0x8c,0x32,0x88,0xfd,0x5f,0x44,0xc8,0x4c}};
    uint32_t level = 0;
    ComObject *device = NULL;
    int32_t result = create(NULL, driver, NULL, 0, NULL, 0, 7, &device, &level, NULL);
    message(label);
    message(" hr=");
    hex((uint32_t)result);
    if (result >= 0 && device) {
        message(" feature=");
        hex(level);
        ComObject *dxgi = NULL, *adapter = NULL;
        if (((QueryInterface)device->methods[0])(device, &dxgi_device, &dxgi) >= 0) {
            if (((GetAdapter)dxgi->methods[7])(dxgi, &adapter) >= 0) {
                DxgiDesc desc;
                if (((GetDesc)adapter->methods[8])(adapter, &desc) >= 0) {
                    message(" ");
                    description(&desc);
                }
                ((Release)adapter->methods[2])(adapter);
            }
            ((Release)dxgi->methods[2])(dxgi);
        }
        ((Release)device->methods[2])(device);
    }
    message("\r\n");
}

static void vulkan_devices(void)
{
    void *module = LoadLibraryW(L"vulkan-1.dll");
    if (!module) {
        uint32_t error = GetLastError();
        message("Vulkan loader unavailable. Win32 error=");
        hex(error);
        message("\r\n");
        return;
    }
    PFN_vkGetInstanceProcAddr proc = (PFN_vkGetInstanceProcAddr)GetProcAddress(module, "vkGetInstanceProcAddr");
    PFN_vkCreateInstance create = proc ? (PFN_vkCreateInstance)proc(NULL, "vkCreateInstance") : NULL;
    if (!create) { message("Vulkan loader exports unavailable\r\n"); return; }
    VkApplicationInfo app = { .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_0 };
    VkInstanceCreateInfo info = { .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app };
    VkInstance instance = VK_NULL_HANDLE;
    VkResult result = create(&info, NULL, &instance);
    message("vkCreateInstance=");
    hex((uint32_t)result);
    message("\r\n");
    if (result != VK_SUCCESS) return;
    PFN_vkEnumeratePhysicalDevices enumerate = (PFN_vkEnumeratePhysicalDevices)proc(instance, "vkEnumeratePhysicalDevices");
    PFN_vkGetPhysicalDeviceProperties get = (PFN_vkGetPhysicalDeviceProperties)proc(instance, "vkGetPhysicalDeviceProperties");
    PFN_vkDestroyInstance destroy = (PFN_vkDestroyInstance)proc(instance, "vkDestroyInstance");
    VkPhysicalDevice devices[8];
    uint32_t count = 8;
    result = enumerate(instance, &count, devices);
    if (result == VK_SUCCESS || result == VK_INCOMPLETE) {
        if (!count) message("Vulkan reported zero devices\r\n");
        for (uint32_t i = 0; i < count; ++i) {
            VkPhysicalDeviceProperties props;
            get(devices[i], &props);
            message("Vulkan ");
            message(props.deviceName);
            message(" type=");
            hex(props.deviceType);
            message("\r\n");
        }
    } else {
        message("vkEnumeratePhysicalDevices=");
        hex((uint32_t)result);
        message("\r\n");
    }
    destroy(instance, NULL);
}

void entry(void)
{
    dxgi_adapters();
    void *d3d = LoadLibraryW(L"d3d11.dll");
    CreateDevice create = d3d ? (CreateDevice)GetProcAddress(d3d, "D3D11CreateDevice") : NULL;
    if (create) {
        d3d_device(create, 1, "D3D11 HARDWARE");
        d3d_device(create, 5, "D3D11 WARP");
    } else {
        message("D3D11 runtime unavailable\r\n");
    }
    vulkan_devices();
    ExitProcess(0);
}

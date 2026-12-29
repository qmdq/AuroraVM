/* Android Vulkan loader shim for the isolated Venus renderer process. */
#include "aurora_vulkan_hal.h"

#include <pthread.h>
#include <stdlib.h>

static AuroraVulkanHal *hal;
static pthread_once_t driver_once = PTHREAD_ONCE_INIT;

static void open_driver(void)
{
    const char *driver = getenv("AURORA_VENUS_DRIVER_PATH");
    if (!driver || driver[0] != '/') {
        fprintf(stderr, "Aurora Venus requires an absolute AURORA_VENUS_DRIVER_PATH\n");
        return;
    }
    void *library = dlopen(driver, RTLD_NOW | RTLD_LOCAL);
    if (!library) {
        fprintf(stderr, "Aurora Venus Vulkan HAL: %s\n", dlerror());
        return;
    }
    hal = aurora_open_vulkan_hal(library);
    if (!hal) dlclose(library);
}

static VKAPI_ATTR VkResult VKAPI_CALL enumerate_physical_devices(
    VkInstance instance, uint32_t *count, VkPhysicalDevice *devices)
{
    PFN_vkEnumeratePhysicalDevices enumerate =
        (PFN_vkEnumeratePhysicalDevices)hal->get_proc(instance, "vkEnumeratePhysicalDevices");
    VkResult result = enumerate(instance, count, devices);
    if (devices && (result == VK_SUCCESS || result == VK_INCOMPLETE)) {
        PFN_vkGetPhysicalDeviceProperties properties =
            (PFN_vkGetPhysicalDeviceProperties)hal->get_proc(instance, "vkGetPhysicalDeviceProperties");
        for (uint32_t i = 0; properties && i < *count; ++i) {
            VkPhysicalDeviceProperties device;
            properties(devices[i], &device);
            fprintf(stderr, "Aurora Venus physical device: %s vendor=0x%x driver=%u\n",
                    device.deviceName, device.vendorID, device.driverVersion);
        }
    }
    return result;
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetInstanceProcAddr(VkInstance instance, const char *name)
{
    pthread_once(&driver_once, open_driver);
    if (!hal || !hal->get_proc) return NULL;
    if (!strcmp(name, "vkCreateInstance")) return (PFN_vkVoidFunction)hal->create;
    if (!strcmp(name, "vkEnumerateInstanceExtensionProperties")) return (PFN_vkVoidFunction)hal->enumerate;
    if (instance && !strcmp(name, "vkEnumeratePhysicalDevices"))
        return (PFN_vkVoidFunction)enumerate_physical_devices;
    return hal->get_proc(instance, name);
}

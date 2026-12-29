#ifndef AURORA_VULKAN_HAL_H
#define AURORA_VULKAN_HAL_H

#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <vulkan/vulkan.h>

/* LP64 Android Vulkan HAL ABI. Only the common module prefix is needed.
 * See AOSP hardware/libhardware and frameworks/native/vulkan. */
struct AuroraHalModule;
typedef struct AuroraHalDevice {
    uint32_t tag, version;
    struct AuroraHalModule *module;
    uint64_t reserved[12];
    int (*close)(struct AuroraHalDevice *);
} AuroraHalDevice;

typedef struct AuroraHalMethods {
    int (*open)(const struct AuroraHalModule *, const char *, AuroraHalDevice **);
} AuroraHalMethods;

typedef struct AuroraHalModule {
    uint32_t tag;
    uint16_t module_version, hal_version;
    const char *id, *name, *author;
    AuroraHalMethods *methods;
} AuroraHalModule;

typedef struct AuroraVulkanHal {
    AuroraHalDevice device;
    PFN_vkEnumerateInstanceExtensionProperties enumerate;
    PFN_vkCreateInstance create;
    PFN_vkGetInstanceProcAddr get_proc;
} AuroraVulkanHal;

_Static_assert(sizeof(AuroraHalDevice) == 120, "LP64 hardware HAL device ABI");

static inline AuroraVulkanHal *aurora_open_vulkan_hal(void *library)
{
    AuroraHalModule *module = dlsym(library, "HMI");
    if (!module || !module->id || strcmp(module->id, "vulkan") ||
        !module->methods || !module->methods->open) {
        fprintf(stderr, "Library does not expose an Android Vulkan HAL\n");
        return NULL;
    }
    AuroraHalDevice *device = NULL;
    int status = module->methods->open(module, "vk0", &device);
    if (status || !device) {
        fprintf(stderr, "Vulkan HAL open=%d\n", status);
        return NULL;
    }
    return (AuroraVulkanHal *)device;
}

#endif

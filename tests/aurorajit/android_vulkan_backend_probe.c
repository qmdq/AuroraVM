/* Capability and shared-buffer probe for Android 3D virtualization backends. */
#define VK_USE_PLATFORM_ANDROID_KHR
#include <vulkan/vulkan.h>
#include "../../build-tools/aurora_vulkan_hal.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

static PFN_vkGetPhysicalDeviceExternalBufferProperties query_external_buffer;
static PFN_vkGetPhysicalDeviceImageFormatProperties2 query_image_format;
static PFN_vkGetPhysicalDeviceExternalSemaphoreProperties query_external_semaphore;
static PFN_vkGetPhysicalDeviceProperties query_device;
static PFN_vkEnumerateDeviceExtensionProperties enumerate_extensions;
static PFN_vkGetPhysicalDeviceQueueFamilyProperties query_queues;
static PFN_vkGetPhysicalDeviceMemoryProperties query_memory;
static PFN_vkCreateDevice create_device;
static PFN_vkGetDeviceProcAddr get_device_proc;

static int has_extension(const VkExtensionProperties *extensions, uint32_t count, const char *name)
{
    for (uint32_t i = 0; i < count; ++i)
        if (!strcmp(extensions[i].extensionName, name)) return 1;
    return 0;
}

static void buffer_caps(VkPhysicalDevice device, const char *name,
                        VkExternalMemoryHandleTypeFlagBits type, int available)
{
    if (!available) {
        printf("buffer %s unavailable\n", name);
        return;
    }
    VkPhysicalDeviceExternalBufferInfo info = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_BUFFER_INFO,
        .usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT |
                 VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
        .handleType = type,
    };
    VkExternalBufferProperties caps = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_BUFFER_PROPERTIES,
    };
    query_external_buffer(device, &info, &caps);
    VkExternalMemoryFeatureFlags features = caps.externalMemoryProperties.externalMemoryFeatures;
    printf("buffer %s import=%d export=%d dedicated=%d compatible=0x%x reexport=0x%x\n", name,
           !!(features & VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT),
           !!(features & VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT),
           !!(features & VK_EXTERNAL_MEMORY_FEATURE_DEDICATED_ONLY_BIT),
           caps.externalMemoryProperties.compatibleHandleTypes,
           caps.externalMemoryProperties.exportFromImportedHandleTypes);
}

static void ahb_image_caps(VkPhysicalDevice device)
{
    VkPhysicalDeviceExternalImageFormatInfo external = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_IMAGE_FORMAT_INFO,
        .handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID,
    };
    VkPhysicalDeviceImageFormatInfo2 info = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2,
        .pNext = &external,
        .format = VK_FORMAT_R8G8B8A8_UNORM,
        .type = VK_IMAGE_TYPE_2D,
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT |
                 VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT,
    };
    VkAndroidHardwareBufferUsageANDROID usage = {
        .sType = VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_USAGE_ANDROID,
    };
    VkExternalImageFormatProperties external_caps = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_IMAGE_FORMAT_PROPERTIES,
        .pNext = &usage,
    };
    VkImageFormatProperties2 result = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2,
        .pNext = &external_caps,
    };
    VkResult status = query_image_format(device, &info, &result);
    printf("AHB rgba8 optimal image result=%d", status);
    if (status == VK_SUCCESS) {
        VkExternalMemoryFeatureFlags features = external_caps.externalMemoryProperties.externalMemoryFeatures;
        printf(" import=%d export=%d dedicated=%d usage=0x%llx",
               !!(features & VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT),
               !!(features & VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT),
               !!(features & VK_EXTERNAL_MEMORY_FEATURE_DEDICATED_ONLY_BIT),
               (unsigned long long)usage.androidHardwareBufferUsage);
    }
    putchar('\n');
}

static void semaphore_caps(VkPhysicalDevice device, const char *name,
                           VkExternalSemaphoreHandleTypeFlagBits type)
{
    VkPhysicalDeviceExternalSemaphoreInfo info = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_SEMAPHORE_INFO,
        .handleType = type,
    };
    VkExternalSemaphoreProperties caps = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_SEMAPHORE_PROPERTIES,
    };
    query_external_semaphore(device, &info, &caps);
    printf("semaphore %s import=%d export=%d compatible=0x%x\n", name,
           !!(caps.externalSemaphoreFeatures & VK_EXTERNAL_SEMAPHORE_FEATURE_IMPORTABLE_BIT),
           !!(caps.externalSemaphoreFeatures & VK_EXTERNAL_SEMAPHORE_FEATURE_EXPORTABLE_BIT),
           caps.compatibleHandleTypes);
}

/* Exercise the host-visible buffer path used for Venus blobs. */
static int dma_buf_roundtrip(VkPhysicalDevice physical)
{
    const uint32_t pattern = 0x41555241;
    const VkDeviceSize size = 4096;
    uint32_t count = 0;
    query_queues(physical, &count, NULL);
    VkQueueFamilyProperties *queues = calloc(count, sizeof(*queues));
    if (!queues) return 0;
    query_queues(physical, &count, queues);
    uint32_t family = 0;
    while (family < count && !(queues[family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) ++family;
    free(queues);
    if (family == count) return 0;

    float priority = 1.0f;
    VkDeviceQueueCreateInfo queue_info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = family, .queueCount = 1, .pQueuePriorities = &priority,
    };
    const char *extensions[] = {
        VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
        VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME,
    };
    VkDeviceCreateInfo device_info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1, .pQueueCreateInfos = &queue_info,
        .enabledExtensionCount = 2, .ppEnabledExtensionNames = extensions,
    };
    VkDevice device = VK_NULL_HANDLE;
    VkResult result = create_device(physical, &device_info, NULL, &device);
    if (result != VK_SUCCESS) {
        printf("dma_buf test create device=%d\n", result);
        return 0;
    }

#define DEVICE_PROC(name) PFN_vk##name name = (PFN_vk##name)get_device_proc(device, "vk" #name)
    DEVICE_PROC(DestroyDevice);
    DEVICE_PROC(CreateBuffer);
    DEVICE_PROC(DestroyBuffer);
    DEVICE_PROC(GetBufferMemoryRequirements);
    DEVICE_PROC(AllocateMemory);
    DEVICE_PROC(FreeMemory);
    DEVICE_PROC(BindBufferMemory);
    DEVICE_PROC(GetMemoryFdKHR);
    DEVICE_PROC(GetMemoryFdPropertiesKHR);
    DEVICE_PROC(CreateCommandPool);
    DEVICE_PROC(DestroyCommandPool);
    DEVICE_PROC(AllocateCommandBuffers);
    DEVICE_PROC(BeginCommandBuffer);
    DEVICE_PROC(EndCommandBuffer);
    DEVICE_PROC(CmdFillBuffer);
    DEVICE_PROC(CmdPipelineBarrier);
    DEVICE_PROC(GetDeviceQueue);
    DEVICE_PROC(QueueSubmit);
    DEVICE_PROC(QueueWaitIdle);
    DEVICE_PROC(MapMemory);
    DEVICE_PROC(UnmapMemory);
#undef DEVICE_PROC

    VkBuffer buffers[2] = { VK_NULL_HANDLE, VK_NULL_HANDLE };
    VkDeviceMemory memory[2] = { VK_NULL_HANDLE, VK_NULL_HANDLE };
    VkCommandPool pool = VK_NULL_HANDLE;
    int fd = -1, imported_fd = -1;
    int ok = 0;
    const char *step = "resolve device commands";
    if (!DestroyDevice || !CreateBuffer || !DestroyBuffer || !GetBufferMemoryRequirements ||
        !AllocateMemory || !FreeMemory || !BindBufferMemory || !GetMemoryFdKHR ||
        !GetMemoryFdPropertiesKHR || !CreateCommandPool || !DestroyCommandPool ||
        !AllocateCommandBuffers || !BeginCommandBuffer || !EndCommandBuffer ||
        !CmdFillBuffer || !CmdPipelineBarrier || !GetDeviceQueue || !QueueSubmit ||
        !QueueWaitIdle || !MapMemory || !UnmapMemory) {
        result = VK_ERROR_INITIALIZATION_FAILED;
        goto done;
    }
#define CHECK(name, expression) do { step = name; result = (expression); if (result != VK_SUCCESS) goto done; } while (0)
    const VkExternalMemoryHandleTypeFlagBits type = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT;
    VkExternalMemoryBufferCreateInfo external = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO, .handleTypes = type,
    };
    VkBufferCreateInfo buffer_info = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .pNext = &external, .size = size,
        .usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT |
                 VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    CHECK("create source buffer", CreateBuffer(device, &buffer_info, NULL, &buffers[0]));
    CHECK("create imported buffer", CreateBuffer(device, &buffer_info, NULL, &buffers[1]));
    VkMemoryRequirements req;
    GetBufferMemoryRequirements(device, buffers[0], &req);
    VkPhysicalDeviceMemoryProperties props;
    query_memory(physical, &props);
    const VkMemoryPropertyFlags wanted = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    uint32_t index = 0;
    while (index < props.memoryTypeCount &&
           (!(req.memoryTypeBits & (1u << index)) ||
            (props.memoryTypes[index].propertyFlags & wanted) != wanted)) ++index;
    if (index == props.memoryTypeCount) {
        step = "find host-visible coherent memory";
        result = VK_ERROR_FEATURE_NOT_PRESENT;
        goto done;
    }
    VkExportMemoryAllocateInfo export = {
        .sType = VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO, .handleTypes = type,
    };
    VkMemoryAllocateInfo alloc = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .pNext = &export, .allocationSize = req.size, .memoryTypeIndex = index,
    };
    CHECK("allocate exportable memory", AllocateMemory(device, &alloc, NULL, &memory[0]));
    CHECK("bind exported memory", BindBufferMemory(device, buffers[0], memory[0], 0));
    VkMemoryGetFdInfoKHR fd_info = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_GET_FD_INFO_KHR,
        .memory = memory[0], .handleType = type,
    };
    CHECK("export DMA-BUF", GetMemoryFdKHR(device, &fd_info, &fd));
    VkMemoryFdPropertiesKHR fd_props = { .sType = VK_STRUCTURE_TYPE_MEMORY_FD_PROPERTIES_KHR };
    CHECK("query DMA-BUF memory type", GetMemoryFdPropertiesKHR(device, type, fd, &fd_props));
    if (!(fd_props.memoryTypeBits & (1u << index))) {
        step = "verify compatible import memory type";
        result = VK_ERROR_INVALID_EXTERNAL_HANDLE;
        goto done;
    }
    imported_fd = fcntl(fd, F_DUPFD_CLOEXEC, 0);
    if (imported_fd < 0) {
        step = "duplicate DMA-BUF";
        result = VK_ERROR_INVALID_EXTERNAL_HANDLE;
        goto done;
    }
    VkImportMemoryFdInfoKHR import = {
        .sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR, .handleType = type, .fd = imported_fd,
    };
    alloc.pNext = &import;
    CHECK("import DMA-BUF", AllocateMemory(device, &alloc, NULL, &memory[1]));
    imported_fd = -1;
    CHECK("bind imported memory", BindBufferMemory(device, buffers[1], memory[1], 0));

    VkCommandPoolCreateInfo pool_info = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .queueFamilyIndex = family,
    };
    CHECK("create command pool", CreateCommandPool(device, &pool_info, NULL, &pool));
    VkCommandBufferAllocateInfo commands = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = pool, .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1,
    };
    VkCommandBuffer command;
    CHECK("allocate command buffer", AllocateCommandBuffers(device, &commands, &command));
    VkCommandBufferBeginInfo begin = { .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
    CHECK("begin GPU fill", BeginCommandBuffer(command, &begin));
    CmdFillBuffer(command, buffers[0], 0, size, pattern);
    VkMemoryBarrier barrier = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
        .srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT, .dstAccessMask = VK_ACCESS_HOST_READ_BIT,
    };
    CmdPipelineBarrier(command, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                       0, 1, &barrier, 0, NULL, 0, NULL);
    CHECK("end GPU fill", EndCommandBuffer(command));
    VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &command,
    };
    VkQueue queue;
    GetDeviceQueue(device, family, 0, &queue);
    CHECK("submit GPU fill", QueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    CHECK("wait for GPU fill", QueueWaitIdle(queue));
    void *mapped = NULL;
    CHECK("map imported Vulkan buffer", MapMemory(device, memory[1], 0, size, 0, &mapped));
    ok = 1;
    for (unsigned i = 0; i < size / sizeof(uint32_t); ++i)
        if (((const uint32_t *)mapped)[i] != pattern) ok = 0;
    UnmapMemory(device, memory[1]);
    printf("dma_buf GPU fill / Vulkan import: %s pattern=0x%x\n", ok ? "pass" : "mismatch", pattern);

    void *shared = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (shared == MAP_FAILED) {
        printf("dma_buf POSIX mapping: %s\n", strerror(errno));
        ok = 0;
    } else {
        struct dma_buf_sync sync = { .flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ };
        if (ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) < 0) {
            printf("dma_buf CPU sync: %s\n", strerror(errno));
            ok = 0;
        } else {
            const uint32_t *words = shared;
            int matches = words[0] == pattern && words[size / sizeof(*words) - 1] == pattern;
            sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
            int synced = ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0;
            printf("dma_buf POSIX mapping / CPU sync: %s\n", matches && synced ? "pass" : "failed");
            ok &= matches && synced;
        }
        munmap(shared, size);
    }
done:
    if (result != VK_SUCCESS) printf("dma_buf test %s: Vulkan result=%d\n", step, result);
    if (pool) DestroyCommandPool(device, pool, NULL);
    for (unsigned i = 0; i < 2; ++i) {
        if (buffers[i]) DestroyBuffer(device, buffers[i], NULL);
        if (memory[i]) FreeMemory(device, memory[i], NULL);
    }
    if (imported_fd >= 0) close(imported_fd);
    if (fd >= 0) close(fd);
    if (DestroyDevice) DestroyDevice(device, NULL);
#undef CHECK
    return ok;
}

static int show_device(VkPhysicalDevice device)
{
    VkPhysicalDeviceProperties props;
    query_device(device, &props);
    printf("device=%s api=%u.%u.%u driver=%u vendor=0x%x\n", props.deviceName,
           VK_API_VERSION_MAJOR(props.apiVersion), VK_API_VERSION_MINOR(props.apiVersion),
           VK_API_VERSION_PATCH(props.apiVersion), props.driverVersion, props.vendorID);
    if (props.apiVersion < VK_API_VERSION_1_1) return 1;

    uint32_t count = 0;
    if (enumerate_extensions(device, NULL, &count, NULL) != VK_SUCCESS || !count)
        return 0;
    VkExtensionProperties *extensions = calloc(count, sizeof(*extensions));
    if (!extensions) return 0;
    VkResult status = enumerate_extensions(device, NULL, &count, extensions);
    if (status != VK_SUCCESS) {
        free(extensions);
        return 0;
    }
    const char *names[] = {
        VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
        VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME,
        VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME,
        VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME,
        VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME,
        VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME,
        VK_KHR_EXTERNAL_SEMAPHORE_FD_EXTENSION_NAME,
    };
    int supported[sizeof(names) / sizeof(names[0])];
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); ++i) {
        supported[i] = has_extension(extensions, count, names[i]);
        printf("extension %s=%s\n", names[i], supported[i] ? "yes" : "no");
    }
    free(extensions);
    buffer_caps(device, "opaque_fd", VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT, supported[0]);
    buffer_caps(device, "dma_buf", VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT, supported[1]);
    buffer_caps(device, "host_allocation", VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT, supported[4]);
    if (supported[5]) ahb_image_caps(device);
    if (supported[6]) {
        semaphore_caps(device, "opaque_fd", VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT);
        semaphore_caps(device, "sync_fd", VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_SYNC_FD_BIT);
    }
    return !supported[0] || !supported[1] || dma_buf_roundtrip(device);
}

static int probe(PFN_vkGetInstanceProcAddr get_proc, PFN_vkCreateInstance create)
{
    VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "AuroraVM Vulkan backend probe",
        .apiVersion = VK_API_VERSION_1_1,
    };
    VkInstanceCreateInfo info = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &app,
    };
    VkInstance instance = VK_NULL_HANDLE;
    VkResult status = create(&info, NULL, &instance);
    if (status != VK_SUCCESS) {
        fprintf(stderr, "vkCreateInstance=%d\n", status);
        return 1;
    }
    query_external_buffer = (PFN_vkGetPhysicalDeviceExternalBufferProperties)
        get_proc(instance, "vkGetPhysicalDeviceExternalBufferProperties");
    query_image_format = (PFN_vkGetPhysicalDeviceImageFormatProperties2)
        get_proc(instance, "vkGetPhysicalDeviceImageFormatProperties2");
    query_external_semaphore = (PFN_vkGetPhysicalDeviceExternalSemaphoreProperties)
        get_proc(instance, "vkGetPhysicalDeviceExternalSemaphoreProperties");
    query_device = (PFN_vkGetPhysicalDeviceProperties)get_proc(instance, "vkGetPhysicalDeviceProperties");
    enumerate_extensions = (PFN_vkEnumerateDeviceExtensionProperties)
        get_proc(instance, "vkEnumerateDeviceExtensionProperties");
    query_queues = (PFN_vkGetPhysicalDeviceQueueFamilyProperties)
        get_proc(instance, "vkGetPhysicalDeviceQueueFamilyProperties");
    query_memory = (PFN_vkGetPhysicalDeviceMemoryProperties)
        get_proc(instance, "vkGetPhysicalDeviceMemoryProperties");
    create_device = (PFN_vkCreateDevice)get_proc(instance, "vkCreateDevice");
    get_device_proc = (PFN_vkGetDeviceProcAddr)get_proc(instance, "vkGetDeviceProcAddr");
    PFN_vkEnumeratePhysicalDevices enumerate_devices = (PFN_vkEnumeratePhysicalDevices)
        get_proc(instance, "vkEnumeratePhysicalDevices");
    PFN_vkDestroyInstance destroy = (PFN_vkDestroyInstance)get_proc(instance, "vkDestroyInstance");
    if (!query_external_buffer || !query_image_format || !query_external_semaphore ||
        !query_device || !enumerate_extensions || !enumerate_devices || !destroy ||
        !query_queues || !query_memory || !create_device || !get_device_proc) {
        fprintf(stderr, "Could not load Vulkan 1.1 physical-device queries\n");
        if (destroy) destroy(instance, NULL);
        return 1;
    }
    uint32_t count = 0;
    status = enumerate_devices(instance, &count, NULL);
    VkPhysicalDevice *devices = status == VK_SUCCESS && count ? calloc(count, sizeof(*devices)) : NULL;
    int ok = 0;
    if (devices && enumerate_devices(instance, &count, devices) == VK_SUCCESS) {
        ok = 1;
        for (uint32_t i = 0; i < count; ++i) ok &= show_device(devices[i]);
    }
    free(devices);
    destroy(instance, NULL);
    return ok ? 0 : 1;
}

int main(int argc, char **argv)
{
    const char *nodes[] = { "/dev/dri/renderD128", "/dev/kgsl-3d0", "/dev/dma_heap/system" };
    for (size_t i = 0; i < sizeof(nodes) / sizeof(nodes[0]); ++i) {
        int fd = open(nodes[i], O_RDONLY | O_CLOEXEC);
        printf("open %s: %s\n", nodes[i], fd >= 0 ? "ok" : strerror(errno));
        if (fd >= 0) close(fd);
    }
    if (argc == 1) return probe(vkGetInstanceProcAddr, vkCreateInstance);
    if (argc != 2) {
        fprintf(stderr, "usage: %s [absolute-path-to-Android-Vulkan-HAL]\n", argv[0]);
        return 2;
    }
    void *library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!library) {
        fprintf(stderr, "dlopen: %s\n", dlerror());
        return 1;
    }
    AuroraVulkanHal *hal = aurora_open_vulkan_hal(library);
    int result = hal && hal->get_proc && hal->create ? probe(hal->get_proc, hal->create) : 1;
    if (hal && hal->device.close) hal->device.close(&hal->device);
    dlclose(library);
    return result;
}

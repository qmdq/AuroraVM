#define VK_USE_PLATFORM_ANDROID_KHR
#include <jni.h>
#include <android/hardware_buffer.h>
#include <android/hardware_buffer_jni.h>
#include <android/log.h>
#include <android/native_window.h>
#include <android/native_window_jni.h>
#include <vulkan/vulkan.h>
#include <stdint.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define AURORA_LOG_TAG "AuroraVulkan"
#define AURORA_MAX_FRAMES 2
#define GUEST_MAX_DRAWS 64
#define GUEST_PRESENT_BATCH 16

enum GuestTimingField {
    GUEST_FENCE_NS, GUEST_ACQUIRE_NS, GUEST_RECORD_NS, GUEST_SUBMIT_NS,
    GUEST_PRESENT_NS, GUEST_GPU_SEQUENCE, GUEST_GPU_NS, GUEST_TIMING_FIELDS
};

typedef struct GuestDraw {
    float vertices[3][4];
    float colors[3][4];
    uint32_t texels[4];
} GuestDraw;
_Static_assert(sizeof(GuestDraw) == 112, "Guest draw wire size");

typedef struct AuroraFrame {
    VkImage image;
    VkDeviceMemory memory;
    VkImageView view;
    AHardwareBuffer *ahb;
} AuroraFrame;

typedef struct AuroraRenderer {
    ANativeWindow *window;
    VkInstance instance;
    VkSurfaceKHR surface;
    VkPhysicalDevice physicalDevice;
    VkDevice device;
    VkQueue queue;
    uint32_t queueFamily;
    VkSwapchainKHR swapchain;
    VkFormat surfaceFormat;
    VkExtent2D extent;
    VkImage *swapImages;
    VkImageView *swapViews;
    VkFramebuffer *framebuffers;
    uint32_t imageCount;
    VkRenderPass renderPass;
    VkPipelineLayout pipelineLayout;
    VkPipeline pipeline;
    VkCommandPool commandPool;
    VkCommandBuffer *commands;
    VkDescriptorPool descriptorPool;
    VkDescriptorSet descriptorSet;
    VkSampler sampler;
    VkSemaphore acquire[AURORA_MAX_FRAMES];
    VkSemaphore complete[AURORA_MAX_FRAMES];
    VkSemaphore *guestComplete;
    VkFence fences[AURORA_MAX_FRAMES];
    AuroraFrame pending;
    uint32_t frameIndex;
    int foreignQueueFamily;
    int guestMode;
    VkQueryPool guestQueries;
    uint32_t guestQuerySequence[AURORA_MAX_FRAMES];
    uint32_t guestTimestampBits;
    float guestTimestampPeriod;
    PFN_vkGetPastPresentationTimingGOOGLE guestPastPresent;
} AuroraRenderer;

static int64_t monotonic_ns(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

static void guest_duration(jlong *timings, int field, int64_t *start) {
    if (!timings) return;
    int64_t end = monotonic_ns();
    timings[field] = end - *start;
    *start = end;
}

static void aurora_log(const char *message, VkResult result) {
    __android_log_print(ANDROID_LOG_ERROR, AURORA_LOG_TAG,
                        "%s: %d", message, (int)result);
}

static void destroy_swapchain(AuroraRenderer *r) {
    if (!r->device) return;
    for (uint32_t i = 0; i < r->imageCount; ++i) {
        if (r->commands && r->commands[i]) vkFreeCommandBuffers(r->device, r->commandPool, 1, &r->commands[i]);
        if (r->guestComplete && r->guestComplete[i]) vkDestroySemaphore(r->device, r->guestComplete[i], NULL);
        if (r->framebuffers && r->framebuffers[i]) vkDestroyFramebuffer(r->device, r->framebuffers[i], NULL);
        if (r->swapViews && r->swapViews[i]) vkDestroyImageView(r->device, r->swapViews[i], NULL);
    }
    free(r->framebuffers); r->framebuffers = NULL;
    free(r->swapViews); r->swapViews = NULL;
    free(r->swapImages); r->swapImages = NULL;
    free(r->commands); r->commands = NULL;
    free(r->guestComplete); r->guestComplete = NULL;
    if (r->swapchain) { vkDestroySwapchainKHR(r->device, r->swapchain, NULL); r->swapchain = VK_NULL_HANDLE; }
    r->imageCount = 0;
}

static void destroy_renderer(JNIEnv *env, jobject clazz, jlong handle) {
    (void)env; (void)clazz;
    AuroraRenderer *r = (AuroraRenderer *)(uintptr_t)handle;
    if (!r) return;
    if (r->device) vkDeviceWaitIdle(r->device);
    if (r->guestQueries) vkDestroyQueryPool(r->device, r->guestQueries, NULL);
    if (r->pending.image) {
        vkDestroyImageView(r->device, r->pending.view, NULL);
        vkDestroyImage(r->device, r->pending.image, NULL);
        vkFreeMemory(r->device, r->pending.memory, NULL);
        if (r->pending.ahb) AHardwareBuffer_release(r->pending.ahb);
    }
    destroy_swapchain(r);
    if (r->renderPass) vkDestroyRenderPass(r->device, r->renderPass, NULL);
    if (r->pipeline) vkDestroyPipeline(r->device, r->pipeline, NULL);
    if (r->pipelineLayout) vkDestroyPipelineLayout(r->device, r->pipelineLayout, NULL);
    if (r->commandPool) vkDestroyCommandPool(r->device, r->commandPool, NULL);
    if (r->descriptorPool) vkDestroyDescriptorPool(r->device, r->descriptorPool, NULL);
    if (r->sampler) vkDestroySampler(r->device, r->sampler, NULL);
    for (int i = 0; i < AURORA_MAX_FRAMES; ++i) {
        if (r->acquire[i]) vkDestroySemaphore(r->device, r->acquire[i], NULL);
        if (r->complete[i]) vkDestroySemaphore(r->device, r->complete[i], NULL);
        if (r->fences[i]) vkDestroyFence(r->device, r->fences[i], NULL);
    }
    if (r->device) vkDestroyDevice(r->device, NULL);
    if (r->surface) vkDestroySurfaceKHR(r->instance, r->surface, NULL);
    if (r->instance) vkDestroyInstance(r->instance, NULL);
    if (r->window) ANativeWindow_release(r->window);
    free(r);
}

static uint32_t memory_type(VkPhysicalDevice device, uint32_t bits,
                            VkMemoryPropertyFlags properties) {
    VkPhysicalDeviceMemoryProperties memory;
    vkGetPhysicalDeviceMemoryProperties(device, &memory);
    for (uint32_t i = 0; i < memory.memoryTypeCount; ++i) {
        if ((bits & (1u << i)) &&
            (memory.memoryTypes[i].propertyFlags & properties) == properties) return i;
    }
    return UINT32_MAX;
}

static int has_extensions(VkPhysicalDevice device, const char *const *names, uint32_t count) {
    uint32_t actual = 0;
    if (vkEnumerateDeviceExtensionProperties(device, NULL, &actual, NULL) != VK_SUCCESS || !actual) return 0;
    VkExtensionProperties *items = malloc(sizeof(*items) * actual);
    if (!items) return 0;
    if (vkEnumerateDeviceExtensionProperties(device, NULL, &actual, items) != VK_SUCCESS) {
        free(items); return 0;
    }
    int ok = 1;
    for (uint32_t i = 0; i < count && ok; ++i) {
        int found = 0;
        for (uint32_t j = 0; j < actual; ++j) {
            if (!strcmp(names[i], items[j].extensionName)) { found = 1; break; }
        }
        ok = found;
    }
    free(items);
    return ok;
}

static uint32_t graphics_queue(VkPhysicalDevice device, VkSurfaceKHR surface) {
    uint32_t count = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(device, &count, NULL);
    if (!count) return UINT32_MAX;
    VkQueueFamilyProperties *families = malloc(sizeof(*families) * count);
    if (!families) return UINT32_MAX;
    vkGetPhysicalDeviceQueueFamilyProperties(device, &count, families);
    uint32_t result = UINT32_MAX;
    for (uint32_t i = 0; i < count; ++i) {
        VkBool32 present = VK_FALSE;
        if ((families[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) &&
            vkGetPhysicalDeviceSurfaceSupportKHR(device, i, surface, &present) == VK_SUCCESS &&
            present) {
            result = i;
            break;
        }
    }
    free(families);
    return result;
}

static VkBool32 supports_format(VkPhysicalDevice device, VkSurfaceKHR surface,
                                VkFormat format, VkColorSpaceKHR space) {
    uint32_t count = 0;
    if (vkGetPhysicalDeviceSurfaceFormatsKHR(device, surface, &count, NULL) != VK_SUCCESS || !count) return VK_FALSE;
    VkSurfaceFormatKHR *formats = malloc(sizeof(*formats) * count);
    if (!formats) return VK_FALSE;
    vkGetPhysicalDeviceSurfaceFormatsKHR(device, surface, &count, formats);
    VkBool32 found = VK_FALSE;
    for (uint32_t i = 0; i < count; ++i) {
        if (formats[i].format == format && formats[i].colorSpace == space) { found = VK_TRUE; break; }
    }
    free(formats);
    return found;
}

static int create_swapchain(AuroraRenderer *r, int force) {
    VkSurfaceCapabilitiesKHR caps;
    if (vkGetPhysicalDeviceSurfaceCapabilitiesKHR(r->physicalDevice, r->surface, &caps) != VK_SUCCESS) return -1;
    int width = ANativeWindow_getWidth(r->window);
    int height = ANativeWindow_getHeight(r->window);
    if (width <= 0 || height <= 0) { width = (int)caps.currentExtent.width; height = (int)caps.currentExtent.height; }
    VkExtent2D extent = {
        .width = (uint32_t)width, .height = (uint32_t)height
    };
    extent.width = extent.width ? (extent.width < caps.minImageExtent.width ? caps.minImageExtent.width :
                                  (extent.width > caps.maxImageExtent.width ? caps.maxImageExtent.width : extent.width)) : caps.currentExtent.width;
    extent.height = extent.height ? (extent.height < caps.minImageExtent.height ? caps.minImageExtent.height :
                                    (extent.height > caps.maxImageExtent.height ? caps.maxImageExtent.height : extent.height)) : caps.currentExtent.height;
    if (caps.currentExtent.width != UINT32_MAX) extent = caps.currentExtent;
    if (!extent.width || !extent.height) return -1;
    if (!force && r->swapchain && extent.width == r->extent.width && extent.height == r->extent.height) return 0;

    vkDeviceWaitIdle(r->device);
    destroy_swapchain(r);
    uint32_t requested = caps.minImageCount + 1;
    if (caps.maxImageCount && requested > caps.maxImageCount) requested = caps.maxImageCount;
    VkSwapchainCreateInfoKHR info = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .surface = r->surface,
        .minImageCount = requested,
        .imageFormat = r->surfaceFormat,
        .imageColorSpace = VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,
        .imageExtent = extent,
        .imageArrayLayers = 1,
        .imageUsage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
        .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .preTransform = caps.currentTransform,
        .compositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR,
        .presentMode = VK_PRESENT_MODE_FIFO_KHR,
        .clipped = VK_TRUE,
    };
    if (vkCreateSwapchainKHR(r->device, &info, NULL, &r->swapchain) != VK_SUCCESS) return -1;
    if (vkGetSwapchainImagesKHR(r->device, r->swapchain, &r->imageCount, NULL) != VK_SUCCESS) return -1;
    r->swapImages = calloc(r->imageCount, sizeof(VkImage));
    r->swapViews = calloc(r->imageCount, sizeof(VkImageView));
    r->framebuffers = calloc(r->imageCount, sizeof(VkFramebuffer));
    r->commands = calloc(r->imageCount, sizeof(VkCommandBuffer));
    if (!r->swapImages || !r->swapViews || !r->framebuffers || !r->commands) return -1;
    if (r->guestMode) {
        r->guestComplete = calloc(r->imageCount, sizeof(VkSemaphore));
        if (!r->guestComplete) return -1;
    }
    uint32_t imageCount = r->imageCount;
    if (vkGetSwapchainImagesKHR(r->device, r->swapchain, &imageCount, r->swapImages) != VK_SUCCESS ||
        imageCount != r->imageCount) return -1;
    r->extent = extent;

    for (uint32_t i = 0; i < r->imageCount; ++i) {
        VkImageViewCreateInfo view = {
            .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
            .image = r->swapImages[i],
            .viewType = VK_IMAGE_VIEW_TYPE_2D,
            .format = r->surfaceFormat,
            .subresourceRange = { .aspectMask = VK_IMAGE_ASPECT_COLOR_BIT,
                                  .levelCount = 1, .layerCount = 1 },
        };
        if (vkCreateImageView(r->device, &view, NULL, &r->swapViews[i]) != VK_SUCCESS) return -1;
        VkFramebufferCreateInfo framebuffer = {
            .sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,
            .renderPass = r->renderPass,
            .attachmentCount = 1,
            .pAttachments = &r->swapViews[i],
            .width = extent.width,
            .height = extent.height,
            .layers = 1,
        };
        if (vkCreateFramebuffer(r->device, &framebuffer, NULL, &r->framebuffers[i]) != VK_SUCCESS) return -1;
    }
    for (uint32_t i = 0; i < r->imageCount; ++i) {
        VkCommandBufferAllocateInfo command = {
            .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
            .commandPool = r->commandPool,
            .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
            .commandBufferCount = 1,
        };
        if (vkAllocateCommandBuffers(r->device, &command, &r->commands[i]) != VK_SUCCESS) return -1;
        if (r->guestMode) {
            VkSemaphoreCreateInfo semaphore = { .sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
            if (vkCreateSemaphore(r->device, &semaphore, NULL, &r->guestComplete[i]) != VK_SUCCESS) return -1;
        }
    }
    return 0;
}

static int create_pipeline(AuroraRenderer *r) {
    VkAttachmentDescription color = {
        .format = r->surfaceFormat,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR,
        .storeOp = VK_ATTACHMENT_STORE_OP_STORE,
        .stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE,
        .stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        .finalLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
    };
    VkAttachmentReference reference = { .attachment = 0,
                                        .layout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL };
    VkSubpassDescription subpass = {
        .pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS,
        .colorAttachmentCount = 1,
        .pColorAttachments = &reference,
    };
    VkSubpassDependency dependency = {
        .srcSubpass = VK_SUBPASS_EXTERNAL,
        .dstSubpass = 0,
        .srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
        .dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
        .dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,
    };
    VkRenderPassCreateInfo renderInfo = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,
        .attachmentCount = 1,
        .pAttachments = &color,
        .subpassCount = 1,
        .pSubpasses = &subpass,
        .dependencyCount = 1,
        .pDependencies = &dependency,
    };
    if (vkCreateRenderPass(r->device, &renderInfo, NULL, &r->renderPass) != VK_SUCCESS) return -1;

    static const uint32_t vertexCode[] =
#include "aurora_vertex.h"
    ;
    static const uint32_t fragmentCode[] =
#include "aurora_fragment.h"
    ;
    static const uint32_t guestVertexCode[] =
#include "guest_gpu_vert.h"
    ;
    static const uint32_t guestFragmentCode[] =
#include "guest_gpu_frag.h"
    ;
    VkShaderModuleCreateInfo vertexInfo = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize = r->guestMode ? sizeof(guestVertexCode) : sizeof(vertexCode),
        .pCode = r->guestMode ? guestVertexCode : vertexCode,
    };
    VkShaderModuleCreateInfo fragmentInfo = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize = r->guestMode ? sizeof(guestFragmentCode) : sizeof(fragmentCode),
        .pCode = r->guestMode ? guestFragmentCode : fragmentCode,
    };
    VkShaderModule vertexModule, fragmentModule;
    if (vkCreateShaderModule(r->device, &vertexInfo, NULL, &vertexModule) != VK_SUCCESS) return -1;
    if (vkCreateShaderModule(r->device, &fragmentInfo, NULL, &fragmentModule) != VK_SUCCESS) {
        vkDestroyShaderModule(r->device, vertexModule, NULL); return -1;
    }

    VkPushConstantRange range = { .stageFlags = VK_SHADER_STAGE_VERTEX_BIT,
                                  .offset = 0, .size = sizeof(float) * 4 };
    if (r->guestMode) {
        range.stageFlags |= VK_SHADER_STAGE_FRAGMENT_BIT;
        range.size = sizeof(GuestDraw);
    }
    VkDescriptorSetLayoutBinding binding = {
        .binding = 0,
        .descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
        .descriptorCount = 1,
        .stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT,
    };
    VkDescriptorSetLayoutCreateInfo setInfo = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .bindingCount = 1,
        .pBindings = &binding,
    };
    VkDescriptorSetLayout setLayout = VK_NULL_HANDLE;
    VkResult result = VK_SUCCESS;
    if (!r->guestMode) {
        result = vkCreateDescriptorSetLayout(r->device, &setInfo, NULL, &setLayout);
    }
    VkPipelineLayoutCreateInfo layoutInfo = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .setLayoutCount = r->guestMode ? 0 : 1,
        .pSetLayouts = &setLayout,
        .pushConstantRangeCount = 1,
        .pPushConstantRanges = &range,
    };
    if (result == VK_SUCCESS) result = vkCreatePipelineLayout(r->device, &layoutInfo, NULL, &r->pipelineLayout);
    if (result != VK_SUCCESS) {
        vkDestroyShaderModule(r->device, vertexModule, NULL);
        vkDestroyShaderModule(r->device, fragmentModule, NULL);
        vkDestroyDescriptorSetLayout(r->device, setLayout, NULL);
        return -1;
    }

    VkPipelineShaderStageCreateInfo stages[2] = {
        { .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
          .stage = VK_SHADER_STAGE_VERTEX_BIT, .module = vertexModule, .pName = "main" },
        { .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
          .stage = VK_SHADER_STAGE_FRAGMENT_BIT, .module = fragmentModule, .pName = "main" },
    };
    VkPipelineVertexInputStateCreateInfo vertexInput = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO,
    };
    VkPipelineInputAssemblyStateCreateInfo assembly = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
        .topology = r->guestMode ? VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST : VK_PRIMITIVE_TOPOLOGY_TRIANGLE_STRIP,
    };
    VkPipelineViewportStateCreateInfo viewport = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
        .viewportCount = 1, .scissorCount = 1,
    };
    VkPipelineRasterizationStateCreateInfo raster = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
        .polygonMode = VK_POLYGON_MODE_FILL,
        .cullMode = VK_CULL_MODE_NONE,
        .frontFace = VK_FRONT_FACE_COUNTER_CLOCKWISE,
        .lineWidth = 1.0f,
    };
    VkPipelineMultisampleStateCreateInfo multisample = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
        .rasterizationSamples = VK_SAMPLE_COUNT_1_BIT,
    };
    VkPipelineColorBlendAttachmentState blendAttachment = {
        .colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT |
                          VK_COLOR_COMPONENT_B_BIT | VK_COLOR_COMPONENT_A_BIT,
    };
    VkPipelineColorBlendStateCreateInfo blend = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,
        .attachmentCount = 1, .pAttachments = &blendAttachment,
    };
    VkDynamicState dynamicStates[2] = { VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR };
    VkPipelineDynamicStateCreateInfo dynamic = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO,
        .dynamicStateCount = 2, .pDynamicStates = dynamicStates,
    };
    VkGraphicsPipelineCreateInfo pipelineInfo = {
        .sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,
        .stageCount = 2, .pStages = stages,
        .pVertexInputState = &vertexInput,
        .pInputAssemblyState = &assembly,
        .pViewportState = &viewport,
        .pRasterizationState = &raster,
        .pMultisampleState = &multisample,
        .pColorBlendState = &blend,
        .pDynamicState = &dynamic,
        .layout = r->pipelineLayout,
        .renderPass = r->renderPass,
    };
    result = vkCreateGraphicsPipelines(r->device, VK_NULL_HANDLE, 1,
                                                &pipelineInfo, NULL, &r->pipeline);
    vkDestroyShaderModule(r->device, vertexModule, NULL);
    vkDestroyShaderModule(r->device, fragmentModule, NULL);
    vkDestroyDescriptorSetLayout(r->device, setLayout, NULL);
    return result == VK_SUCCESS ? 0 : -1;
}

static jlong create_renderer(JNIEnv *env, jclass clazz, jobject jsurface, int guestMode,
                             int profile) {
    AuroraRenderer *r = calloc(1, sizeof(AuroraRenderer));
    if (!r) return 0;
    r->guestMode = guestMode;
    r->foreignQueueFamily = VK_QUEUE_FAMILY_IGNORED;
    r->window = ANativeWindow_fromSurface(env, jsurface);
    if (!r->window) { destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0; }

    const char *instanceExtensions[] = {
        VK_KHR_SURFACE_EXTENSION_NAME,
        VK_KHR_ANDROID_SURFACE_EXTENSION_NAME,
    };
    VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .apiVersion = VK_API_VERSION_1_1,
        .pApplicationName = "AuroraVM Vulkan present",
        .engineVersion = 1, .applicationVersion = 1,
    };
    VkInstanceCreateInfo instanceInfo = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &app,
        .enabledExtensionCount = 2,
        .ppEnabledExtensionNames = instanceExtensions,
    };
    VkAndroidSurfaceCreateInfoKHR surfaceInfo = {
        .sType = VK_STRUCTURE_TYPE_ANDROID_SURFACE_CREATE_INFO_KHR,
        .window = r->window,
    };
    VkResult surfaceResult = vkCreateInstance(&instanceInfo, NULL, &r->instance);
    if (surfaceResult == VK_SUCCESS)
        surfaceResult = vkCreateAndroidSurfaceKHR(r->instance, &surfaceInfo, NULL, &r->surface);
    if (surfaceResult != VK_SUCCESS) {
        aurora_log("Vulkan Android surface initialization", surfaceResult);
        destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
    }
    uint32_t deviceCount = 0;
    if (vkEnumeratePhysicalDevices(r->instance, &deviceCount, NULL) != VK_SUCCESS) deviceCount = 0;
    if (!deviceCount) { destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0; }
    VkPhysicalDevice *devices = malloc(sizeof(VkPhysicalDevice) * deviceCount);
    if (!devices || vkEnumeratePhysicalDevices(r->instance, &deviceCount, devices) != VK_SUCCESS) {
        free(devices);
        destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
    }
    const char *required[] = {
        VK_KHR_SWAPCHAIN_EXTENSION_NAME,
        VK_KHR_EXTERNAL_MEMORY_EXTENSION_NAME,
        VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
        VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME,
        VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME,
    };
    uint32_t extensionCount = guestMode ? 1 : sizeof(required) / sizeof(required[0]);
    for (uint32_t i = 0; i < deviceCount; ++i) {
        VkPhysicalDeviceProperties properties;
        vkGetPhysicalDeviceProperties(devices[i], &properties);
        if (guestMode && properties.deviceType != VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU &&
            properties.deviceType != VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) continue;
        uint32_t family = graphics_queue(devices[i], r->surface);
        if (family != UINT32_MAX && has_extensions(devices[i], required, extensionCount)) {
            r->physicalDevice = devices[i];
            r->queueFamily = family;
            r->foreignQueueFamily = VK_QUEUE_FAMILY_FOREIGN_EXT;
            break;
        }
    }
    free(devices);
    if (!r->physicalDevice) { destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0; }

    int presentTiming = profile &&
        has_extensions(r->physicalDevice, (const char *[]){ VK_GOOGLE_DISPLAY_TIMING_EXTENSION_NAME }, 1);
    const char *guestExtensions[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME, VK_GOOGLE_DISPLAY_TIMING_EXTENSION_NAME };
    float priority = 1.0f;
    VkDeviceQueueCreateInfo queueInfo = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = r->queueFamily,
        .queueCount = 1, .pQueuePriorities = &priority,
    };
    VkDeviceCreateInfo deviceInfo = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1, .pQueueCreateInfos = &queueInfo,
        .enabledExtensionCount = presentTiming ? 2 : extensionCount,
        .ppEnabledExtensionNames = guestMode ? guestExtensions : required,
    };
    if (vkCreateDevice(r->physicalDevice, &deviceInfo, NULL, &r->device) != VK_SUCCESS) {
        destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
    }
    if (supports_format(r->physicalDevice, r->surface, VK_FORMAT_B8G8R8A8_UNORM,
                        VK_COLOR_SPACE_SRGB_NONLINEAR_KHR)) {
        r->surfaceFormat = VK_FORMAT_B8G8R8A8_UNORM;
    } else if (supports_format(r->physicalDevice, r->surface, VK_FORMAT_R8G8B8A8_UNORM,
                               VK_COLOR_SPACE_SRGB_NONLINEAR_KHR)) {
        r->surfaceFormat = VK_FORMAT_R8G8B8A8_UNORM;
    } else {
        destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
    }
    vkGetDeviceQueue(r->device, r->queueFamily, 0, &r->queue);
    VkCommandPoolCreateInfo commandPool = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
        .queueFamilyIndex = r->queueFamily,
    };
    if (vkCreateCommandPool(r->device, &commandPool, NULL, &r->commandPool) != VK_SUCCESS ||
        create_pipeline(r) != 0 || create_swapchain(r, 1) != 0) {
        destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
    }
    if (!guestMode) {
    VkSamplerCreateInfo samplerInfo = {
        .sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
        .magFilter = VK_FILTER_LINEAR, .minFilter = VK_FILTER_LINEAR,
        .mipmapMode = VK_SAMPLER_MIPMAP_MODE_NEAREST,
        .addressModeU = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeV = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
    };
    if (vkCreateSampler(r->device, &samplerInfo, NULL, &r->sampler) != VK_SUCCESS) {
        destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
    }
    VkDescriptorPoolSize poolSize = { .type = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, .descriptorCount = 1 };
    VkDescriptorPoolCreateInfo poolInfo = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
        .maxSets = 1, .poolSizeCount = 1, .pPoolSizes = &poolSize,
    };
    if (vkCreateDescriptorPool(r->device, &poolInfo, NULL, &r->descriptorPool) != VK_SUCCESS) {
        destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
    }
    VkDescriptorSetLayout setLayout;
    VkDescriptorSetLayoutBinding binding = {
        .binding = 0, .descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
        .descriptorCount = 1, .stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT,
    };
    VkDescriptorSetLayoutCreateInfo setInfo = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .bindingCount = 1, .pBindings = &binding,
    };
    vkCreateDescriptorSetLayout(r->device, &setInfo, NULL, &setLayout);
    VkDescriptorSetAllocateInfo allocateInfo = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
        .descriptorPool = r->descriptorPool,
        .descriptorSetCount = 1, .pSetLayouts = &setLayout,
    };
    vkAllocateDescriptorSets(r->device, &allocateInfo, &r->descriptorSet);
    vkDestroyDescriptorSetLayout(r->device, setLayout, NULL);
    }
    for (int i = 0; i < AURORA_MAX_FRAMES; ++i) {
        VkSemaphoreCreateInfo semaphore = { .sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
        VkFenceCreateInfo fence = { .sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO,
                                    .flags = VK_FENCE_CREATE_SIGNALED_BIT };
        if (vkCreateSemaphore(r->device, &semaphore, NULL, &r->acquire[i]) != VK_SUCCESS ||
            (!guestMode && vkCreateSemaphore(r->device, &semaphore, NULL, &r->complete[i]) != VK_SUCCESS) ||
            vkCreateFence(r->device, &fence, NULL, &r->fences[i]) != VK_SUCCESS) {
            destroy_renderer(env, clazz, (jlong)(uintptr_t)r); return 0;
        }
    }
    VkPhysicalDeviceProperties properties;
    vkGetPhysicalDeviceProperties(r->physicalDevice, &properties);
    if (profile) {
        uint32_t queueCount = 0;
        vkGetPhysicalDeviceQueueFamilyProperties(r->physicalDevice, &queueCount, NULL);
        VkQueueFamilyProperties *queues = calloc(queueCount, sizeof(*queues));
        if (queues) {
            vkGetPhysicalDeviceQueueFamilyProperties(r->physicalDevice, &queueCount, queues);
            if (r->queueFamily < queueCount) r->guestTimestampBits = queues[r->queueFamily].timestampValidBits;
            free(queues);
        }
        r->guestTimestampPeriod = properties.limits.timestampPeriod;
        if (r->guestTimestampBits && r->guestTimestampPeriod > 0) {
            VkQueryPoolCreateInfo queries = {
                .sType = VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO,
                .queryType = VK_QUERY_TYPE_TIMESTAMP,
                .queryCount = 2 * AURORA_MAX_FRAMES,
            };
            if (vkCreateQueryPool(r->device, &queries, NULL, &r->guestQueries) != VK_SUCCESS)
                r->guestQueries = VK_NULL_HANDLE;
        }
        if (presentTiming)
            r->guestPastPresent = (PFN_vkGetPastPresentationTimingGOOGLE)
                vkGetDeviceProcAddr(r->device, "vkGetPastPresentationTimingGOOGLE");
        __android_log_print(ANDROID_LOG_INFO, AURORA_LOG_TAG,
                            "guest-profile driver=%u gpuTimestamps=%d presentTiming=%d",
                            properties.driverVersion, r->guestQueries != VK_NULL_HANDLE,
                            r->guestPastPresent != NULL);
    }
    __android_log_print(ANDROID_LOG_INFO, AURORA_LOG_TAG,
                        "%s device=%s api=%u queue=%u extent=%ux%u",
                        guestMode ? "guest-draw" : "present", properties.deviceName, properties.apiVersion,
                        r->queueFamily, r->extent.width, r->extent.height);
    return (jlong)(uintptr_t)r;
}

JNIEXPORT jlong JNICALL
Java_com_pxkf_qodroid_x11_VulkanPresent_nativeCreate(
        JNIEnv *env, jclass clazz, jobject surface) {
    return create_renderer(env, clazz, surface, 0, 0);
}

JNIEXPORT jlong JNICALL
Java_com_pxkf_qodroid_gpu_GuestGpuLabActivity_nativeCreate(
        JNIEnv *env, jobject activity, jobject surface, jboolean profile) {
    (void)activity;
    return create_renderer(env, NULL, surface, 1, profile);
}

JNIEXPORT void JNICALL
Java_com_pxkf_qodroid_gpu_GuestGpuLabActivity_nativeDestroy(
        JNIEnv *env, jobject activity, jlong handle) {
    destroy_renderer(env, activity, handle);
}

JNIEXPORT jboolean JNICALL
Java_com_pxkf_qodroid_gpu_GuestGpuLabActivity_nativeDraw(
        JNIEnv *env, jobject activity, jlong handle, jint rgba, jbyteArray payload,
        jint bytes, jint sequence, jlongArray profile) {
    (void)activity;
    AuroraRenderer *r = (AuroraRenderer *)(uintptr_t)handle;
    if (!r || !r->guestMode || !payload) return JNI_FALSE;
    if (bytes < 0 || bytes > (*env)->GetArrayLength(env, payload) ||
        (size_t)bytes > GUEST_MAX_DRAWS * sizeof(GuestDraw) ||
        (size_t)bytes % sizeof(GuestDraw)) return JNI_FALSE;
    uint32_t draws = bytes / sizeof(GuestDraw);
    GuestDraw frameData[GUEST_MAX_DRAWS];
    (*env)->GetByteArrayRegion(env, payload, 0, bytes, (jbyte *)frameData);
    if ((*env)->ExceptionCheck(env)) return JNI_FALSE;
    for (uint32_t i = 0; i < draws; ++i) {
        for (unsigned v = 0; v < 3; ++v) {
            for (unsigned c = 0; c < 4; ++c) {
                float vertex = frameData[i].vertices[v][c];
                float color = frameData[i].colors[v][c];
                if (!isfinite(vertex) || fabsf(vertex) > 4.0f ||
                    !isfinite(color) || color < 0.0f || color > 1.0f) return JNI_FALSE;
            }
        }
    }

    jlong values[GUEST_TIMING_FIELDS] = { 0 };
    jlong *timings = profile ? values : NULL;
    int64_t stageStart = timings ? monotonic_ns() : 0;
    uint32_t frame = r->frameIndex;
    VkResult result = vkWaitForFences(r->device, 1, &r->fences[frame], VK_TRUE, 1000000000);
    if (result != VK_SUCCESS) { aurora_log("guest fence wait", result); return JNI_FALSE; }
    guest_duration(timings, GUEST_FENCE_NS, &stageStart);
    uint32_t query = 2 * frame;
    if (timings && r->guestQueries && r->guestQuerySequence[frame]) {
        uint64_t ticks[2];
        if (vkGetQueryPoolResults(r->device, r->guestQueries, query, 2, sizeof(ticks),
                                  ticks, sizeof(ticks[0]), VK_QUERY_RESULT_64_BIT) == VK_SUCCESS) {
            uint64_t mask = UINT64_MAX >> (64 - r->guestTimestampBits);
            timings[GUEST_GPU_SEQUENCE] = r->guestQuerySequence[frame];
            timings[GUEST_GPU_NS] = (jlong)(((ticks[1] - ticks[0]) & mask) * (double)r->guestTimestampPeriod);
        }
        stageStart = monotonic_ns();
    }
    uint32_t imageIndex;
    result = vkAcquireNextImageKHR(r->device, r->swapchain, 250000000,
                                  r->acquire[frame], VK_NULL_HANDLE, &imageIndex);
    if (result != VK_SUCCESS && result != VK_SUBOPTIMAL_KHR) {
        aurora_log("guest acquire", result);
        return JNI_FALSE;
    }
    guest_duration(timings, GUEST_ACQUIRE_NS, &stageStart);
    VkCommandBuffer command = r->commands[imageIndex];
    VkCommandBufferBeginInfo begin = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    VkClearValue clear;
    for (unsigned c = 0; c < 4; ++c) clear.color.float32[c] = (((uint32_t)rgba >> (c * 8)) & 255) / 255.0f;
    VkRenderPassBeginInfo render = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,
        .renderPass = r->renderPass,
        .framebuffer = r->framebuffers[imageIndex],
        .renderArea = { .extent = r->extent },
        .clearValueCount = 1,
        .pClearValues = &clear,
    };
    if (vkResetCommandBuffer(command, 0) != VK_SUCCESS ||
        vkBeginCommandBuffer(command, &begin) != VK_SUCCESS) return JNI_FALSE;
    if (r->guestQueries) {
        vkCmdResetQueryPool(command, r->guestQueries, query, 2);
        vkCmdWriteTimestamp(command, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, r->guestQueries, query);
    }
    vkCmdBeginRenderPass(command, &render, VK_SUBPASS_CONTENTS_INLINE);
    VkViewport viewport = { .width = (float)r->extent.width, .height = (float)r->extent.height, .maxDepth = 1.0f };
    VkRect2D scissor = { .extent = r->extent };
    vkCmdSetViewport(command, 0, 1, &viewport);
    vkCmdSetScissor(command, 0, 1, &scissor);
    vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_GRAPHICS, r->pipeline);
    for (uint32_t i = 0; i < draws; ++i) {
        vkCmdPushConstants(command, r->pipelineLayout,
                           VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT,
                           0, sizeof(GuestDraw), &frameData[i]);
        vkCmdDraw(command, 3, 1, 0, 0);
    }
    vkCmdEndRenderPass(command);
    if (r->guestQueries)
        vkCmdWriteTimestamp(command, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, r->guestQueries, query + 1);
    if (vkEndCommandBuffer(command) != VK_SUCCESS ||
        vkResetFences(r->device, 1, &r->fences[frame]) != VK_SUCCESS) return JNI_FALSE;
    const VkSemaphore *complete = &r->guestComplete[imageIndex];
    VkPipelineStageFlags stage = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
    VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .waitSemaphoreCount = 1, .pWaitSemaphores = &r->acquire[frame], .pWaitDstStageMask = &stage,
        .commandBufferCount = 1, .pCommandBuffers = &command,
        .signalSemaphoreCount = 1, .pSignalSemaphores = complete,
    };
    guest_duration(timings, GUEST_RECORD_NS, &stageStart);
    result = vkQueueSubmit(r->queue, 1, &submit, r->fences[frame]);
    if (result != VK_SUCCESS) { aurora_log("guest submit", result); return JNI_FALSE; }
    r->guestQuerySequence[frame] = (uint32_t)sequence;
    guest_duration(timings, GUEST_SUBMIT_NS, &stageStart);
    VkPresentTimeGOOGLE presentTime = { .presentID = (uint32_t)sequence };
    VkPresentTimesInfoGOOGLE presentTimes = {
        .sType = VK_STRUCTURE_TYPE_PRESENT_TIMES_INFO_GOOGLE,
        .swapchainCount = 1, .pTimes = &presentTime,
    };
    VkPresentInfoKHR present = {
        .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
        .pNext = r->guestPastPresent ? &presentTimes : NULL,
        .waitSemaphoreCount = 1, .pWaitSemaphores = complete,
        .swapchainCount = 1, .pSwapchains = &r->swapchain, .pImageIndices = &imageIndex,
    };
    result = vkQueuePresentKHR(r->queue, &present);
    guest_duration(timings, GUEST_PRESENT_NS, &stageStart);
    if (timings) (*env)->SetLongArrayRegion(env, profile, 0, GUEST_TIMING_FIELDS, timings);
    r->frameIndex = (frame + 1) % AURORA_MAX_FRAMES;
    if (result != VK_SUCCESS && result != VK_SUBOPTIMAL_KHR) aurora_log("guest present", result);
    return result == VK_SUCCESS || result == VK_SUBOPTIMAL_KHR ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jint JNICALL
Java_com_pxkf_qodroid_gpu_GuestGpuLabActivity_nativePastPresent(
        JNIEnv *env, jobject activity, jlong handle, jlongArray output) {
    (void)activity;
    AuroraRenderer *r = (AuroraRenderer *)(uintptr_t)handle;
    if (!r || !r->guestPastPresent) return 0;
    VkPastPresentationTimingGOOGLE samples[GUEST_PRESENT_BATCH];
    uint32_t count = GUEST_PRESENT_BATCH;
    VkResult result = r->guestPastPresent(r->device, r->swapchain, &count, samples);
    if (result != VK_SUCCESS && result != VK_INCOMPLETE) return 0;
    jlong values[2 * GUEST_PRESENT_BATCH];
    for (uint32_t i = 0; i < count; ++i) {
        values[2 * i] = samples[i].presentID;
        values[2 * i + 1] = (jlong)samples[i].actualPresentTime;
    }
    (*env)->SetLongArrayRegion(env, output, 0, 2 * (jsize)count, values);
    return (jint)count;
}

JNIEXPORT void JNICALL
Java_com_pxkf_qodroid_x11_VulkanPresent_nativeDestroy(
        JNIEnv *env, jclass clazz, jlong handle) {
    destroy_renderer(env, clazz, handle);
}

JNIEXPORT jboolean JNICALL
Java_com_pxkf_qodroid_x11_VulkanPresent_nativePresent(
        JNIEnv *env, jclass clazz, jlong handle, jobject hardwareBuffer,
        jfloat dstX, jfloat dstY, jfloat dstW, jfloat dstH) {
    (void)clazz;
    AuroraRenderer *r = (AuroraRenderer *)(uintptr_t)handle;
    if (!r || !hardwareBuffer || !r->queue) return JNI_FALSE;
    AHardwareBuffer *ahb = AHardwareBuffer_fromHardwareBuffer(env, hardwareBuffer);
    if (!ahb) return JNI_FALSE;
    AHardwareBuffer_acquire(ahb);
    if (create_swapchain(r, 0) != 0) {
        AHardwareBuffer_release(ahb); return JNI_FALSE;
    }
    uint32_t frame = r->frameIndex;
    vkWaitForFences(r->device, 1, &r->fences[frame], VK_TRUE, UINT64_MAX);
    vkResetFences(r->device, 1, &r->fences[frame]);
    if (r->pending.image) {
        vkDestroyImageView(r->device, r->pending.view, NULL);
        vkDestroyImage(r->device, r->pending.image, NULL);
        vkFreeMemory(r->device, r->pending.memory, NULL);
        AHardwareBuffer_release(r->pending.ahb);
        memset(&r->pending, 0, sizeof(r->pending));
    }

    AHardwareBuffer_Desc desc;
    AHardwareBuffer_describe(ahb, &desc);
    VkAndroidHardwareBufferFormatPropertiesANDROID formatProperties = {
        .sType = VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_FORMAT_PROPERTIES_ANDROID,
    };
    VkAndroidHardwareBufferPropertiesANDROID ahbProperties = {
        .sType = VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_PROPERTIES_ANDROID,
        .pNext = &formatProperties,
    };
    PFN_vkGetAndroidHardwareBufferPropertiesANDROID getAhbProperties =
        (PFN_vkGetAndroidHardwareBufferPropertiesANDROID)vkGetDeviceProcAddr(
            r->device, "vkGetAndroidHardwareBufferPropertiesANDROID");
    if (!getAhbProperties ||
        getAhbProperties(r->device, ahb, &ahbProperties) != VK_SUCCESS) {
        AHardwareBuffer_release(ahb); return JNI_FALSE;
    }
    VkExternalMemoryImageCreateInfo external = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO,
        .handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID,
    };
    VkImageCreateInfo imageInfo = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .pNext = &external,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = VK_FORMAT_R8G8B8A8_UNORM,
        .extent = { .width = desc.width, .height = desc.height, .depth = 1 },
        .mipLevels = 1, .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = VK_IMAGE_USAGE_SAMPLED_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
    };
    AuroraFrame frameResource = { .ahb = ahb };
    if (vkCreateImage(r->device, &imageInfo, NULL, &frameResource.image) != VK_SUCCESS) {
        AHardwareBuffer_release(ahb); return JNI_FALSE;
    }
    VkMemoryRequirements requirements;
    vkGetImageMemoryRequirements(r->device, frameResource.image, &requirements);
    VkImportAndroidHardwareBufferInfoANDROID import = {
        .sType = VK_STRUCTURE_TYPE_IMPORT_ANDROID_HARDWARE_BUFFER_INFO_ANDROID,
        .buffer = ahb,
    };
    uint32_t type = memory_type(r->physicalDevice, requirements.memoryTypeBits & ahbProperties.memoryTypeBits, 0);
    if (type == UINT32_MAX) type = memory_type(r->physicalDevice, requirements.memoryTypeBits, 0);
    VkMemoryAllocateInfo allocateInfo = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = requirements.size,
        .memoryTypeIndex = type,
        .pNext = &import,
    };
    if (type == UINT32_MAX ||
        vkAllocateMemory(r->device, &allocateInfo, NULL, &frameResource.memory) != VK_SUCCESS ||
        vkBindImageMemory(r->device, frameResource.image, frameResource.memory, 0) != VK_SUCCESS) {
        vkDestroyImage(r->device, frameResource.image, NULL);
        AHardwareBuffer_release(ahb); return JNI_FALSE;
    }
    VkImageViewCreateInfo viewInfo = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
        .image = frameResource.image,
        .viewType = VK_IMAGE_VIEW_TYPE_2D,
        .format = VK_FORMAT_R8G8B8A8_UNORM,
        .subresourceRange = { .aspectMask = VK_IMAGE_ASPECT_COLOR_BIT,
                              .levelCount = 1, .layerCount = 1 },
    };
    if (vkCreateImageView(r->device, &viewInfo, NULL, &frameResource.view) != VK_SUCCESS) {
        vkDestroyImage(r->device, frameResource.image, NULL);
        vkFreeMemory(r->device, frameResource.memory, NULL);
        AHardwareBuffer_release(ahb); return JNI_FALSE;
    }

    uint32_t imageIndex;
    VkResult acquired = vkAcquireNextImageKHR(r->device, r->swapchain,
        UINT64_MAX, r->acquire[frame], VK_NULL_HANDLE, &imageIndex);
    if (acquired != VK_SUCCESS) {
        if (acquired == VK_ERROR_OUT_OF_DATE_KHR || acquired == VK_SUBOPTIMAL_KHR) create_swapchain(r, 1);
        vkDestroyImageView(r->device, frameResource.view, NULL);
        vkDestroyImage(r->device, frameResource.image, NULL);
        vkFreeMemory(r->device, frameResource.memory, NULL);
        AHardwareBuffer_release(ahb); return JNI_FALSE;
    }
    VkCommandBuffer command = r->commands[imageIndex % r->imageCount];
    vkResetCommandBuffer(command, 0);
    VkCommandBufferBeginInfo begin = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    VkClearValue clear = { .color = { .float32 = { 0.0f, 0.0f, 0.0f, 1.0f } } };
    VkRenderPassBeginInfo renderBegin = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,
        .renderPass = r->renderPass,
        .framebuffer = r->framebuffers[imageIndex],
        .renderArea = { .extent = r->extent },
        .clearValueCount = 1, .pClearValues = &clear,
    };
    if (vkBeginCommandBuffer(command, &begin) != VK_SUCCESS) return JNI_FALSE;
    vkCmdBeginRenderPass(command, &renderBegin, VK_SUBPASS_CONTENTS_INLINE);

    VkImageMemoryBarrier acquireBarrier = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
        .srcAccessMask = 0,
        .dstAccessMask = VK_ACCESS_SHADER_READ_BIT,
        .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        .newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
        .srcQueueFamilyIndex = (uint32_t)r->foreignQueueFamily,
        .dstQueueFamilyIndex = r->queueFamily,
        .image = frameResource.image,
        .subresourceRange = { .aspectMask = VK_IMAGE_ASPECT_COLOR_BIT,
                              .levelCount = 1, .layerCount = 1 },
    };
    vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                         VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, 0,
                         0, NULL, 0, NULL, 1, &acquireBarrier);
    VkDescriptorImageInfo descriptorImage = {
        .sampler = r->sampler,
        .imageView = frameResource.view,
        .imageLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
    };
    VkWriteDescriptorSet write = {
        .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
        .dstSet = r->descriptorSet,
        .dstBinding = 0,
        .descriptorCount = 1,
        .descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
        .pImageInfo = &descriptorImage,
    };
    vkUpdateDescriptorSets(r->device, 1, &write, 0, NULL);
    vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_GRAPHICS, r->pipeline);
    VkViewport viewport = { .width = (float)r->extent.width,
                            .height = (float)r->extent.height, .maxDepth = 1.0f };
    VkRect2D scissor = { .extent = r->extent };
    vkCmdSetViewport(command, 0, 1, &viewport);
    vkCmdSetScissor(command, 0, 1, &scissor);
    float push[4] = { dstX / r->extent.width, dstY / r->extent.height,
                      dstW / r->extent.width, dstH / r->extent.height };
    vkCmdPushConstants(command, r->pipelineLayout, VK_SHADER_STAGE_VERTEX_BIT,
                       0, sizeof(push), push);
    vkCmdBindDescriptorSets(command, VK_PIPELINE_BIND_POINT_GRAPHICS,
                            r->pipelineLayout, 0, 1, &r->descriptorSet, 0, NULL);
    vkCmdDraw(command, 4, 1, 0, 0);
    vkCmdEndRenderPass(command);
    VkImageMemoryBarrier releaseBarrier = acquireBarrier;
    releaseBarrier.srcAccessMask = VK_ACCESS_SHADER_READ_BIT;
    releaseBarrier.dstAccessMask = 0;
    releaseBarrier.oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    releaseBarrier.newLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    releaseBarrier.srcQueueFamilyIndex = r->queueFamily;
    releaseBarrier.dstQueueFamilyIndex = (uint32_t)r->foreignQueueFamily;
    vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,
                         VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0,
                         0, NULL, 0, NULL, 1, &releaseBarrier);
    vkEndCommandBuffer(command);

    VkPipelineStageFlags waitStage = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
    VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .waitSemaphoreCount = 1, .pWaitSemaphores = &r->acquire[frame],
        .pWaitDstStageMask = &waitStage,
        .commandBufferCount = 1, .pCommandBuffers = &command,
        .signalSemaphoreCount = 1, .pSignalSemaphores = &r->complete[frame],
    };
    if (vkQueueSubmit(r->queue, 1, &submit, r->fences[frame]) != VK_SUCCESS) return JNI_FALSE;
    VkPresentInfoKHR presentInfo = {
        .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
        .waitSemaphoreCount = 1, .pWaitSemaphores = &r->complete[frame],
        .swapchainCount = 1, .pSwapchains = &r->swapchain,
        .pImageIndices = &imageIndex,
    };
    VkResult presented = vkQueuePresentKHR(r->queue, &presentInfo);
    if (presented == VK_ERROR_OUT_OF_DATE_KHR) create_swapchain(r, 1);
    r->pending = frameResource;
    r->frameIndex = (frame + 1) % AURORA_MAX_FRAMES;
    return presented == VK_SUCCESS || presented == VK_SUBOPTIMAL_KHR ? JNI_TRUE : JNI_FALSE;
}

#include <jni.h>
#include <android/hardware_buffer.h>
#include <android/hardware_buffer_jni.h>
#include <string.h>
#include <stdlib.h>

typedef struct AhbFrame {
    AHardwareBuffer *buffer;
    uint32_t width;
    uint32_t height;
    uint32_t stride;
} AhbFrame;

typedef struct AhbRing {
    AhbFrame *frames;
    int count;
} AhbRing;

static void free_ring(JNIEnv *env, AhbRing *ring) {
    if (!ring) return;
    for (int i = 0; ring->frames && i < ring->count; ++i) {
        if (ring->frames[i].buffer) AHardwareBuffer_release(ring->frames[i].buffer);
    }
    free(ring->frames);
    free(ring);
}

JNIEXPORT jlong JNICALL
Java_com_pxkf_qodroid_x11_AhbFrameStore_nativeCreate(
        JNIEnv *env, jclass clazz, jint width, jint height, jint count) {
    (void)env; (void)clazz;
    if (width <= 0 || height <= 0 || count <= 0 || count > 4) return 0;
    AhbRing *ring = calloc(1, sizeof(AhbRing));
    if (!ring) return 0;
    ring->count = count;
    ring->frames = calloc((size_t)count, sizeof(AhbFrame));
    if (!ring->frames) { free_ring(env, ring); return 0; }

    AHardwareBuffer_Desc desc;
    memset(&desc, 0, sizeof(desc));
    desc.width = (uint32_t)width;
    desc.height = (uint32_t)height;
    desc.layers = 1;
    desc.format = AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM;
    desc.usage = AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN |
                 AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE;

    for (int i = 0; i < count; ++i) {
        if (AHardwareBuffer_allocate(&desc, &ring->frames[i].buffer) != 0) {
            free_ring(env, ring);
            return 0;
        }
        AHardwareBuffer_describe(ring->frames[i].buffer, &desc);
        ring->frames[i].width = desc.width;
        ring->frames[i].height = desc.height;
        ring->frames[i].stride = desc.stride;
    }
    return (jlong)(uintptr_t)ring;
}

JNIEXPORT void JNICALL
Java_com_pxkf_qodroid_x11_AhbFrameStore_nativeDestroy(
        JNIEnv *env, jclass clazz, jlong handle) {
    free_ring(env, (AhbRing *)(uintptr_t)handle);
}

JNIEXPORT jboolean JNICALL
Java_com_pxkf_qodroid_x11_AhbFrameStore_nativeWriteRect(
        JNIEnv *env, jclass clazz, jlong handle, jint index,
        jbyteArray source, jint sourceOffset, jint sourceStride,
        jint x, jint y, jint width, jint height) {
    (void)clazz;
    AhbRing *ring = (AhbRing *)(uintptr_t)handle;
    if (!ring || index < 0 || index >= ring->count || !ring->frames[index].buffer) return JNI_FALSE;
    AhbFrame *frame = &ring->frames[index];
    if (x < 0 || y < 0 || width <= 0 || height <= 0 ||
        x + width > (jint)frame->width || y + height > (jint)frame->height) return JNI_FALSE;
    jsize available = (*env)->GetArrayLength(env, source);
    if (sourceOffset < 0 ||
        (jlong)sourceOffset + (jlong)(height - 1) * sourceStride + (jlong)width * 4 > available) {
        return JNI_FALSE;
    }

    jbyte *bytes = (*env)->GetByteArrayElements(env, source, NULL);
    if (!bytes) return JNI_FALSE;
    void *mapped = NULL;
    int rc = AHardwareBuffer_lock(
        frame->buffer, AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN, -1, NULL, &mapped);
    if (rc != 0 || !mapped) {
        (*env)->ReleaseByteArrayElements(env, source, bytes, JNI_ABORT);
        return JNI_FALSE;
    }

    uint8_t *destination = (uint8_t *)mapped;
    const uint8_t *rows = (const uint8_t *)bytes + sourceOffset;
    for (int row = 0; row < height; ++row) {
        uint8_t *out = destination + (size_t)(y + row) * frame->stride + (size_t)x * 4;
        memcpy(out, rows + (size_t)row * sourceStride, (size_t)width * 4);
    }

    rc = AHardwareBuffer_unlock(frame->buffer, NULL);
    (*env)->ReleaseByteArrayElements(env, source, bytes, JNI_ABORT);
    return rc == 0 ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jobject JNICALL
Java_com_pxkf_qodroid_x11_AhbFrameStore_nativeWrap(
        JNIEnv *env, jclass clazz, jlong handle, jint index) {
    (void)clazz;
    AhbRing *ring = (AhbRing *)(uintptr_t)handle;
    if (!ring || index < 0 || index >= ring->count || !ring->frames[index].buffer) return NULL;
    return AHardwareBuffer_toHardwareBuffer(env, ring->frames[index].buffer);
}

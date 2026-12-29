package com.pxkf.qodroid.x11

import android.hardware.HardwareBuffer
import android.view.Surface

/**
 * Explicit Vulkan scanout. The AHardwareBuffer is imported as a sampled image;
 * scaling, channel swizzle and Surface composition run on the graphics queue.
 * No Bitmap, no CPU swizzle and no CPU scaling are used in this path.
 */
object VulkanPresent {
    init { System.loadLibrary("aurora_display") }

    external fun nativeCreate(surface: Surface): Long
    external fun nativePresent(
        handle: Long,
        buffer: HardwareBuffer,
        dstX: Float,
        dstY: Float,
        dstW: Float,
        dstH: Float,
    ): Boolean
    external fun nativeDestroy(handle: Long)
}

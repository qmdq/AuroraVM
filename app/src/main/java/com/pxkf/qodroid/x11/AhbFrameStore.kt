package com.pxkf.qodroid.x11

import android.graphics.Rect
import android.hardware.HardwareBuffer
import android.util.Log

/**
 * GPU-sampled AHardwareBuffers holding the MEMFD frame. QEMU's BGRX rows are
 * copied byte-for-byte (only alpha is forced opaque), so the CPU does no RGB
 * swizzle. The two-buffer ring lets RenderThread sample one buffer while the
 * decode thread fills the other. The GPU ColorFilter swaps R/B because public
 * AHardwareBuffer formats do not expose QEMU's native BGRX ordering.
 */
class AhbFrameStore(private val width: Int, private val height: Int) : AutoCloseable {
    private var handle: Long = try {
        nativeCreate(width, height, BUFFER_COUNT)
    } catch (e: Throwable) {
        android.util.Log.w(TAG, "AHardwareBuffer scanout unavailable", e)
        0L
    }
    private val dirty = Rect()
    private var hasDirty = false
    private var writeIndex = 0

    val available: Boolean get() = handle != 0L

    /** Called on the MEMFD decode thread; false falls back to the Bitmap path. */
    @Synchronized
    fun write(frame: MemfdFrame): Boolean {
        if (!available || frame.sourceBytes == null) return false
        if (frame.frameWidth != width || frame.frameHeight != height) return false
        val source = frame.sourceBytes
        repeat(BUFFER_COUNT) { index ->
            if (!nativeWriteRect(
                    handle, index, source, 0, frame.sourceStride,
                    frame.x, frame.y, frame.w, frame.h,
                )
            ) return false
        }
        writeIndex = (writeIndex + 1) % BUFFER_COUNT
        dirty.union(frame.x, frame.y, frame.x + frame.w, frame.y + frame.h)
        hasDirty = true
        return true
    }

    /** Called on the render thread; caller closes the returned HardwareBuffer. */
    @Synchronized
    fun take(frameWidth: Int, frameHeight: Int, fullRedraw: Boolean): AhbPresent? {
        if (!available || frameWidth != width || frameHeight != height) return null
        if (!hasDirty && !fullRedraw) return null
        val buffer = nativeWrap(handle, writeIndex) ?: return null
        val rect = if (hasDirty) dirty else Rect(0, 0, width, height)
        val hadDirty = hasDirty || fullRedraw
        dirty.setEmpty()
        hasDirty = false
        return AhbPresent(buffer, Rect(rect)).takeIf { hadDirty }
    }

    override fun close() {
        val old = handle
        handle = 0L
        if (old != 0L) nativeDestroy(old)
    }

    data class AhbPresent(val buffer: HardwareBuffer, val damage: Rect)

    private external fun nativeCreate(width: Int, height: Int, count: Int): Long
    private external fun nativeDestroy(handle: Long)
    private external fun nativeWriteRect(
        handle: Long,
        index: Int,
        source: ByteArray,
        sourceOffset: Int,
        sourceStride: Int,
        x: Int,
        y: Int,
        width: Int,
        height: Int,
    ): Boolean
    private external fun nativeWrap(handle: Long, index: Int): HardwareBuffer?

    companion object {
        private const val TAG = "AhbFrameStore"
        private const val BUFFER_COUNT = 2
        init { System.loadLibrary("aurora_display") }
    }
}

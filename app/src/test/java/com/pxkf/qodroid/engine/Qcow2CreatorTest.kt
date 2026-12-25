package com.pxkf.qodroid.engine

import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.nio.ByteBuffer
import java.nio.ByteOrder

class Qcow2CreatorTest {

    @get:Rule
    val tmp = TemporaryFolder()

    /** qcow2 v3 header fields by byte offset, read big-endian as the spec says. */
    private fun header(path: String): ByteBuffer = ByteBuffer.wrap(tmp.root.resolve(path).readBytes())
        .order(ByteOrder.BIG_ENDIAN)

    @Test
    fun defaultImageUsesExtendedL2WithMatchingL1Size() {
        val path = Qcow2Creator.create(tmp.newFile("a.qcow2").absolutePath, 64)
        val h = header("a.qcow2")
        assertEquals(0x514649fbL, h.getInt(0).toLong() and 0xffffffffL)
        assertEquals(3, h.getInt(4))
        assertEquals(16, h.getInt(20))
        assertEquals(64L shl 30, h.getLong(24))
        // 16-byte L2 entries: one L1 entry covers 64 KiB * 4096 = 256 MiB -> 256 entries.
        assertEquals(256, h.getInt(36))
        assertEquals(1L shl 4, h.getLong(72))   // incompatible: Extended L2 Entries
        assertEquals(0L, h.getLong(80))         // compatible: lazy refcounts off
    }

    @Test
    fun legacyLayoutMatchesQemuImgDefaults() {
        Qcow2Creator.create(tmp.newFile("b.qcow2").absolutePath, 64, extendedL2 = false, lazyRefcounts = true)
        val h = header("b.qcow2")
        // 8-byte entries: 64 KiB * 8192 = 512 MiB per L1 entry -> 128 entries for 64 GiB.
        assertEquals(128, h.getInt(36))
        assertEquals(0L, h.getLong(72))
        assertEquals(1L, h.getLong(80))         // compatible: lazy refcounts on
    }
}

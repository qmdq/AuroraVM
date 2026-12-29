package com.pxkf.qodroid.engine

import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class QemuWritableDriveTest {
    @get:Rule
    val tmp = TemporaryFolder()

    @Test
    fun `ramcache wraps the image format and file protocol for both drives`() {
        val qemu = tmp.newFile().apply { writeText("ramcache: closing with") }
        val config = VmConfig(
            ramCacheMode = "balanced",
            diskCache = "directsync",
            diskDiscard = "unmap",
            diskDetectZeroes = "unmap",
        )

        for ((format, id) in listOf("raw" to "drive1", "qcow2" to "drive4")) {
            val image = tmp.newFile("disk,image.$format")
            val filename = image.absolutePath.replace(",", ",,")
            assertEquals(
                "driver=ramcache,file.driver=$format,file.file.driver=file," +
                    "file.file.filename=$filename,file.file.aio=threads," +
                    "if=none,id=$id,cache=directsync,discard=unmap,detect-zeroes=unmap",
                QemuEngine.writableDriveSpec(qemu, image, id, config, "threads"),
            )
        }
    }

    @Test
    fun `disabled or unsupported ramcache uses the standard drive options`() {
        val supported = tmp.newFile().apply { writeText("ramcache: closing with") }
        val unsupported = tmp.newFile()
        val image = tmp.newFile("disk.raw")
        val config = VmConfig(diskCache = "writeback", diskDiscard = "ignore", diskDetectZeroes = "off")
        val expected = "file=${image.absolutePath.replace(",", ",,")},if=none,id=drive1," +
            "cache=writeback,aio=threads,discard=ignore,detect-zeroes=off,format=raw"

        assertEquals(
            expected,
            QemuEngine.writableDriveSpec(supported, image, "drive1", config.copy(ramCacheMode = "off"), "threads"),
        )
        assertEquals(
            expected,
            QemuEngine.writableDriveSpec(unsupported, image, "drive1", config.copy(ramCacheMode = "safe"), "threads"),
        )
    }
}

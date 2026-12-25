package com.pxkf.qodroid.engine

import java.io.File

internal object DesktopLabDisk {
    const val PACKAGE_NAME = "com.pxkf.qodroid.aurorajit"
    const val OVERLAY = "win11/Win11-ARM64.qcow2"
    const val STANDALONE = "win11/Win11-ARM64-standalone.img"
    const val INSTALL = "win11/setup-iso.raw"

    fun ownsPath(filesDir: File, path: String): Boolean =
        path == File(filesDir, OVERLAY).absolutePath ||
            path == File(filesDir, STANDALONE).absolutePath
}

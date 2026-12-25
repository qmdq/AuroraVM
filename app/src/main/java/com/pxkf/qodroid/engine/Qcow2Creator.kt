package com.pxkf.qodroid.engine

import java.io.File
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * Creates a minimal, spec-valid blank **qcow2 version 3** image without
 * shipping `qemu-img`.
 *
 * Why hand-rolled: `qemu-img` is not packaged in the APK and the Docker
 * pipeline that cross-builds QEMU is not runnable on-device, so creating a
 * qcow2 from scratch is the only option. A *blank* image only needs four
 * 64 KB clusters — header, L1 table, refcount table, refcount block — every
 * one of them mostly zeros, which the qcow2 v3 spec treats as "absent".
 * `RandomAccessFile.setLength` extends the file to four clusters; the data
 * clusters a real guest writes are allocated lazily by QEMU later.
 *
 * Layout produced (all big-endian, [CLUSTER_BITS]=16 → 64 KB clusters):
 * ```
 * cluster 0: header (112 bytes) + zero pad
 * cluster 1: L1 table (l1Size * 8 bytes, all zero — no L2 tables yet)
 * cluster 2: refcount table (entry 0 → cluster 3, rest zero)
 * cluster 3: refcount block (entries 0..3 = 1, rest zero)
 * ```
 * Each L1 entry covers one L2 table: 512 MB with 8-byte L2 entries, 256 MB
 * with the 16-byte entries of [extendedL2]. [l1Size] scales with the requested size.
 *
 * [extendedL2] turns on qcow2 sub-cluster allocation (incompatible feature bit
 * 4). Without it a 4 KiB guest write into a fresh 64 KiB cluster must write the
 * whole cluster, a 16x write amplification for Windows' 4K random writes; with
 * it only the touched 4 KiB sub-cluster is written. The option is a format
 * feature, not a durability trade.
 *
 * [lazyRefcounts] (compatible feature bit 0) defers refcount fsyncs to the
 * guest's next flush: fewer fsyncs while Windows installs, at the cost of
 * refcount drift after a host crash, which `qemu-img check -r leaks` repairs
 * without touching guest data. Off by default.
 */
object Qcow2Creator {

    private const val MAGIC = 0x514649fb            // "QFI\xfb"
    private const val VERSION = 3
    private const val CLUSTER_BITS = 16
    private const val CLUSTER_SIZE = 1 shl CLUSTER_BITS   // 65536
    private const val HEADER_LENGTH = 112
    private const val REFCOUNT_ORDER = 4                  // 2-byte refcount entries
    private const val REFCOUNT_TABLE_CLUSTERS = 1
    private const val INCOMPAT_EXTENDED_L2 = 1L shl 4
    private const val COMPAT_LAZY_REFCOUNTS = 1L shl 0

    /** Creates a blank qcow2 v3 image of [sizeGb] GB at [path], returns its absolute path. */
    fun create(path: String, sizeGb: Int, extendedL2: Boolean = true, lazyRefcounts: Boolean = false): String {
        val file = File(path)
        file.parentFile?.mkdirs()

        val sizeBytes = sizeGb.toLong() * 1024 * 1024 * 1024
        // One L1 entry covers one L2 table: cluster_size entries of 8 (or 16) bytes each.
        val l2EntryBytes = if (extendedL2) 16L else 8L
        val spanPerL1Entry = CLUSTER_SIZE * (CLUSTER_SIZE / l2EntryBytes)
        val l1Size = ceilDiv(sizeBytes, spanPerL1Entry).toInt().coerceAtLeast(1)

        val l1Offset = 1L * CLUSTER_SIZE
        val refcountTableOffset = 2L * CLUSTER_SIZE
        val refcountBlockOffset = 3L * CLUSTER_SIZE
        val totalClusters = 4L

        RandomAccessFile(file, "rw").use { raf ->
            // Big-endian: the qcow2 spec is network byte order throughout.
            val header = ByteBuffer.allocate(CLUSTER_SIZE).order(ByteOrder.BIG_ENDIAN)
            header.putInt(MAGIC)
            header.putInt(VERSION)
            header.putLong(0L)                    // backing_file_offset
            header.putInt(0)                      // backing_file_size
            header.putInt(CLUSTER_BITS)
            header.putLong(sizeBytes)             // virtual size
            header.putInt(0)                      // crypt_method
            header.putInt(l1Size)                 // l1_size
            header.putLong(l1Offset)              // l1_table_offset
            header.putLong(refcountTableOffset)   // refcount_table_offset
            header.putInt(REFCOUNT_TABLE_CLUSTERS)
            header.putInt(0)                      // nb_snapshots
            header.putLong(0L)                    // snapshots_offset
            header.putLong(if (extendedL2) INCOMPAT_EXTENDED_L2 else 0L)   // incompatible_features
            header.putLong(if (lazyRefcounts) COMPAT_LAZY_REFCOUNTS else 0L) // compatible_features
            header.putLong(0L)                    // autoclear_features
            header.putInt(REFCOUNT_ORDER)
            header.putInt(HEADER_LENGTH)
            // Rest of cluster 0 stays zero (padding + v3 additional fields).
            raf.write(header.array())

            // cluster 1: L1 table — all zeros (no L2 tables allocated yet).
            raf.write(ByteArray(CLUSTER_SIZE))

            // cluster 2: refcount table — point entry 0 at the refcount block.
            val refTable = ByteBuffer.allocate(CLUSTER_SIZE).order(ByteOrder.BIG_ENDIAN)
            refTable.putLong(refcountBlockOffset)
            raf.write(refTable.array())

            // cluster 3: refcount block — mark clusters 0..3 as used (refcount 1).
            val refBlock = ByteBuffer.allocate(CLUSTER_SIZE).order(ByteOrder.BIG_ENDIAN)
            for (i in 0 until totalClusters) refBlock.putShort(1)
            raf.write(refBlock.array())

            // Sparse-extend so the guest sees a full-size (but unbacked) disk;
            // QEMU allocates real data clusters on write.
            raf.setLength(totalClusters * CLUSTER_SIZE)
        }
        return file.absolutePath
    }

    private fun ceilDiv(a: Long, b: Long): Long = (a + b - 1) / b

    /**
     * Reads the **virtual size in GB** of a disk image file. For qcow2 that is
     * the header `size` field (offset 24, big-endian) - the size the guest
     * sees, independent of how much of the file is actually allocated. For
     * raw images it is the file length. Returns null when [path] is blank,
     * missing, or unreadable, so callers can fall back to a configured value.
     */
    fun readSizeGb(path: String): Int? {
        if (path.isBlank()) return null
        val file = File(path)
        if (!file.exists()) return null
        return try {
            val len = file.length()
            if (len < 8) return null
            RandomAccessFile(file, "r").use { raf ->
                val magic = raf.readInt()
                val bytes = if (magic == MAGIC) {
                    raf.seek(24)
                    raf.readLong()
                } else {
                    len
                }
                (bytes / (1024L * 1024L * 1024L)).toInt().coerceAtLeast(1)
            }
        } catch (e: Exception) {
            null
        }
    }
}

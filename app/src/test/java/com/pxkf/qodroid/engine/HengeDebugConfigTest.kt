package com.pxkf.qodroid.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HengeDebugConfigTest {
    @Test
    fun storageExperimentsDefaultToOff() {
        val config = HengeDebugConfig.parse(emptySequence())
        assertFalse(config.nvmeIothread)
        assertFalse(config.env.containsKey("AURORA_FILE_READ_NOWAIT"))
    }

    @Test
    fun cachedReadsAreIndependentOfIoThread() {
        val config = HengeDebugConfig.parse(sequenceOf(
            "AURORA_FILE_READ_NOWAIT=1",
            "NVME_IOTHREAD=0",
            "LD_PRELOAD=irrelevant",
        ))
        assertFalse(config.nvmeIothread)
        assertEquals(mapOf("AURORA_FILE_READ_NOWAIT" to "1"), config.env)
    }

    @Test
    fun ioThreadDoesNotChangeExistingEngineKnobs() {
        val config = HengeDebugConfig.parse(sequenceOf(
            "NVME_IOTHREAD=1 # dedicated queue thread",
            "JIT_MB=512",
            "STATS=2",
        ))
        assertTrue(config.nvmeIothread)
        assertEquals("henge,jit-mb=512,stats=2", config.accelArg)
        assertTrue(config.env.isEmpty())
    }

    @Test
    fun queueLimitAndAffinityCanBeComparedIndependently() {
        val config = HengeDebugConfig.parse(sequenceOf("NVME_IO_QUEUES=4", "NVME_IO_AFFINITY=0"))
        assertEquals(4, config.nvmeIoQueues)
        assertFalse(config.nvmeIoAffinity)
        assertFalse(config.nvmeIothread)
        assertEquals(null, HengeDebugConfig.parse(sequenceOf("NVME_IO_QUEUES=3")).nvmeIoQueues)
    }

    @Test
    fun ioWorkerCountAcceptsOnlySupportedMappings() {
        for (count in listOf(1, 2, 4)) {
            assertEquals(count, HengeDebugConfig.parse(sequenceOf("NVME_IO_THREADS=$count")).nvmeIoThreads)
        }
        assertEquals(null, HengeDebugConfig.parse(sequenceOf("NVME_IO_THREADS=3")).nvmeIoThreads)
    }

    @Test
    fun appIoThreadSelectionOverridesDebugConfigIncludingOff() {
        val config = HengeDebugConfig.parse(sequenceOf("NVME_IO_THREADS=4"))
        assertEquals(4, config.resolveNvmeIoThreads(null))
        assertEquals(0, config.resolveNvmeIoThreads(0))
        assertEquals(1, config.resolveNvmeIoThreads(1))
        assertEquals(2, config.resolveNvmeIoThreads(2))
        assertEquals(4, config.resolveNvmeIoThreads(3))
        assertEquals(0, HengeDebugConfig.DEFAULT.resolveNvmeIoThreads(null))
    }

}

// SPDX-License-Identifier: GPL-2.0-or-later
package com.pxkf.qodroid.engine

import org.junit.Assert.assertEquals
import org.junit.Test

class RuntimeAcceleratorTest {
    @Test fun `actual henge thread is recognized`() {
        assertEquals(RuntimeAccelerator.HENGE,
            RuntimeAcceleratorProbe.classify(listOf("qemu-system-aar", "CPU 0/Henge\n", "CPU 1/Henge")))
    }

    @Test fun `actual TCG is never labelled Henge`() {
        assertEquals(RuntimeAccelerator.TCG, RuntimeAcceleratorProbe.classify(listOf("CPU 0/TCG")))
        assertEquals(RuntimeAccelerator.TCG, RuntimeAcceleratorProbe.classify(listOf("ALL CPUs/TCG")))
    }

    @Test fun `mixed and unavailable evidence are not guessed`() {
        assertEquals(RuntimeAccelerator.MIXED, RuntimeAcceleratorProbe.classify(listOf("CPU 0/Henge", "CPU 1/TCG")))
        assertEquals(RuntimeAccelerator.UNKNOWN, RuntimeAcceleratorProbe.classify(listOf("Henge worker", "CPU 0/KVM")))
        assertEquals(RuntimeAccelerator.UNKNOWN, RuntimeAcceleratorProbe.read(null))
    }
}

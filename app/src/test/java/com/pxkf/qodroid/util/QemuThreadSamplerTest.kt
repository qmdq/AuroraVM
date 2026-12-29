package com.pxkf.qodroid.util

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class QemuThreadSamplerTest {
    @Test
    fun parsesStatWithSpacesAndClosingParenthesisInName() {
        val fields = MutableList(20) { "0" }
        fields[0] = "R"
        fields[11] = "83"
        fields[12] = "17"
        fields[19] = "1234"
        val stat = QemuThreadSampler.parseStat("123 (aux ) worker) " + fields.joinToString(" "))
        assertEquals(QemuThreadSampler.Stat("aux ) worker", 100, 1234), stat)
        assertNull(QemuThreadSampler.parseStat("123 (worker) R"))
    }
}

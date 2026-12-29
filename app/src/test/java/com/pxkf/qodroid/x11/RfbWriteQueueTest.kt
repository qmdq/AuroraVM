package com.pxkf.qodroid.x11

import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.ByteArrayOutputStream

class RfbWriteQueueTest {
    @Test
    fun adjacentHoverUsesLatestPositionWithoutCrossingOtherMessages() {
        val pending = ArrayDeque<() -> Unit>()
        val queue = RfbWriteQueue { pending.addLast(it) }
        val out = ByteArrayOutputStream()
        fun enqueue(byte: Int, hover: Boolean = false) = queue.submit(out, hover) { it.write(byte) }

        enqueue(1, hover = true)
        enqueue(2, hover = true)
        enqueue(3)
        enqueue(4, hover = true)
        enqueue(5, hover = true)
        enqueue(6)
        while (pending.isNotEmpty()) pending.removeFirst()()

        assertEquals(listOf<Byte>(2, 3, 5, 6), out.toByteArray().toList())
    }

    @Test
    fun hoverDoesNotCrossConnectionsOrReplaceASentEvent() {
        val pending = ArrayDeque<() -> Unit>()
        val queue = RfbWriteQueue { pending.addLast(it) }
        val first = ByteArrayOutputStream()
        val second = ByteArrayOutputStream()
        queue.submit(first, hover = true) { it.write(1) }
        queue.submit(second, hover = true) { it.write(2) }
        pending.removeFirst()()
        pending.removeFirst()()
        queue.submit(second, hover = true) { it.write(3) }
        pending.removeFirst()()
        assertEquals(listOf<Byte>(1), first.toByteArray().toList())
        assertEquals(listOf<Byte>(2, 3), second.toByteArray().toList())
    }
}

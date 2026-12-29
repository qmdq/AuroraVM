package com.pxkf.qodroid.x11

import java.io.OutputStream

/** Keeps key, button, wheel and protocol messages ordered. Only adjacent hover writes can merge. */
internal class RfbWriteQueue(private val dispatch: (() -> Unit) -> Unit) {
    private class Hover(val stream: OutputStream, var write: (OutputStream) -> Unit)

    private var tail: Hover? = null

    @Synchronized
    fun submit(stream: OutputStream, hover: Boolean = false, write: (OutputStream) -> Unit) {
        val queued = tail
        if (hover && queued?.stream === stream) {
            queued.write = write
            return
        }
        if (!hover) {
            tail = null
            dispatch { write(stream) }
            return
        }

        val entry = Hover(stream, write)
        tail = entry
        dispatch {
            val latest = synchronized(this) {
                if (tail === entry) tail = null
                entry.write
            }
            latest(stream)
        }
    }
}

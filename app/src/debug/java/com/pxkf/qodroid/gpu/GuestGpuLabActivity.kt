package com.pxkf.qodroid.gpu

import android.app.Activity
import android.os.Bundle
import android.util.AtomicFile
import android.util.Log
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/** Debug-only Vulkan command receiver reached through QEMU user networking. */
class GuestGpuLabActivity : Activity(), SurfaceHolder.Callback {
    private val worker = Executors.newSingleThreadExecutor()
    private lateinit var token: ByteArray
    private lateinit var tokenHex: String
    private lateinit var status: TextView
    private var profile = false
    private var reusePayload = false
    private var active: Session? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        profile = intent.getBooleanExtra("profile", false)
        reusePayload = intent.getBooleanExtra("reuse_payload", false)
        val supplied = intent.getStringExtra("token")
        token = if (supplied != null && supplied.matches(Regex("[0-9a-fA-F]{32}"))) {
            ByteArray(16) { supplied.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
        } else {
            ByteArray(16).also(SecureRandom()::nextBytes)
        }
        tokenHex = token.joinToString("") { "%02x".format(it.toInt() and 255) }
        status = TextView(this)
        val view = SurfaceView(this)
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(status)
            addView(view, LinearLayout.LayoutParams(-1, 0, 1f))
        })
        view.holder.addCallback(this)
    }

    override fun surfaceCreated(holder: SurfaceHolder) = Unit

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        surfaceDestroyed(holder)
        if (width <= 0 || height <= 0) return
        val surface = holder.surface
        val session = Session()
        active = session
        worker.execute { session.serve(surface) }
    }

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        active?.close()
        active = null
    }

    override fun onDestroy() {
        active?.close()
        active = null
        worker.shutdown()
        super.onDestroy()
    }

    private inner class Session {
        private val stopped = AtomicBoolean()
        @Volatile private var listener: ServerSocket? = null
        @Volatile private var client: Socket? = null

        fun close() {
            stopped.set(true)
            runCatching { listener?.close() }
            runCatching { client?.close() }
        }

        fun serve(surface: Surface) {
            if (stopped.get()) return
            try {
                System.loadLibrary("aurora_display")
                ServerSocket().use { server ->
                    listener = server
                    if (stopped.get()) return
                    server.reuseAddress = true
                    val loopback = InetAddress.getByAddress(byteArrayOf(127, 0, 0, 1))
                    server.bind(InetSocketAddress(loopback, PORT), 1)
                    show("Waiting for guest")
                    while (!stopped.get()) {
                        server.accept().use { peer ->
                            client = peer
                            if (stopped.get()) return
                            try {
                                receive(peer, surface)
                            } catch (_: IOException) {
                                if (!stopped.get()) show("Guest disconnected")
                            } finally {
                                client = null
                            }
                        }
                    }
                }
            } catch (error: IOException) {
                if (!stopped.get()) show(error.message ?: "GPU lab unavailable")
            } catch (_: LinkageError) {
                if (!stopped.get()) show("Vulkan renderer unavailable")
            } finally {
                listener = null
            }
        }

        private fun receive(peer: Socket, surface: Surface) {
            peer.soTimeout = 3000
            peer.tcpNoDelay = true
            val input = DataInputStream(peer.getInputStream().buffered())
            val output = DataOutputStream(peer.getOutputStream())
            val supplied = ByteArray(token.size).also { input.readFully(it) }
            if (!MessageDigest.isEqual(token, supplied)) return
            val renderer = nativeCreate(surface, profile)
            if (renderer == 0L) {
                show("Hardware Vulkan initialization failed")
                return
            }
            val reusable = if (reusePayload) ByteArray(MAX_TRIANGLES * DRAW_BYTES) else null
            val trace = if (profile) GuestTrace() else null
            try {
                var frames = 0L
                var previous = 0
                val started = System.nanoTime()
                while (!stopped.get()) {
                    val headerStart = if (trace != null) System.nanoTime() else 0L
                    if (input.readInt() != MAGIC || input.readInt() != VERSION) return
                    val sequence = input.readInt()
                    val clear = Integer.reverseBytes(input.readInt())
                    val count = input.readInt()
                    if (sequence <= previous || count !in 0..MAX_TRIANGLES) return
                    val bytes = count * DRAW_BYTES
                    val headerEnd = if (trace != null) System.nanoTime() else 0L
                    val payload = reusable ?: ByteArray(bytes)
                    input.readFully(payload, 0, bytes)
                    val payloadEnd = if (trace != null) System.nanoTime() else 0L
                    if (!nativeDraw(renderer, clear, payload, bytes, sequence, trace?.native)) {
                        show("Vulkan draw failed · reconnect to retry")
                        return
                    }
                    val drawEnd = if (trace != null) System.nanoTime() else 0L
                    output.writeInt(sequence)
                    if (trace != null) {
                        trace.frame(sequence, count, headerEnd - headerStart, payloadEnd - headerEnd,
                            drawEnd - payloadEnd, System.nanoTime() - drawEnd)
                        if (frames % 4L == 0L) trace.readPresents(renderer)
                    }
                    previous = sequence
                    frames++
                    if (frames == 1L || frames % 60L == 0L) {
                        val fps = frames * 1_000_000_000 / (System.nanoTime() - started).coerceAtLeast(1L)
                        show("Guest frames accepted $frames · $fps FPS")
                    }
                }
            } finally {
                try {
                    trace?.readPresents(renderer)
                } finally {
                    nativeDestroy(renderer)
                    trace?.save()
                }
            }
        }

        private fun show(message: String) {
            runOnUiThread {
                if (active === this) status.text = "$message · $PORT · $tokenHex"
            }
        }
    }

    private inner class GuestTrace {
        val native = LongArray(7)
        private val frames = LongArray(TRACE_LIMIT * (6 + native.size))
        private val presents = LongArray(TRACE_LIMIT * 2)
        private val presentBatch = LongArray(32)
        private var frameOffset = 0
        private var presentOffset = 0
        private var droppedFrames = 0
        private var droppedPresents = 0

        fun frame(sequence: Int, count: Int, header: Long, payload: Long, draw: Long, ack: Long) {
            if (frameOffset == frames.size) {
                droppedFrames++
                return
            }
            frames[frameOffset++] = sequence.toLong()
            frames[frameOffset++] = count.toLong()
            frames[frameOffset++] = header
            frames[frameOffset++] = payload
            frames[frameOffset++] = draw
            frames[frameOffset++] = ack
            native.copyInto(frames, frameOffset)
            frameOffset += native.size
        }

        fun readPresents(renderer: Long) {
            val length = 2 * nativePastPresent(renderer, presentBatch)
            val copied = minOf(length, presents.size - presentOffset)
            presentBatch.copyInto(presents, presentOffset, endIndex = copied)
            presentOffset += copied
            droppedPresents += (length - copied) / 2
        }

        fun save() {
            if (frameOffset == 0) return
            val file = AtomicFile(File(filesDir, "guest-gpu-lab.csv"))
            try {
                val stream = file.startWrite()
                try {
                    val writer = stream.bufferedWriter()
                    writer.appendLine("# dropped_frames=$droppedFrames,dropped_presents=$droppedPresents")
                    writer.appendLine("sequence,draws,header_ns,payload_ns,jni_ns,ack_ns,fence_ns,acquire_ns," +
                        "record_ns,submit_ns,present_call_ns,gpu_sequence,gpu_ns")
                    val columns = 6 + native.size
                    for (start in 0 until frameOffset step columns) {
                        for (index in start until start + columns) {
                            if (index > start) writer.append(',')
                            // A zero GPU sequence means no completed query in this slot.
                            if (index < start + columns - 2 || frames[start + columns - 2] != 0L) {
                                writer.append(frames[index].toString())
                            }
                        }
                        writer.newLine()
                    }
                    writer.appendLine("# displayed")
                    writer.appendLine("sequence,actual_present_ns")
                    for (start in 0 until presentOffset step 2) {
                        writer.appendLine("${presents[start]},${presents[start + 1]}")
                    }
                    writer.flush()
                    file.finishWrite(stream)
                    Log.i(TAG, "Saved ${frameOffset / columns} frames and ${presentOffset / 2} presents")
                } catch (error: IOException) {
                    file.failWrite(stream)
                    throw error
                }
            } catch (error: IOException) {
                Log.w(TAG, "Could not save GPU lab trace", error)
            }
        }
    }

    private external fun nativeCreate(surface: Surface, profile: Boolean): Long
    private external fun nativeDraw(
        handle: Long, clear: Int, payload: ByteArray, bytes: Int, sequence: Int, profile: LongArray?
    ): Boolean
    private external fun nativePastPresent(handle: Long, output: LongArray): Int
    private external fun nativeDestroy(handle: Long)

    private companion object {
        const val MAGIC = 0x51475055 // QGPU
        const val VERSION = 1
        const val PORT = 41987
        const val DRAW_BYTES = 112
        const val MAX_TRIANGLES = 64
        const val TRACE_LIMIT = 16384
        const val TAG = "GuestGpuLab"
    }
}

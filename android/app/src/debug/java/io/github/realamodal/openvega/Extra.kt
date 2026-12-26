package io.github.realamodal.openvega

import android.content.Context
import com.chaquo.python.PyObject
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import java.net.Socket
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** An emulator has no USB port. In test builds, the file "extra" in the app's folder names what is "plugged in" instead, and the port on the computer it is really on:
 *  "adapter 5000" or "board 5000". tests/phone does the rest. */
class Extra(private val context: Context) {
    private val said get() = File(context.filesDir, "extra").takeIf { it.isFile }?.readText()?.trim()?.split(" ")
    val kind get() = said?.get(0)
    private fun open() = Socket("10.0.2.2", said!![1].toInt()).apply { tcpNoDelay = true }  // the computer, as an emulator sees it

    fun line(): Any = Line(open())
    fun frames(heard: PyObject): Any = Frames(open(), heard)

    class Line(private val link: Socket) {
        private val waiting = LinkedBlockingQueue<ByteArray>()
        @Volatile private var over = false

        init {
            Thread {
                val room = ByteArray(16384)
                try { while (true) { val size = link.getInputStream().read(room); if (size < 0) break; waiting.put(room.copyOf(size)) } } catch (_: IOException) {}
                over = true
                waiting.put(ByteArray(0))
            }.start()
        }

        fun read(milliseconds: Int): ByteArray {
            val first = waiting.poll(milliseconds.toLong(), TimeUnit.MILLISECONDS)
            if (first == null || first.isEmpty()) if (over) throw IOException("The USB connection stopped.") else return ByteArray(0)
            return first
        }

        fun write(data: ByteArray): Int { link.getOutputStream().write(data); return data.size }
        fun close() = link.close()
    }

    /** Each frame with its size in front. A size of 0 or 1 is the cable, out or in. */
    class Frames(private val link: Socket, heard: PyObject) {
        private val out = DataOutputStream(link.getOutputStream())

        init {
            Thread {
                val into = DataInputStream(link.getInputStream())
                try { while (true) heard.call(ByteArray(into.readUnsignedShort()).also(into::readFully)) } catch (_: IOException) {}
            }.start()
        }

        @Synchronized fun write(frame: ByteArray) { out.writeShort(frame.size); out.write(frame) }
        @Synchronized fun cable(on: Boolean) { out.writeShort(if (on) 1 else 0) }
        fun address(wanted: String) = wanted
        fun close() = link.close()
    }
}

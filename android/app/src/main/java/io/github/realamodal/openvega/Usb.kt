package io.github.realamodal.openvega

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import android.hardware.usb.UsbRequest
import androidx.core.content.ContextCompat
import com.chaquo.python.PyObject
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.nio.ByteBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** What is plugged into the phone. openvega/system/android.py asks for it by these names. */
class Usb(private val context: Context, private val changed: () -> Unit) {
    private val manager = context.getSystemService(UsbManager::class.java)
    private val asked = context.packageName + ".USB"
    @Volatile private var answer: CountDownLatch? = null
    private val extra = Extra(context)

    init {
        val about = IntentFilter(asked).apply { addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED); addAction(UsbManager.ACTION_USB_DEVICE_DETACHED) }
        ContextCompat.registerReceiver(context, object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                answer?.countDown()
                changed()
            }
        }, about, ContextCompat.RECEIVER_NOT_EXPORTED)
    }

    private fun devices() = manager.deviceList.values.sortedBy { it.deviceName }
    private fun isBoard(d: UsbDevice) = d.vendorId == 0x1a86 && ecm(d) == null && (0 until d.interfaceCount).any { d.getInterface(it).interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }
    private fun isAdapter(d: UsbDevice) = isAsix(d) || ecm(d) != null
    private fun isAsix(d: UsbDevice) = d.vendorId == 0x0b95 && d.productId == 0x1790
    private fun name(d: UsbDevice) = "usb-%04x-%04x".format(d.vendorId, d.productId)  // the same after it is plugged in again
    private fun find(name: String) = devices().find { name(it) == name } ?: throw IOException("It was unplugged.")

    fun boards() = JSONArray(devices().filter(::isBoard).map(::name).distinct() + listOf("board").filter { it == extra.kind }).toString()

    fun adapters() = JSONArray(devices().filter(::isAdapter).distinctBy(::name).map {
        JSONObject().put("name", name(it)).put("made", listOfNotNull(it.manufacturerName?.substringBefore(' '), it.productName).joinToString(" "))
    } + listOf("adapter").filter { it == extra.kind }.map { JSONObject().put("name", it).put("made", "") }).toString()

    fun allowed(name: String) = name == extra.kind || devices().find { name(it) == name }?.let(manager::hasPermission) ?: false

    /** Android asks in its own window. What was answered comes in as a change. */
    fun ask(name: String) {
        val intent = PendingIntent.getBroadcast(context, 0, Intent(asked).setPackage(context.packageName), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE)
        manager.requestPermission(find(name), intent)
    }

    private fun open(name: String): Pair<UsbDevice, UsbDeviceConnection> {
        if (!allowed(name)) {
            val waiting = CountDownLatch(1).also { answer = it }
            ask(name)
            waiting.await(60, TimeUnit.SECONDS)
            answer = null
            if (!allowed(name)) throw IOException("Permission refused.")
        }
        val device = find(name)
        return device to (manager.openDevice(device) ?: throw IOException("It could not be opened."))
    }

    fun line(name: String, speed: Int): Any = if (name == extra.kind) extra.line() else open(name).let { (device, link) -> Line(device, link, speed) }

    fun frames(name: String, heard: PyObject): Any {
        if (name == extra.kind) return extra.frames(heard)
        val (device, link) = open(name)
        val made = if (isAsix(device)) Asix(device, link, heard) else Ecm(device, link, ecm(device)!!, heard)
        cables[name] = made
        return made
    }

    private val cables = HashMap<String, Frames>()
    fun cable(name: String) = cables[name]?.up ?: false

    /** Something with one way in and one way out, read all the time beside everything else. */
    abstract class Pipe(protected val link: UsbDeviceConnection, private val size: Int) {
        protected lateinit var into: UsbEndpoint
        protected lateinit var out: UsbEndpoint
        @Volatile protected var over = false

        protected fun ends(part: UsbInterface) {
            for (n in 0 until part.endpointCount) part.getEndpoint(n).let { if (it.type == UsbConstants.USB_ENDPOINT_XFER_BULK) if (it.direction == UsbConstants.USB_DIR_IN) into = it else out = it }
        }

        protected fun claim(part: UsbInterface) {
            if (!link.claimInterface(part, true)) throw IOException("Another app is using it.")  // true: take it from Android itself
        }

        protected fun listen(heard: (ByteArray, Int) -> Unit) {
            Thread({
                val requests = List(4) { UsbRequest().apply { initialize(link, into); clientData = ByteBuffer.allocate(size) } }
                requests.forEach { queue(it) }
                while (!over) {
                    val done = link.requestWait() ?: break  // gone
                    if (done.endpoint !== into && done.endpoint?.address != into.address) continue
                    val data = done.clientData as ByteBuffer
                    if (data.position() > 0) heard(data.array(), data.position())
                    if (!queue(done)) break
                }
                gone()
            }, "USB").apply { isDaemon = true }.start()
        }

        @Suppress("DEPRECATION")
        private fun queue(request: UsbRequest): Boolean {
            val data = request.clientData as ByteBuffer
            data.clear()
            return if (android.os.Build.VERSION.SDK_INT >= 26) request.queue(data) else request.queue(data, minOf(size, 16384))
        }

        protected open fun gone() { over = true }

        open fun close() {
            over = true
            link.close()
        }
    }

    /** A serial line, the standard way (CDC ACM). */
    class Line(device: UsbDevice, link: UsbDeviceConnection, speed: Int) : Pipe(link, 16384) {
        private val waiting = LinkedBlockingQueue<ByteArray>()

        init {
            val parts = (0 until device.interfaceCount).map(device::getInterface)
            val data = parts.first { it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }
            val control = parts.find { it.interfaceClass == UsbConstants.USB_CLASS_COMM }
            control?.let(::claim)
            claim(data)
            ends(data)
            val about = ByteBuffer.allocate(7).order(java.nio.ByteOrder.LITTLE_ENDIAN).putInt(speed).put(0).put(0).put(8).array()  // 1 stop bit, no parity, 8 bits
            link.controlTransfer(0x21, 0x20, 0, control?.id ?: 0, about, 7, 1000)
            link.controlTransfer(0x21, 0x22, 3, control?.id ?: 0, null, 0, 1000)  // both of its lines on, as Linux has them, so the board doesn't restart
            listen { bytes, size -> waiting.put(bytes.copyOf(size)) }
        }

        fun read(milliseconds: Int): ByteArray {
            val first = waiting.poll(milliseconds.toLong(), TimeUnit.MILLISECONDS)
            if (first == null || first.isEmpty()) if (over) throw IOException("The USB connection stopped.") else return ByteArray(0)
            return first
        }

        fun write(data: ByteArray): Int {
            val sent = link.bulkTransfer(out, data, data.size, 5000)
            if (sent < 0) throw IOException("The USB connection stopped.")
            return sent
        }

        override fun gone() {
            super.gone()
            waiting.put(ByteArray(0))
        }
    }

    /** An Ethernet adapter, as whole frames. */
    abstract class Frames(link: UsbDeviceConnection, size: Int, private val heard: PyObject) : Pipe(link, size) {
        @Volatile var up = false
            protected set

        protected fun give(data: ByteArray, at: Int, size: Int) { heard.call(data.copyOfRange(at, at + size)) }
        abstract fun write(frame: ByteArray)
        /** Take the cable away for a stick, or put it back. */
        abstract fun cable(on: Boolean)
        /** The hardware address sticks see: the one that is asked for, or its own when it takes no other. */
        abstract fun address(wanted: String): String

        override fun gone() {
            super.gone()
            up = false
        }
    }

    companion object {
        /** The way an adapter offers that every system knows (CDC ECM), if it does: which of its configurations, and the two parts of it. */
        class Standard(val configuration: Int, val control: UsbInterface, val data: List<UsbInterface>, val address: Int)

        fun ecm(d: UsbDevice): Standard? {
            for (c in 0 until d.configurationCount) {
                val whole = d.getConfiguration(c)
                val parts = (0 until whole.interfaceCount).map(whole::getInterface)
                val control = parts.find { it.interfaceClass == UsbConstants.USB_CLASS_COMM && it.interfaceSubclass == 6 } ?: continue
                val data = parts.filter { it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }
                if (data.any { it.endpointCount == 2 }) return Standard(c, control, data, 0)
            }
            return null
        }
    }

    /** Any adapter that speaks the standard way, such as Realtek's. */
    class Ecm(private val device: UsbDevice, link: UsbDeviceConnection, private val way: Standard, heard: PyObject) : Frames(link, 16384, heard) {
        private var own = ""

        init {
            start()
            own = address()
            listen { bytes, size -> if (size >= 14) give(bytes, 0, size) }
        }

        private fun start() {
            link.setConfiguration(device.getConfiguration(way.configuration))
            claim(way.control)
            val data = way.data.first { it.endpointCount == 2 }
            claim(data)
            link.setInterface(data)
            ends(data)
            link.controlTransfer(0x21, 0x43, 0x1f, way.control.id, null, 0, 1000)  // everything that comes in, for whoever it is
            up = true
        }

        /** Its own hardware address: the text its description points to. */
        private fun address(): String {
            val about = link.rawDescriptors
            var at = 0
            while (at + 4 < about.size && about[at] > 0) {
                if (about[at + 1].toInt() == 0x24 && about[at + 2].toInt() == 0x0f) {
                    val text = ByteArray(64)
                    val size = link.controlTransfer(0x80, 6, 0x0300 or (about[at + 3].toInt() and 255), 0x0409, text, 64, 1000)
                    val found = if (size > 2) String(text, 2, size - 2, Charsets.UTF_16LE) else ""
                    if (found.length == 12) return found.lowercase().chunked(2).joinToString(":")
                }
                at += about[at].toInt() and 255
            }
            return ""
        }

        override fun address(wanted: String) = own.ifEmpty { wanted }

        override fun write(frame: ByteArray) {
            val sent = if (frame.size % out.maxPacketSize == 0) frame.copyOf(frame.size + 1) else frame  // or the adapter would wait for more
            if (up) link.bulkTransfer(out, sent, sent.size, 1000)
        }

        override fun cable(on: Boolean) {
            if (on) start() else {
                up = false
                way.data.find { it.endpointCount == 0 }?.let(link::setInterface)  // its resting state
            }
        }
    }

    /** ASIX AX88179 and 179B. What is written where comes from Linux's ax88179_178a.c. */
    class Asix(device: UsbDevice, link: UsbDeviceConnection, heard: PyObject) : Frames(link, 32768, heard) {
        private var linked = -1

        init {
            val part = (0 until device.interfaceCount).map(device::getInterface).first { it.interfaceClass == UsbConstants.USB_CLASS_VENDOR_SPEC }
            claim(part)
            ends(part)
            chip2(0x26, 0)
            chip2(0x26, 0x20)  // its power
            Thread.sleep(500)
            chip1(0x33, 0x03)  // its clock
            Thread.sleep(200)
            chip(0x2e, SPEEDS[0])
            chip1(0x55, 0x34)
            chip1(0x54, 0x52)
            chip1(0x34, 0)  // it leaves checksums to us
            chip1(0x35, 0)
            chip2(0x0b, 0x0100 or 0x0200 or 0x0080 or 0x0020 or 0x0008 or 0x0002 or 0x0001)  // take everything that comes in
            chip1(0x24, 0x40 or 0x20 or 0x04)
            chip2(0x22, 0x100 or 0x20 or 0x10 or 0x02 or 0x01)
            cable(true)
            listen(::apart)
            Thread({ while (!over) { look(); Thread.sleep(500) } }, "Cable").apply { isDaemon = true }.start()
        }

        private fun chip(at: Int, data: ByteArray) = link.controlTransfer(0x40, 1, at, data.size, data, data.size, 1000)
        private fun chip1(at: Int, value: Int) = chip(at, byteArrayOf(value.toByte()))
        private fun chip2(at: Int, value: Int) = chip(at, byteArrayOf(value.toByte(), (value shr 8).toByte()))
        private fun cableChip(at: Int, value: Int) = link.controlTransfer(0x40, 2, 3, at, byteArrayOf(value.toByte(), (value shr 8).toByte()), 2, 1000)

        override fun cable(on: Boolean) { cableChip(0, if (on) 0x1200 else 0x0800) }

        override fun address(wanted: String): String {
            chip(0x10, wanted.split(":").map { it.toInt(16).toByte() }.toByteArray())
            return wanted
        }

        /** The chip has to be told how fast the cable is. */
        private fun look() {
            val now = ByteArray(2)
            if (link.controlTransfer(0xC0, 2, 3, 0x11, now, 2, 1000) < 2) return
            val state = (now[0].toInt() and 255) or ((now[1].toInt() and 255) shl 8)
            val key = if (state and 0x400 != 0) state and 0xe400 else 0
            if (key == linked) return
            linked = key
            up = key != 0
            if (!up) return
            val usb = ByteArray(1)
            link.controlTransfer(0xC0, 1, 0x02, 1, usb, 1, 1000)
            val fastest = usb[0].toInt() and 4 != 0
            val fast = fastest || usb[0].toInt() and 2 != 0
            var mode = 0x100 or 0x20 or 0x10
            val speed = when (state and 0xc000) {
                0x8000 -> { mode = mode or 0x09; if (fastest) 0 else if (fast) 1 else 3 }
                0x4000 -> { mode = mode or 0x200; if (fast) 2 else 3 }
                else -> 3
            }
            if (state and 0x2000 != 0) mode = mode or 0x02
            chip(0x2e, SPEEDS[speed])
            chip2(0x22, mode)
        }

        /** One read can hold several frames. What and where they are is at its end. */
        private fun apart(data: ByteArray, size: Int) {
            if (size < 4) return
            val end = number(data, size - 4)
            val count = end and 0xffff
            val heads = end ushr 16
            if (count == 0 || heads + count * 4 > size - 4) return
            var at = 0
            for (n in 0 until count) {
                val about = number(data, heads + 4 * n)
                val length = (about ushr 16) and 0x1fff
                if (length == 0) continue  // the 179B adds an empty one
                if (about and 0xA0000000.toInt() == 0 && length > 16 && at + length <= heads) give(data, at + 2, length - 2)
                at += (length + 7) and 7.inv()
            }
        }

        private fun number(b: ByteArray, at: Int) = ByteBuffer.wrap(b).order(java.nio.ByteOrder.LITTLE_ENDIAN).getInt(at)

        @Synchronized
        override fun write(frame: ByteArray) {
            var size = maxOf(frame.size, 60)
            if ((size + 8) % out.maxPacketSize == 0) size++
            val data = ByteBuffer.allocate(size + 8).order(java.nio.ByteOrder.LITTLE_ENDIAN).putInt(size).putInt(0).put(frame).array()
            link.bulkTransfer(out, data, data.size, 1000)
        }

        companion object {
            private val SPEEDS = listOf(intArrayOf(7, 0x4f, 0, 0x12, 0xff), intArrayOf(7, 0x20, 3, 0x16, 0xff), intArrayOf(7, 0xae, 7, 0x18, 0xff), intArrayOf(7, 0xcc, 0x4c, 0x18, 8))
                .map { one -> ByteArray(5) { one[it].toByte() } }
        }
    }
}

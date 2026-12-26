package io.github.realamodal.openvega

import android.app.Application
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.mutableStateOf
import androidx.core.content.ContextCompat
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File

/** OpenVega itself is Python, the same files as on a computer: openvega/core. This starts it, keeps what there is to show, and passes on what is tapped. */
object Core {
    val state = mutableStateOf<JSONObject?>(null)
    val look = mutableStateOf<Look?>(null)
    private var phone: PyObject? = null
    private var bridge: PyObject? = null

    /** Python calls this, each time something changed. */
    class Show(private val app: App) {
        private val main = Handler(Looper.getMainLooper())

        fun show(text: String) {
            val now = JSONObject(text)
            main.post {
                state.value = now
                app.keepOn(now.getBoolean("on"))
            }
        }
    }

    fun start(app: App) = Thread({
        Python.start(AndroidPlatform(app))
        val python = Python.getInstance()
        python.getModule("os").get("environ")!!.callAttr("__setitem__", "OPENVEGA_DATA", File(app.filesDir, "openvega").path)
        val made = python.getModule("openvega.core.bridge")
        val drawn = Look(JSONObject(made.callAttr("look").toString()))
        Handler(Looper.getMainLooper()).post { look.value = drawn }
        phone = made.callAttr("start", Show(app), Usb(app) { act("plugged") })
        bridge = made
    }, "Start").start()

    fun act(what: String, vararg more: Any?) { phone?.callAttr("do", what, *more) }

    /** Which button of the remote is at this place in its picture. */
    fun under(x: Float, y: Float) = bridge?.callAttr("under", x, y)?.toString().orEmpty()
}

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        Core.start(this)
    }

    /** Android ends apps that are not on screen, unless they show that they are busy. */
    fun keepOn(on: Boolean) {
        if (on == Hotspot.running) return
        Hotspot.running = on
        val service = Intent(this, Hotspot::class.java)
        try {
            if (on) ContextCompat.startForegroundService(this, service) else stopService(service)
        } catch (_: IllegalStateException) {  // not on screen right now, so it isn't allowed to: it is asked again at the next change
            Hotspot.running = false
        }
    }
}

package io.github.realamodal.openvega

import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationChannelCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat

/** Keeps OpenVega going with the screen off, for as long as a hotspot is on. */
class Hotspot : Service() {
    private var awake: PowerManager.WakeLock? = null

    override fun onStartCommand(intent: Intent?, flags: Int, id: Int): Int {
        val about = NotificationChannelCompat.Builder("hotspot", NotificationManagerCompat.IMPORTANCE_LOW).setName("Hotspot").build()
        NotificationManagerCompat.from(this).createNotificationChannel(about)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val shown = NotificationCompat.Builder(this, "hotspot").setSmallIcon(R.drawable.hotspot).setContentTitle("The hotspot is on").setContentIntent(open).setOngoing(true).build()
        try {
            ServiceCompat.startForeground(this, 1, shown, if (android.os.Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE else 0)
        } catch (_: RuntimeException) {  // Android doesn't want it now. The hotspot goes on for as long as the app is on screen
            stopSelf()
            return START_NOT_STICKY
        }
        if (awake == null) awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "OpenVega:hotspot").apply { acquire() }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        awake?.release()
        running = false
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object { @Volatile var running = false }
}

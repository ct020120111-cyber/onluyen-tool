package com.onluyen.studio.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.onluyen.studio.MainActivity
import com.onluyen.studio.R
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

class OnLuyenServerService : Service() {
  companion object {
    const val ACTION_START = "com.onluyen.studio.ACTION_START"
    const val ACTION_STOP = "com.onluyen.studio.ACTION_STOP"
    private const val CHANNEL_ID = "onluyen_studio_server"
    private const val NOTIF_ID = 5201

    @Volatile
    var serverPort: Int = 0
      private set

    @Volatile
    var startupError: String = ""
      private set

    @Volatile
    var isRunning: Boolean = false
      private set

    fun clearStartupError() {
      startupError = ""
    }
  }

  private val executor = Executors.newSingleThreadExecutor()

  override fun onCreate() {
    super.onCreate()
    ensureChannel()
    val notif = buildNotification("Đang khởi động máy chủ OnLuyen…")
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
    } else {
      startForeground(NOTIF_ID, notif)
    }
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    if (intent?.action == ACTION_STOP) {
      executor.execute {
        try {
          if (Python.isStarted()) {
            Python.getInstance().getModule("android_entry").callAttr("stop_server")
          }
        } catch (_: Throwable) {}
        isRunning = false
        serverPort = 0
        stopSelf()
      }
      return START_NOT_STICKY
    }

    if (!isRunning && serverPort == 0) {
      startupError = ""
      executor.execute {
        try {
          if (!Python.isStarted()) {
            Python.start(AndroidPlatform(applicationContext))
          }
          val homeDir = File(filesDir, "onluyen_home").apply { mkdirs() }
          val py = Python.getInstance()
          val mod = py.getModule("android_entry")
          val rawJson = mod.callAttr("start_server_json", homeDir.absolutePath, 8765).toString()
          Log.i("OnLuyenServer", "start_server_json => $rawJson")
          val obj = JSONObject(rawJson)
          val ok = obj.optBoolean("ok", false)
          if (ok) {
            serverPort = obj.optInt("port", 8765)
            startupError = ""
            isRunning = true
            updateNotification("Đang chạy tại http://127.0.0.1:$serverPort/")
          } else {
            val err = obj.optString("error").ifBlank { "Không khởi động được server Python." }
            Log.e("OnLuyenServer", "Python server failed: $err")
            startupError = err
            isRunning = false
          }
        } catch (t: Throwable) {
          Log.e("OnLuyenServer", "Exception starting Python server", t)
          startupError = "${t.javaClass.simpleName}: ${t.message ?: "Không khởi động được server Python."}"
          isRunning = false
        }
      }
    }
    return START_STICKY
  }

  private fun ensureChannel() {
    val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (nm.getNotificationChannel(CHANNEL_ID) == null) {
      val ch = NotificationChannel(
        CHANNEL_ID,
        "OnLuyen Studio Server",
        NotificationManager.IMPORTANCE_LOW,
      ).apply {
        description = "Giữ dashboard OnLuyen Studio và Discord Bot hoạt động."
      }
      nm.createNotificationChannel(ch)
    }
  }

  private fun buildNotification(text: String): Notification {
    val openPi = PendingIntent.getActivity(
      this,
      1,
      Intent(this, MainActivity::class.java),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
    val stopPi = PendingIntent.getService(
      this,
      2,
      Intent(this, OnLuyenServerService::class.java).setAction(ACTION_STOP),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
    return Notification.Builder(this, CHANNEL_ID)
      .setContentTitle("OnLuyen Studio v3.0.0")
      .setContentText(text)
      .setSmallIcon(R.mipmap.ic_launcher)
      .setContentIntent(openPi)
      .addAction(Notification.Action.Builder(null, "Dừng Tool", stopPi).build())
      .setOngoing(true)
      .build()
  }

  private fun updateNotification(text: String) {
    val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    nm.notify(NOTIF_ID, buildNotification(text))
  }

  override fun onDestroy() {
    isRunning = false
    executor.shutdownNow()
    super.onDestroy()
  }

  override fun onBind(intent: Intent?): IBinder? = null
}

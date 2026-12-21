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
import android.provider.Settings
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

    const val BUILD_LABEL = "v3.0.0 · Build 14"

    @Volatile
    var serverPort: Int = 0
      private set

    @Volatile
    var startupError: String = ""
      private set

    @Volatile
    var statusStage: String = "Đang chuẩn bị…"
      private set

    @Volatile
    var isRunning: Boolean = false
      private set

    fun clearStartupError() {
      startupError = ""
      statusStage = "Đang chuẩn bị…"
    }

    fun syncX11EnvToPython(
      homeDir: String,
      display: String,
      installed: Boolean,
      termuxInstalled: Boolean,
      connected: Boolean,
      runtimeDir: String = "",
      xkbRoot: String = "",
    ) {
      try {
        if (!Python.isStarted()) return
        val mod = Python.getInstance().getModule("android_entry")
        mod.callAttr("configure_x11_bridge", homeDir, display, installed, termuxInstalled, connected, runtimeDir, xkbRoot)
      } catch (t: Throwable) {
        Log.w("OnLuyenServer", "Failed syncing X11 env to Python", t)
      }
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
        com.onluyen.studio.browser.EmbeddedBrowserBridge.stop()
        com.onluyen.studio.x11.TermuxX11Manager.stopDirectX11Server()
        isRunning = false
        serverPort = 0
        stopSelf()
      }
      return START_NOT_STICKY
    }

    if (!isRunning && serverPort == 0) {
      startupError = ""
      statusStage = "[1/4] Đang khởi động Python Runtime…"
      executor.execute {
        val homeDir = File(filesDir, "onluyen_home").apply { mkdirs() }
        val logDir = File(homeDir, "logs").apply { mkdirs() }
        val bootLog = File(logDir, "android_boot.log")
        fun logBoot(msg: String) {
          Log.i("OnLuyenServer", msg)
          try { bootLog.appendText("[Kotlin] $msg\n") } catch (_: Throwable) {}
        }
        try {
          val abi = Build.SUPPORTED_ABIS.joinToString(",")
          logBoot("$BUILD_LABEL Android=${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT}) ABI=$abi")
          if (!Python.isStarted()) {
            statusStage = "[1/4] Đang giải nén & khởi động Python 3.15…"
            logBoot("Starting Chaquopy Python...")
            Python.start(AndroidPlatform(applicationContext))
          }
          statusStage = "[2/4] Đang nạp module android_entry…"
          val py = Python.getInstance()
          val mod = py.getModule("android_entry")
          try {
            val androidId = Settings.Secure.getString(contentResolver, Settings.Secure.ANDROID_ID) ?: ""
            val pInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
              packageManager.getPackageInfo(packageName, android.content.pm.PackageManager.PackageInfoFlags.of(0L))
            } else {
              @Suppress("DEPRECATION")
              packageManager.getPackageInfo(packageName, 0)
            }
            val vCode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
              pInfo.longVersionCode
            } else {
              @Suppress("DEPRECATION")
              pInfo.versionCode.toLong()
            }
            val envRaw = mod.callAttr("configure_android_env", homeDir.absolutePath, androidId, vCode).toString()
            logBoot("configure_android_env => $envRaw")
          } catch (t: Throwable) {
            Log.w("OnLuyenServer", "Failed setting Android env", t)
          }
          try {
            val (bridgeUrl, bridgeToken) = com.onluyen.studio.browser.EmbeddedBrowserBridge.start(applicationContext)
            val bvRaw = mod.callAttr("configure_webview_bridge", homeDir.absolutePath, bridgeUrl, bridgeToken).toString()
            logBoot("configure_webview_bridge => $bvRaw")
          } catch (t: Throwable) {
            Log.w("OnLuyenServer", "Failed starting EmbeddedBrowserBridge", t)
          }
          statusStage = "[3/4] Đang khởi chạy máy chủ HTTP nội bộ…"
          val rawJson = mod.callAttr("start_server_json", homeDir.absolutePath, 8765).toString()
          logBoot("start_server_json => $rawJson")
          val obj = JSONObject(rawJson)
          val ok = obj.optBoolean("ok", false)
          if (ok) {
            serverPort = obj.optInt("port", 8765)
            startupError = ""
            statusStage = "[4/4] Sẵn sàng!"
            isRunning = true
            updateNotification("Đang chạy tại http://127.0.0.1:$serverPort/")
          } else {
            val stage = obj.optString("stage").ifBlank { "python" }
            val err = obj.optString("error").ifBlank { "Không khởi động được server Python. (raw=$rawJson)" }
            val full = "$BUILD_LABEL · Android ${Build.VERSION.RELEASE} · stage=$stage\n$err"
            Log.e("OnLuyenServer", "Python server failed: $full")
            logBoot("FAIL $full")
            startupError = full
            isRunning = false
          }
        } catch (t: Throwable) {
          val detail = "${t.javaClass.name}: ${t.message ?: "(no message)"}\n${Log.getStackTraceString(t).take(1200)}"
          val full = "$BUILD_LABEL · Android ${Build.VERSION.RELEASE} · stage=$statusStage\n$detail"
          Log.e("OnLuyenServer", "Exception starting Python server", t)
          logBoot("EXCEPTION $full")
          startupError = full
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

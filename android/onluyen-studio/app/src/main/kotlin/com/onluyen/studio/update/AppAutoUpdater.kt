package com.onluyen.studio.update

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import com.onluyen.studio.x11.TermuxX11Manager
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

data class AppUpdateInfo(
  val version: String,
  val versionCode: Long,
  val apkUrl: String,
  val apkSha256: String,
  val releaseNotes: String,
)

data class AppUpdateProgress(
  val fraction: Float?,
  val statusText: String,
)

object AppAutoUpdater {
  private const val TAG = "AppAutoUpdater"
  private const val PREFS_NAME = "onluyen_auto_updater"
  private const val KEY_PENDING_RELAUNCH = "pending_relaunch"
  private const val KEY_PENDING_VERSION_CODE = "pending_version_code"
  private const val KEY_JUST_UPDATED_CODE = "just_updated_code"
  const val ACTION_INSTALL_STATUS = "com.onluyen.studio.action.APP_UPDATE_INSTALL_STATUS"
  const val ACTION_INSTALL_FEEDBACK = "com.onluyen.studio.action.APP_UPDATE_INSTALL_FEEDBACK"
  const val EXTRA_STATUS_OK = "ok"
  const val EXTRA_STATUS_PENDING_USER = "pending_user"
  const val EXTRA_STATUS_MESSAGE = "message"

  private const val MANIFEST_URL =
    "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/refactor/v3/manifest.json"

  fun currentVersionCode(context: Context): Long {
    return try {
      val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        context.packageManager.getPackageInfo(
          context.packageName,
          PackageManager.PackageInfoFlags.of(0L),
        )
      } else {
        @Suppress("DEPRECATION")
        context.packageManager.getPackageInfo(context.packageName, 0)
      }
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) info.longVersionCode
      else @Suppress("DEPRECATION") info.versionCode.toLong()
    } catch (_: Throwable) {
      0L
    }
  }

  fun getUpdateApkFile(context: Context): File {
    val dir = File(context.cacheDir, "downloads").apply { mkdirs() }
    return File(dir, "onluyen-update.apk")
  }

  fun markPendingRelaunch(context: Context, targetVersionCode: Long) {
    context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit()
      .putBoolean(KEY_PENDING_RELAUNCH, true)
      .putLong(KEY_PENDING_VERSION_CODE, targetVersionCode)
      .apply()
  }

  fun consumePendingRelaunch(context: Context): Long {
    val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    val pending = prefs.getBoolean(KEY_PENDING_RELAUNCH, false)
    val targetCode = prefs.getLong(KEY_PENDING_VERSION_CODE, 0L)
    if (pending) {
      prefs.edit()
        .putBoolean(KEY_PENDING_RELAUNCH, false)
        .putLong(KEY_JUST_UPDATED_CODE, if (targetCode > 0L) targetCode else currentVersionCode(context))
        .apply()
    }
    return if (pending) targetCode else 0L
  }

  fun consumeJustUpdatedCode(context: Context): Long {
    val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    val code = prefs.getLong(KEY_JUST_UPDATED_CODE, 0L)
    if (code > 0L) {
      prefs.edit().remove(KEY_JUST_UPDATED_CODE).apply()
    }
    return code
  }

  fun cleanupObsoleteApk(context: Context) {
    try {
      val apk = getUpdateApkFile(context)
      if (!apk.exists()) return
      val archiveInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        context.packageManager.getPackageArchiveInfo(
          apk.absolutePath,
          PackageManager.PackageInfoFlags.of(0L),
        )
      } else {
        @Suppress("DEPRECATION")
        context.packageManager.getPackageArchiveInfo(apk.absolutePath, 0)
      }
      val apkCode = if (archiveInfo == null) 0L
      else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) archiveInfo.longVersionCode
      else @Suppress("DEPRECATION") archiveInfo.versionCode.toLong()
      val curCode = currentVersionCode(context)
      if (apkCode in 1L..curCode) {
        apk.delete()
      }
    } catch (_: Throwable) {}
  }

  private fun openFollowRedirects(rawUrl: String): HttpURLConnection {
    var url = rawUrl
    repeat(6) {
      val conn = (URL(url).openConnection() as HttpURLConnection).apply {
        instanceFollowRedirects = false
        connectTimeout = 12_000
        readTimeout = 30_000
        setRequestProperty("User-Agent", "OnLuyenStudio-Android-Updater")
      }
      val code = conn.responseCode
      if (code in 300..399) {
        val loc = conn.getHeaderField("Location")
        conn.disconnect()
        if (loc.isNullOrBlank()) throw IllegalStateException("Redirect không hợp lệ (HTTP $code)")
        url = URL(URL(url), loc).toString()
        return@repeat
      }
      if (code !in 200..299) {
        conn.disconnect()
        throw IllegalStateException("HTTP $code khi tải bản cập nhật")
      }
      return conn
    }
    throw IllegalStateException("Quá nhiều chuyển hướng khi tải bản cập nhật.")
  }

  fun checkForUpdate(context: Context): AppUpdateInfo? {
    val localCode = currentVersionCode(context)
    val url = "$MANIFEST_URL?t=${System.currentTimeMillis()}"
    var conn: HttpURLConnection? = null
    return try {
      conn = openFollowRedirects(url)
      val text = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
      val obj = JSONObject(text)
      val remoteCode = obj.optLong("apk_version_code", 0L)
      val apkUrl = obj.optString("apk_url", "").trim()
      if (remoteCode <= 0L || remoteCode <= localCode || !apkUrl.startsWith("https://")) {
        return null
      }
      AppUpdateInfo(
        version = obj.optString("version", "3.0.0"),
        versionCode = remoteCode,
        apkUrl = apkUrl,
        apkSha256 = obj.optString("apk_sha256", "").trim().lowercase(),
        releaseNotes = obj.optString("release_notes", "").trim(),
      )
    } catch (t: Throwable) {
      Log.w(TAG, "Auto-update check failed: ${t.message}")
      null
    } finally {
      try { conn?.disconnect() } catch (_: Throwable) {}
    }
  }

  fun downloadUpdateApk(
    context: Context,
    info: AppUpdateInfo,
    onProgress: (AppUpdateProgress) -> Unit,
  ): File {
    val target = getUpdateApkFile(context)
    val tmp = File(target.parentFile, "${target.name}.tmp")
    if (tmp.exists()) tmp.delete()

    onProgress(AppUpdateProgress(null, "Đang kết nối GitHub Release…"))
    val conn = openFollowRedirects(info.apkUrl)
    try {
      val total = conn.contentLengthLong
      var downloaded = 0L
      var lastEmit = 0L
      val digest = java.security.MessageDigest.getInstance("SHA-256")
      val buf = ByteArray(16 * 1024)
      conn.inputStream.use { input ->
        FileOutputStream(tmp).use { out ->
          while (true) {
            val n = input.read(buf)
            if (n <= 0) break
            out.write(buf, 0, n)
            digest.update(buf, 0, n)
            downloaded += n
            val now = System.currentTimeMillis()
            if (now - lastEmit >= 100L || (total > 0 && downloaded >= total)) {
              lastEmit = now
              val frac = if (total > 0L) (downloaded.toFloat() / total.toFloat()).coerceIn(0f, 1f) else null
              val label = if (total > 0L) {
                val pct = ((downloaded * 100L) / total).coerceIn(0L, 100L)
                "Đang tải Build ${info.versionCode}… $pct%"
              } else {
                "Đang tải Build ${info.versionCode}… ${downloaded / 1024L} KB"
              }
              onProgress(AppUpdateProgress(frac, label))
            }
          }
          out.fd.sync()
        }
      }
      if (downloaded < 200_000L) {
        throw IllegalStateException("File APK cập nhật quá nhỏ ($downloaded bytes).")
      }
      if (info.apkSha256.length == 64) {
        val actual = digest.digest().joinToString("") { "%02x".format(it) }
        if (actual != info.apkSha256) {
          throw IllegalStateException("Mã SHA-256 APK không khớp (tải lỗi hoặc bị thay đổi).")
        }
      }
      if (target.exists()) target.delete()
      if (!tmp.renameTo(target)) {
        tmp.copyTo(target, overwrite = true)
        tmp.delete()
      }
      onProgress(AppUpdateProgress(1f, "Đã tải xong! Đang cài đặt cập nhật ngầm…"))
      return target
    } catch (t: Throwable) {
      if (tmp.exists()) tmp.delete()
      throw t
    } finally {
      try { conn.disconnect() } catch (_: Throwable) {}
    }
  }

  /**
   * Installs the downloaded APK in-place using Android's PackageInstaller.Session API.
   * On Android 12+ (API 31+) with UPDATE_PACKAGES_WITHOUT_USER_ACTION, self-updates proceed
   * silently when permitted; otherwise the system displays a 1-tap update confirmation sheet
   * (no uninstall required), and AppUpdateInstallReceiver automatically relaunches the app.
   *
   * Returns true if the install session was committed (or legacy installer opened), or false if
   * the user must first grant "Install unknown apps" permission.
   */
  fun installApkWithSession(
    context: Context,
    apkFile: File,
    targetVersionCode: Long,
    onProgress: (AppUpdateProgress) -> Unit,
  ): Boolean {
    if (!TermuxX11Manager.canInstallUnknownApps(context)) {
      TermuxX11Manager.openUnknownAppsSettings(context)
      return false
    }
    markPendingRelaunch(context, targetVersionCode)
    return try {
      onProgress(AppUpdateProgress(1f, "Đang cài đặt ngầm Build $targetVersionCode (giữ nguyên dữ liệu)…"))
      val pkgInstaller = context.packageManager.packageInstaller
      val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
        setAppPackageName(context.packageName)
        setSize(apkFile.length())
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
          setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
          try {
            setInstallScenario(PackageManager.INSTALL_SCENARIO_FAST)
          } catch (_: Throwable) {}
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
          try {
            setRequestUpdateOwnership(true)
          } catch (_: Throwable) {}
        }
      }
      val sessionId = pkgInstaller.createSession(params)
      val session = pkgInstaller.openSession(sessionId)
      try {
        FileInputStream(apkFile).use { input ->
          session.openWrite("onluyen_update.apk", 0L, apkFile.length()).use { out ->
            val buf = ByteArray(64 * 1024)
            while (true) {
              val n = input.read(buf)
              if (n <= 0) break
              out.write(buf, 0, n)
            }
            session.fsync(out)
          }
        }
        val statusIntent = Intent(context, AppUpdateInstallReceiver::class.java).apply {
          action = ACTION_INSTALL_STATUS
        }
        val piFlags = PendingIntent.FLAG_UPDATE_CURRENT or
          if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0
        val pendingIntent = PendingIntent.getBroadcast(
          context,
          sessionId,
          statusIntent,
          piFlags,
        )
        session.commit(pendingIntent.intentSender)
        true
      } catch (t: Throwable) {
        try { session.abandon() } catch (_: Throwable) {}
        throw t
      } finally {
        try { session.close() } catch (_: Throwable) {}
      }
    } catch (t: Throwable) {
      Log.w(TAG, "PackageInstaller.Session failed, falling back to ACTION_VIEW: ${t.message}")
      onProgress(AppUpdateProgress(1f, "Đang mở trình cài đặt cập nhật (giữ nguyên dữ liệu)…"))
      TermuxX11Manager.launchApkInstaller(context, apkFile)
    }
  }
}

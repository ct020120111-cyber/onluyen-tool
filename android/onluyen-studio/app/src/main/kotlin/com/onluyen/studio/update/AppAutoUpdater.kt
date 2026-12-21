package com.onluyen.studio.update

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import org.json.JSONObject
import java.io.File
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
      onProgress(AppUpdateProgress(1f, "Đã tải xong! Đang mở cài đè (giữ nguyên dữ liệu)…"))
      return target
    } catch (t: Throwable) {
      if (tmp.exists()) tmp.delete()
      throw t
    } finally {
      try { conn.disconnect() } catch (_: Throwable) {}
    }
  }
}

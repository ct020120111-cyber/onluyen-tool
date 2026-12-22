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
import java.io.BufferedInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.zip.ZipInputStream

data class AppUpdateInfo(
  val version: String,
  val versionCode: Long,
  val apkUrl: String,
  val apkSha256: String,
  val bundleUrl: String,
  val bundleSha256: String,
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
  private const val KEY_OTA_BUNDLE_SHA = "ota_bundle_sha256"
  private const val KEY_OTA_BUILD_CODE = "ota_build_code"
  const val ACTION_INSTALL_STATUS = "com.onluyen.studio.action.APP_UPDATE_INSTALL_STATUS"
  const val ACTION_INSTALL_FEEDBACK = "com.onluyen.studio.action.APP_UPDATE_INSTALL_FEEDBACK"
  const val EXTRA_STATUS_OK = "ok"
  const val EXTRA_STATUS_PENDING_USER = "pending_user"
  const val EXTRA_STATUS_MESSAGE = "message"

  private const val MANIFEST_URL =
    "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/refactor/v3/manifest.json"

  private val PROTECTED_PREFIXES = listOf(
    "data/", "logs/", "backups/", "browser_sessions/",
    "OnLuyen_Submitted/", "OnLuyen_Recordings/", "screenshots/",
    ".update/", "releases/", ".venv/", ".git/",
  )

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

  fun effectiveBuildCode(context: Context): Long {
    val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    return maxOf(currentVersionCode(context), prefs.getLong(KEY_OTA_BUILD_CODE, 0L))
  }

  fun installedOtaSha(context: Context): String {
    return context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
      .getString(KEY_OTA_BUNDLE_SHA, "")
      .orEmpty()
      .trim()
      .lowercase()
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
        .putLong(KEY_JUST_UPDATED_CODE, if (targetCode > 0L) targetCode else effectiveBuildCode(context))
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
      apk.delete()
    } catch (_: Throwable) {}
  }

  private fun openFollowRedirects(rawUrl: String): HttpURLConnection {
    var url = rawUrl
    repeat(6) {
      val conn = (URL(url).openConnection() as HttpURLConnection).apply {
        instanceFollowRedirects = false
        connectTimeout = 12_000
        readTimeout = 30_000
        setRequestProperty("User-Agent", "OnLuyenStudio-Android-OTA")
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
    val localBuild = effectiveBuildCode(context)
    val localBundleSha = installedOtaSha(context)
    val url = "$MANIFEST_URL?t=${System.currentTimeMillis()}"
    var conn: HttpURLConnection? = null
    return try {
      conn = openFollowRedirects(url)
      val text = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
      val obj = JSONObject(text)
      val remoteCode = obj.optLong("apk_version_code", 0L)
      val apkUrl = obj.optString("apk_url", "").trim()
      val bundleUrl = obj.optString("bundle_url", "").trim()
      val bundleSha = obj.optString("bundle_sha256", "").trim().lowercase()

      val buildNewer = remoteCode > 0L && remoteCode > localBuild
      val otaShaNewer = bundleSha.length == 64 && localBundleSha.isNotBlank() && bundleSha != localBundleSha
      if ((!buildNewer && !otaShaNewer) || (!bundleUrl.startsWith("https://") && !apkUrl.startsWith("https://"))) {
        return null
      }
      AppUpdateInfo(
        version = obj.optString("version", "3.0.0"),
        versionCode = maxOf(remoteCode, localBuild),
        apkUrl = apkUrl,
        apkSha256 = obj.optString("apk_sha256", "").trim().lowercase(),
        bundleUrl = bundleUrl,
        bundleSha256 = bundleSha,
        releaseNotes = obj.optString("release_notes", "").trim(),
      )
    } catch (t: Throwable) {
      Log.w(TAG, "Auto-update check failed: ${t.message}")
      null
    } finally {
      try { conn?.disconnect() } catch (_: Throwable) {}
    }
  }

  /**
   * Downloads the lightweight Python + HTML/CSS/JS OTA bundle zip, verifies SHA-256,
   * and atomically swaps `onluyen/` inside `filesDir/onluyen_home/ota/current`.
   * Zero APK installer dialog, zero permissions needed, zero data loss!
   */
  fun downloadAndApplyOtaBundle(
    context: Context,
    info: AppUpdateInfo,
    onProgress: (AppUpdateProgress) -> Unit,
  ): Int {
    if (!info.bundleUrl.startsWith("https://")) {
      throw IllegalStateException("Manifest không có đường dẫn gói OTA (bundle_url).")
    }
    val homeDir = File(context.filesDir, "onluyen_home").apply { mkdirs() }
    val otaRoot = File(homeDir, "ota").apply { mkdirs() }
    val otaCurrent = File(otaRoot, "current")
    val otaPrev = File(otaRoot, "prev")
    val otaNext = File(otaRoot, "next")
    val tmpZip = File(context.cacheDir, "downloads/ota-bundle.zip.tmp").apply { parentFile?.mkdirs() }
    if (tmpZip.exists()) tmpZip.delete()
    if (otaNext.exists()) otaNext.deleteRecursively()

    onProgress(AppUpdateProgress(null, "Đang tải gói code OTA v${info.version} · Build ${info.versionCode}…"))
    val conn = openFollowRedirects(info.bundleUrl)
    try {
      val total = conn.contentLengthLong
      var downloaded = 0L
      var lastEmit = 0L
      val digest = java.security.MessageDigest.getInstance("SHA-256")
      val buf = ByteArray(16 * 1024)
      conn.inputStream.use { input ->
        FileOutputStream(tmpZip).use { out ->
          while (true) {
            val n = input.read(buf)
            if (n <= 0) break
            out.write(buf, 0, n)
            digest.update(buf, 0, n)
            downloaded += n
            val now = System.currentTimeMillis()
            if (now - lastEmit >= 80L || (total > 0 && downloaded >= total)) {
              lastEmit = now
              val frac = if (total > 0L) (downloaded.toFloat() / total.toFloat()).coerceIn(0f, 0.85f) else null
              val pct = if (total > 0L) ((downloaded * 100L) / total).coerceIn(0L, 100L) else -1L
              val label = if (pct >= 0L) "Đang tải code mới Build ${info.versionCode}… $pct%"
              else "Đang tải code mới… ${downloaded / 1024L} KB"
              onProgress(AppUpdateProgress(frac, label))
            }
          }
          out.fd.sync()
        }
      }
      if (info.bundleSha256.length == 64) {
        val actual = digest.digest().joinToString("") { "%02x".format(it) }
        if (actual != info.bundleSha256) {
          throw IllegalStateException("Mã SHA-256 gói OTA không khớp — đã hủy để bảo vệ app.")
        }
      }

      onProgress(AppUpdateProgress(0.9f, "Đang thay code mới bên trong app…"))
      otaNext.mkdirs()
      val nextCanonical = otaNext.canonicalPath + File.separator
      var extractedCount = 0
      ZipInputStream(BufferedInputStream(FileInputStream(tmpZip))).use { zis ->
        var entry = zis.nextEntry
        while (entry != null) {
          val norm = entry.name.replace('\\', '/')
          if (!entry.isDirectory && norm.startsWith("onluyen/") && !norm.contains("..") &&
            PROTECTED_PREFIXES.none { norm.startsWith(it) }
          ) {
            val outFile = File(otaNext, norm)
            if (!outFile.canonicalPath.startsWith(nextCanonical)) {
              throw IllegalStateException("Đường dẫn tệp không an toàn trong gói OTA: $norm")
            }
            outFile.parentFile?.mkdirs()
            FileOutputStream(outFile).use { fos ->
              val zbuf = ByteArray(16 * 1024)
              while (true) {
                val n = zis.read(zbuf)
                if (n <= 0) break
                fos.write(zbuf, 0, n)
              }
            }
            extractedCount++
          }
          zis.closeEntry()
          entry = zis.nextEntry
        }
      }
      if (extractedCount == 0 || !File(otaNext, "onluyen/app.py").isFile) {
        throw IllegalStateException("Gói OTA không chứa mã nguồn hợp lệ.")
      }

      // Atomic directory swap (prev backup retained for instant boot rollback)
      if (otaPrev.exists()) otaPrev.deleteRecursively()
      if (otaCurrent.exists() && !otaCurrent.renameTo(otaPrev)) {
        otaCurrent.deleteRecursively()
      }
      if (!otaNext.renameTo(otaCurrent)) {
        otaNext.copyRecursively(otaCurrent, overwrite = true)
        otaNext.deleteRecursively()
      }

      // Persist OTA version state for both Kotlin & Python checkers
      val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
      prefs.edit()
        .putString(KEY_OTA_BUNDLE_SHA, info.bundleSha256)
        .putLong(KEY_OTA_BUILD_CODE, info.versionCode)
        .putBoolean(KEY_PENDING_RELAUNCH, true)
        .putLong(KEY_PENDING_VERSION_CODE, info.versionCode)
        .apply()

      val stateDir = File(homeDir, "data").apply { mkdirs() }
      val verStateFile = File(stateDir, "version_state.json")
      val vsObj = try {
        if (verStateFile.isFile) JSONObject(verStateFile.readText(Charsets.UTF_8)) else JSONObject()
      } catch (_: Throwable) {
        JSONObject()
      }
      vsObj.put("current_version", info.version)
      vsObj.put("pending_version", info.version)
      vsObj.put("installed_bundle_sha256", info.bundleSha256)
      vsObj.put("installed_ota_build_code", info.versionCode)
      vsObj.put("updated_at", System.currentTimeMillis() / 1000.0)
      verStateFile.writeText(vsObj.toString(2), Charsets.UTF_8)

      onProgress(AppUpdateProgress(1f, "Đã thay xong $extractedCount tệp code! Đang khởi động lại app…"))
      Log.i(TAG, "OTA bundle applied successfully ($extractedCount files, build=${info.versionCode})")
      return extractedCount
    } catch (t: Throwable) {
      if (otaNext.exists()) otaNext.deleteRecursively()
      throw t
    } finally {
      if (tmpZip.exists()) tmpZip.delete()
      try { conn.disconnect() } catch (_: Throwable) {}
    }
  }

  fun restartAppProcess(context: Context) {
    try {
      val launch = context.packageManager.getLaunchIntentForPackage(context.packageName) ?: return
      val restart = Intent.makeRestartActivityTask(launch.component)
      context.startActivity(restart)
      Runtime.getRuntime().exit(0)
    } catch (t: Throwable) {
      Log.w(TAG, "restartAppProcess failed: ${t.message}")
    }
  }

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
        session.commit(PendingIntent.getBroadcast(context, sessionId, statusIntent, piFlags).intentSender)
        true
      } catch (t: Throwable) {
        try { session.abandon() } catch (_: Throwable) {}
        throw t
      } finally {
        try { session.close() } catch (_: Throwable) {}
      }
    } catch (t: Throwable) {
      TermuxX11Manager.launchApkInstaller(context, apkFile)
    }
  }
}

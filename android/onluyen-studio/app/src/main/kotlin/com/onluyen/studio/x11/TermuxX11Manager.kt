package com.onluyen.studio.x11

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.util.Log
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

data class X11DownloadProgress(
  val fraction: Float?,
  val downloadedBytes: Long,
  val totalBytes: Long,
  val statusText: String,
)

data class X11BridgeResult(
  val x11Installed: Boolean,
  val termuxInstalled: Boolean,
  val hasRunCommandPerm: Boolean,
  val appLaunched: Boolean,
  val commandDispatched: Boolean,
  val x11Command: String,
  val display: String,
  val detail: String,
)

object TermuxX11Manager {
  const val TAG = "TermuxX11Bridge"
  const val TERMUX_X11_PKG = "com.termux.x11"
  const val TERMUX_PKG = "com.termux"
  const val RUN_COMMAND_PERMISSION = "com.termux.permission.RUN_COMMAND"
  const val X11_RUN_COMMAND = "termux-x11 :0 &"
  const val TERMUX_ENABLE_EXT_CMD =
    "echo \"allow-external-apps = true\" >> ~/.termux/termux.properties && termux-reload-settings"
  const val REPO_URL = "https://github.com/termux/termux-x11"
  const val TERMUX_RELEASES_URL = "https://github.com/termux/termux-app/releases"
  const val RELEASES_API_URL = "https://api.github.com/repos/termux/termux-x11/releases?per_page=5"
  const val FALLBACK_APK_URL =
    "https://github.com/termux/termux-x11/releases/download/nightly/termux-x11-default-release.apk"
  const val DEFAULT_DISPLAY = ":0"

  fun isPackageInstalled(context: Context, packageName: String): Boolean {
    return try {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        context.packageManager.getPackageInfo(packageName, PackageManager.PackageInfoFlags.of(0L))
      } else {
        @Suppress("DEPRECATION")
        context.packageManager.getPackageInfo(packageName, 0)
      }
      true
    } catch (_: Throwable) {
      false
    }
  }

  fun isX11Installed(context: Context): Boolean = isPackageInstalled(context, TERMUX_X11_PKG)

  fun isTermuxInstalled(context: Context): Boolean = isPackageInstalled(context, TERMUX_PKG)

  fun hasRunCommandPermission(context: Context): Boolean {
    return try {
      ContextCompat.checkSelfPermission(context, RUN_COMMAND_PERMISSION) ==
        PackageManager.PERMISSION_GRANTED
    } catch (_: Throwable) {
      false
    }
  }

  fun launchTermuxApp(context: Context): Boolean {
    return try {
      val launch = context.packageManager.getLaunchIntentForPackage(TERMUX_PKG)
        ?: Intent(Intent.ACTION_MAIN).apply {
          addCategory(Intent.CATEGORY_LAUNCHER)
          component = ComponentName(TERMUX_PKG, "com.termux.app.TermuxActivity")
        }
      launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
      context.startActivity(launch)
      Log.i(TAG, "Launched Termux ($TERMUX_PKG)")
      true
    } catch (t: Throwable) {
      Log.w(TAG, "Could not launch Termux", t)
      false
    }
  }

  internal fun buildX11BridgeCommand(dashboardUrl: String): String {
    val safeUrl = dashboardUrl.replace("'", "")
    return "export DISPLAY=$DEFAULT_DISPLAY " +
      "XDG_RUNTIME_DIR=\"\${PREFIX:-/data/data/com.termux/files/usr}/tmp\"; " +
      "if ! [ -S \"\$XDG_RUNTIME_DIR/.X11-unix/X0\" ] && ! [ -S \"/tmp/.X11-unix/X0\" ]; then " +
      "termux-x11 :0 </dev/null >/dev/null 2>&1 & " +
      "fi; " +
      "printf '%s\\n' '$safeUrl' > \"\$HOME/.onluyen_x11_bridge\"; " +
      "sleep 1"
  }

  fun runCommandInTermux(
    context: Context,
    shellCommand: String,
    background: Boolean = true,
  ): Pair<Boolean, String> {
    if (!isTermuxInstalled(context)) {
      return false to "Chưa cài ứng dụng Termux (com.termux). Hãy cài Termux hoặc chạy lệnh thủ công."
    }
    if (!hasRunCommandPermission(context)) {
      return false to "Chưa cấp quyền RUN_COMMAND cho OnLuyen Studio."
    }
    return try {
      val runIntent = Intent().apply {
        component = ComponentName(TERMUX_PKG, "com.termux.app.RunCommandService")
        action = "com.termux.RUN_COMMAND"
        putExtra("com.termux.RUN_COMMAND_PATH", "/data/data/com.termux/files/usr/bin/sh")
        putExtra("com.termux.RUN_COMMAND_ARGUMENTS", arrayOf("-c", shellCommand))
        putExtra("com.termux.RUN_COMMAND_WORKDIR", "/data/data/com.termux/files/home")
        putExtra("com.termux.RUN_COMMAND_BACKGROUND", background)
        putExtra("com.termux.RUN_COMMAND_SESSION_ACTION", "0")
      }
      context.startService(runIntent)
      true to "Đã gửi lệnh `$X11_RUN_COMMAND` sang Termux."
    } catch (se: SecurityException) {
      Log.w(TAG, "Termux RUN_COMMAND denied: ${se.message}")
      false to "Termux từ chối lệnh ngoài. Hãy chạy lệnh allow-external-apps trong Termux hoặc tự dán: $X11_RUN_COMMAND"
    } catch (t: Throwable) {
      Log.w(TAG, "Termux RUN_COMMAND failed: ${t.message}")
      false to "Không gọi được Termux tự động (${t.javaClass.simpleName}). Hãy mở Termux và chạy: $X11_RUN_COMMAND"
    }
  }

  fun getApkCacheFile(context: Context): File {
    val dir = File(context.cacheDir, "downloads").apply { mkdirs() }
    return File(dir, "termux-x11-default-release.apk")
  }

  internal fun pickApkAssetUrl(releasesJson: String): String? {
    val arr = JSONArray(releasesJson)
    var fallback: String? = null
    for (i in 0 until arr.length()) {
      val rel = arr.optJSONObject(i) ?: continue
      val assets = rel.optJSONArray("assets") ?: continue
      for (j in 0 until assets.length()) {
        val asset = assets.optJSONObject(j) ?: continue
        val name = asset.optString("name").lowercase()
        val url = asset.optString("browser_download_url")
        if (!name.endsWith(".apk") || url.isBlank()) continue
        if (name.contains("default") && !name.contains("shareduid")) {
          return url
        }
        if (fallback == null && !name.contains("shareduid")) {
          fallback = url
        }
      }
    }
    return fallback
  }

  fun resolveApkDownloadUrl(): String {
    var conn: HttpURLConnection? = null
    return try {
      conn = (URL(RELEASES_API_URL).openConnection() as HttpURLConnection).apply {
        requestMethod = "GET"
        connectTimeout = 10_000
        readTimeout = 10_000
        setRequestProperty("User-Agent", "OnLuyenStudio/3.0")
        setRequestProperty("Accept", "application/vnd.github+json")
      }
      if (conn.responseCode in 200..299) {
        val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        pickApkAssetUrl(body) ?: FALLBACK_APK_URL
      } else {
        FALLBACK_APK_URL
      }
    } catch (t: Throwable) {
      Log.w(TAG, "GitHub API lookup failed, using fallback APK URL", t)
      FALLBACK_APK_URL
    } finally {
      try { conn?.disconnect() } catch (_: Throwable) {}
    }
  }

  private fun openFollowRedirects(startUrl: String, maxHops: Int = 5): HttpURLConnection {
    var currentUrl = startUrl
    for (hop in 0..maxHops) {
      val conn = (URL(currentUrl).openConnection() as HttpURLConnection).apply {
        instanceFollowRedirects = true
        connectTimeout = 15_000
        readTimeout = 30_000
        setRequestProperty("User-Agent", "OnLuyenStudio/3.0")
      }
      val code = conn.responseCode
      if (code in 301..308 && code != 304) {
        val next = conn.getHeaderField("Location")
        conn.disconnect()
        if (next.isNullOrBlank()) throw IllegalStateException("Redirect missing Location (HTTP $code)")
        currentUrl = URL(URL(currentUrl), next).toString()
        continue
      }
      if (code !in 200..299) {
        conn.disconnect()
        throw IllegalStateException("Tải Termux:X11 thất bại (HTTP $code)")
      }
      return conn
    }
    throw IllegalStateException("Quá nhiều lần chuyển hướng khi tải Termux:X11.")
  }

  fun downloadApkWithProgress(
    context: Context,
    isCancelled: () -> Boolean,
    onProgress: (X11DownloadProgress) -> Unit,
  ): File {
    onProgress(X11DownloadProgress(null, 0L, -1L, "Đang lấy liên kết tải từ GitHub…"))
    val downloadUrl = resolveApkDownloadUrl()
    Log.i(TAG, "Downloading Termux:X11 APK from $downloadUrl")

    val targetFile = getApkCacheFile(context)
    val tmpFile = File(targetFile.parentFile, "${targetFile.name}.tmp")
    if (tmpFile.exists()) tmpFile.delete()

    val conn = openFollowRedirects(downloadUrl)
    try {
      val total = conn.contentLengthLong
      var downloaded = 0L
      var lastEmit = 0L
      val buf = ByteArray(16 * 1024)

      conn.inputStream.use { input ->
        FileOutputStream(tmpFile).use { output ->
          while (true) {
            if (isCancelled()) {
              throw InterruptedException("Đã hủy tải xuống.")
            }
            val n = input.read(buf)
            if (n <= 0) break
            output.write(buf, 0, n)
            downloaded += n
            val now = System.currentTimeMillis()
            if (now - lastEmit >= 80L || (total > 0 && downloaded >= total)) {
              lastEmit = now
              val frac = if (total > 0L) (downloaded.toFloat() / total.toFloat()).coerceIn(0f, 1f) else null
              val text = if (total > 0L) {
                val pct = ((downloaded * 100L) / total).coerceIn(0L, 100L)
                "Đang tải Termux:X11… $pct% (${formatMb(downloaded)} / ${formatMb(total)})"
              } else {
                "Đang tải Termux:X11… ${formatMb(downloaded)}"
              }
              onProgress(X11DownloadProgress(frac, downloaded, total, text))
            }
          }
          output.fd.sync()
        }
      }

      if (downloaded < 100_000L) {
        throw IllegalStateException("File APK tải về không hợp lệ (${downloaded} bytes).")
      }
      if (targetFile.exists()) targetFile.delete()
      if (!tmpFile.renameTo(targetFile)) {
        tmpFile.copyTo(targetFile, overwrite = true)
        tmpFile.delete()
      }
      onProgress(X11DownloadProgress(1f, downloaded, if (total > 0) total else downloaded, "Tải hoàn tất! Đang mở trình cài đặt…"))
      return targetFile
    } catch (t: Throwable) {
      if (tmpFile.exists()) tmpFile.delete()
      throw t
    } finally {
      try { conn.disconnect() } catch (_: Throwable) {}
    }
  }

  fun canInstallUnknownApps(context: Context): Boolean {
    return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      context.packageManager.canRequestPackageInstalls()
    } else {
      true
    }
  }

  fun openUnknownAppsSettings(context: Context) {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      val intent = Intent(
        Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
        Uri.parse("package:${context.packageName}"),
      ).apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      }
      context.startActivity(intent)
    }
  }

  /**
   * Returns true if the system package installer was opened, or false if the user
   * must first grant "Install unknown apps" permission.
   */
  fun launchApkInstaller(context: Context, apkFile: File): Boolean {
    if (!canInstallUnknownApps(context)) {
      openUnknownAppsSettings(context)
      return false
    }
    val uri = FileProvider.getUriForFile(
      context,
      "${context.packageName}.fileprovider",
      apkFile,
    )
    val installIntent = Intent(Intent.ACTION_VIEW).apply {
      setDataAndType(uri, "application/vnd.android.package-archive")
      addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
      addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    context.startActivity(installIntent)
    return true
  }

  fun launchTermuxX11(context: Context): Boolean {
    return try {
      val launch = context.packageManager.getLaunchIntentForPackage(TERMUX_X11_PKG)
        ?: Intent(Intent.ACTION_MAIN).apply {
          addCategory(Intent.CATEGORY_LAUNCHER)
          component = ComponentName(TERMUX_X11_PKG, "com.termux.x11.MainActivity")
        }
      launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
      context.startActivity(launch)
      Log.i(TAG, "Launched Termux:X11 ($TERMUX_X11_PKG)")
      true
    } catch (t: Throwable) {
      Log.w(TAG, "Could not launch Termux:X11", t)
      false
    }
  }

  /**
   * Writes bridge state into onluyen_home/data/termux_x11_bridge.json and dispatches a silent
   * Termux RUN_COMMAND bridge intent when Termux is installed, connecting DISPLAY=:0 to the tool.
   */
  fun connectInBackground(
    context: Context,
    dashboardPort: Int,
    autoLaunchApp: Boolean,
    runInForeground: Boolean = false,
  ): X11BridgeResult {
    val x11Ok = isX11Installed(context)
    val termuxOk = isTermuxInstalled(context)
    val hasPerm = termuxOk && hasRunCommandPermission(context)

    val homeDir = File(context.filesDir, "onluyen_home").apply { mkdirs() }
    val dataDir = File(homeDir, "data").apply { mkdirs() }
    val logDir = File(homeDir, "logs").apply { mkdirs() }
    val dashboardUrl = if (dashboardPort > 0) "http://127.0.0.1:$dashboardPort/" else "http://127.0.0.1:8765/"
    val bridgeCmd = buildX11BridgeCommand(dashboardUrl)

    var cmdDispatched = false
    var detail = when {
      !x11Ok -> "Termux:X11 chưa được cài đặt."
      !termuxOk -> "Đã cài Termux:X11 nhưng chưa có Termux (com.termux) để tự chạy `$X11_RUN_COMMAND`."
      !hasPerm -> "Cần cấp quyền RUN_COMMAND để tự chạy `$X11_RUN_COMMAND`, hoặc bấm Sao chép & Mở Termux."
      else -> "Đang gửi lệnh `$X11_RUN_COMMAND`…"
    }

    if (x11Ok && termuxOk && hasPerm) {
      val (okRun, runMsg) = runCommandInTermux(
        context = context,
        shellCommand = bridgeCmd,
        background = !runInForeground,
      )
      cmdDispatched = okRun
      detail = runMsg
    }

    val launched = if (x11Ok && autoLaunchApp) launchTermuxX11(context) else false

    try {
      val state = JSONObject().apply {
        put("x11_installed", x11Ok)
        put("termux_installed", termuxOk)
        put("has_run_command_perm", hasPerm)
        put("app_launched", launched)
        put("command_dispatched", cmdDispatched)
        put("x11_command", X11_RUN_COMMAND)
        put("display", DEFAULT_DISPLAY)
        put("dashboard_url", dashboardUrl)
        put("bridge_command", bridgeCmd)
        put("updated_at_ms", System.currentTimeMillis())
      }
      File(dataDir, "termux_x11_bridge.json").writeText(state.toString(2), Charsets.UTF_8)
      File(logDir, "android_boot.log").appendText(
        "[X11Bridge] installed=$x11Ok termux=$termuxOk perm=$hasPerm launched=$launched cmd=$cmdDispatched display=$DEFAULT_DISPLAY url=$dashboardUrl\n",
      )
    } catch (_: Throwable) {}

    return X11BridgeResult(
      x11Installed = x11Ok,
      termuxInstalled = termuxOk,
      hasRunCommandPerm = hasPerm,
      appLaunched = launched,
      commandDispatched = cmdDispatched,
      x11Command = X11_RUN_COMMAND,
      display = DEFAULT_DISPLAY,
      detail = detail,
    )
  }

  private fun formatMb(bytes: Long): String {
    val mb = bytes.toDouble() / (1024.0 * 1024.0)
    return String.format(java.util.Locale.US, "%.1f MB", mb)
  }
}

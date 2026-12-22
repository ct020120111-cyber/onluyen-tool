package com.onluyen.studio.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.util.Log

class AppUpdateInstallReceiver : BroadcastReceiver() {
  companion object {
    private const val TAG = "AppUpdateInstallRx"
  }

  override fun onReceive(context: Context, intent: Intent?) {
    val action = intent?.action ?: return
    if (action == Intent.ACTION_MY_PACKAGE_REPLACED) {
      handleSelfReplaced(context)
      return
    }
    if (action == AppAutoUpdater.ACTION_INSTALL_STATUS) {
      handleInstallStatus(context, intent)
    }
  }

  private fun handleSelfReplaced(context: Context) {
    val targetCode = AppAutoUpdater.consumePendingRelaunch(context)
    AppAutoUpdater.cleanupObsoleteApk(context)
    Log.i(TAG, "Package replaced in-place (targetBuild=$targetCode). Relaunching app.")
    relaunchApp(context)
  }

  private fun handleInstallStatus(context: Context, intent: Intent) {
    val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
    val rawMsg = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE).orEmpty()
    when (status) {
      PackageInstaller.STATUS_PENDING_USER_ACTION -> {
        val confirmIntent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
          intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
        } else {
          @Suppress("DEPRECATION")
          intent.getParcelableExtra(Intent.EXTRA_INTENT)
        }
        if (confirmIntent != null) {
          confirmIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
          try {
            context.startActivity(confirmIntent)
          } catch (t: Throwable) {
            emitFeedback(context, ok = false, pendingUser = false, message = "Không mở được hộp thoại xác nhận cập nhật: ${t.message}")
            return
          }
          emitFeedback(
            context,
            ok = false,
            pendingUser = true,
            message = "Bấm \"Cập nhật\" trên hộp thoại Android — app sẽ tự khởi động lại và giữ nguyên dữ liệu.",
          )
        } else {
          emitFeedback(context, ok = false, pendingUser = false, message = "Thiếu intent xác nhận từ Android Installer.")
        }
      }

      PackageInstaller.STATUS_SUCCESS -> {
        Log.i(TAG, "PackageInstaller STATUS_SUCCESS received.")
        AppAutoUpdater.cleanupObsoleteApk(context)
        emitFeedback(
          context,
          ok = true,
          pendingUser = false,
          message = "Đã cài đặt xong! Đang tự khởi động lại app…",
        )
        // ACTION_MY_PACKAGE_REPLACED usually relaunches immediately; also trigger safely here.
        relaunchApp(context)
      }

      PackageInstaller.STATUS_FAILURE_ABORTED -> {
        emitFeedback(context, ok = false, pendingUser = false, message = "Đã hủy cài đặt cập nhật.")
      }

      PackageInstaller.STATUS_FAILURE_CONFLICT,
      PackageInstaller.STATUS_FAILURE_INCOMPATIBLE,
      -> {
        emitFeedback(
          context,
          ok = false,
          pendingUser = false,
          message = "Chữ ký APK hoặc phiên bản không tương thích ($rawMsg). Hãy kiểm tra lại bản cài hiện tại.",
        )
      }

      PackageInstaller.STATUS_FAILURE_STORAGE -> {
        emitFeedback(context, ok = false, pendingUser = false, message = "Không đủ dung lượng trống để cài bản cập nhật.")
      }

      else -> {
        emitFeedback(
          context,
          ok = false,
          pendingUser = false,
          message = "Cài đặt thất bại (mã $status${if (rawMsg.isNotBlank()) ": $rawMsg" else ""}).",
        )
      }
    }
  }

  private fun emitFeedback(context: Context, ok: Boolean, pendingUser: Boolean, message: String) {
    val fb = Intent(AppAutoUpdater.ACTION_INSTALL_FEEDBACK).apply {
      setPackage(context.packageName)
      putExtra(AppAutoUpdater.EXTRA_STATUS_OK, ok)
      putExtra(AppAutoUpdater.EXTRA_STATUS_PENDING_USER, pendingUser)
      putExtra(AppAutoUpdater.EXTRA_STATUS_MESSAGE, message)
    }
    context.sendBroadcast(fb)
  }

  private fun relaunchApp(context: Context) {
    try {
      val launch = context.packageManager.getLaunchIntentForPackage(context.packageName) ?: return
      launch.addFlags(
        Intent.FLAG_ACTIVITY_NEW_TASK or
          Intent.FLAG_ACTIVITY_CLEAR_TOP or
          Intent.FLAG_ACTIVITY_SINGLE_TOP,
      )
      context.startActivity(launch)
    } catch (t: Throwable) {
      Log.w(TAG, "Auto-relaunch failed: ${t.message}")
    }
  }
}

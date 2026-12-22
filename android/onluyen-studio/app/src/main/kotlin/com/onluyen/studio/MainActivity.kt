package com.onluyen.studio

import android.Manifest
import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.onluyen.studio.service.OnLuyenServerService
import com.onluyen.studio.update.AppAutoUpdater
import com.onluyen.studio.update.AppUpdateInfo
import com.onluyen.studio.x11.TermuxX11Manager
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

class MainActivity : ComponentActivity() {
  private var x11Installed by mutableStateOf(false)
  private var isDownloadingX11 by mutableStateOf(false)
  private var downloadProgress by mutableStateOf<Float?>(null)
  private var downloadStatus by mutableStateOf("")
  private var downloadError by mutableStateOf("")
  private var downloadedApkFile by mutableStateOf<File?>(null)
  private var awaitingUnknownSources by mutableStateOf(false)
  private var bridgeStarted by mutableStateOf(false)
  private var bridgeStatusText by mutableStateOf("")
  private var termuxInstalled by mutableStateOf(false)
  private var runCmdPermGranted by mutableStateOf(false)
  private var x11CommandSent by mutableStateOf(false)
  private var autoLaunchOnInstall by mutableStateOf(false)
  private var x11SessionConfirmed by mutableStateOf(false)
  private var awaitingX11Return by mutableStateOf(false)
  private var coldStartBridgeSent = false

  private var readyPort by mutableIntStateOf(0)
  private var errorMessage by mutableStateOf("")
  private var bootStage by mutableStateOf("Đang chuẩn bị…")
  private var availableAppUpdate by mutableStateOf<AppUpdateInfo?>(null)
  private var updateBannerDismissed by mutableStateOf(false)
  private var isDownloadingAppUpdate by mutableStateOf(false)
  private var isInstallingAppUpdate by mutableStateOf(false)
  private var appUpdateProgress by mutableStateOf<Float?>(null)
  private var appUpdateStatus by mutableStateOf("")
  private var appUpdateError by mutableStateOf("")
  private var downloadedUpdateApk by mutableStateOf<File?>(null)
  private var awaitingUpdateUnknownSources by mutableStateOf(false)
  private var webViewRef: WebView? = null
  private var pendingAuthToken: String? = null
  private var fileChooserCallback: ValueCallback<Array<Uri>>? = null
  private var serverStartRequested = false
  @Volatile private var cancelDownload = false
  private val bgExecutor = Executors.newSingleThreadExecutor()

  private val updateInstallFeedbackReceiver = object : BroadcastReceiver() {
    override fun onReceive(context: Context?, intent: Intent?) {
      if (intent?.action != AppAutoUpdater.ACTION_INSTALL_FEEDBACK) return
      val ok = intent.getBooleanExtra(AppAutoUpdater.EXTRA_STATUS_OK, false)
      val pendingUser = intent.getBooleanExtra(AppAutoUpdater.EXTRA_STATUS_PENDING_USER, false)
      val msg = intent.getStringExtra(AppAutoUpdater.EXTRA_STATUS_MESSAGE).orEmpty()
      runOnUiThread {
        if (ok) {
          isInstallingAppUpdate = true
          appUpdateError = ""
          appUpdateProgress = 1f
          appUpdateStatus = msg.ifBlank { "Đã cài đặt xong! Đang khởi động lại app…" }
        } else if (pendingUser) {
          isInstallingAppUpdate = true
          appUpdateError = ""
          appUpdateProgress = 1f
          appUpdateStatus = msg
        } else {
          isInstallingAppUpdate = false
          appUpdateStatus = ""
          appUpdateError = msg.ifBlank { "Cài đặt cập nhật thất bại." }
        }
      }
    }
  }

  private val packageAddedReceiver = object : BroadcastReceiver() {
    override fun onReceive(context: Context?, intent: Intent?) {
      val pkg = intent?.data?.schemeSpecificPart ?: return
      if (pkg == TermuxX11Manager.TERMUX_X11_PKG) {
        onX11StateRefresh(justInstalled = true)
      }
    }
  }

  private val notifLauncher = registerForActivityResult(
    ActivityResultContracts.RequestPermission(),
  ) { }

  private val runCmdPermLauncher = registerForActivityResult(
    ActivityResultContracts.RequestPermission(),
  ) { granted ->
    runCmdPermGranted = granted
    if (granted) {
      Toast.makeText(this, "Đã cấp quyền chạy lệnh Termux!", Toast.LENGTH_SHORT).show()
      triggerBackgroundX11Bridge(if (readyPort > 0) readyPort else 8765, launchApp = false, force = true)
    } else {
      bridgeStatusText = "Chưa được cấp quyền RUN_COMMAND. Hãy mở Cài đặt ứng dụng → Quyền bổ sung hoặc chạy lệnh thủ công."
    }
  }

  private val filePickerLauncher = registerForActivityResult(
    ActivityResultContracts.GetContent(),
  ) { uri ->
    fileChooserCallback?.onReceiveValue(if (uri != null) arrayOf(uri) else null)
    fileChooserCallback = null
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    enableEdgeToEdge()

    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
      ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
    ) {
      notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    val filter = IntentFilter(Intent.ACTION_PACKAGE_ADDED).apply { addDataScheme("package") }
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
      registerReceiver(packageAddedReceiver, filter, Context.RECEIVER_EXPORTED)
      registerReceiver(
        updateInstallFeedbackReceiver,
        IntentFilter(AppAutoUpdater.ACTION_INSTALL_FEEDBACK),
        Context.RECEIVER_NOT_EXPORTED,
      )
    } else {
      @Suppress("DEPRECATION")
      registerReceiver(packageAddedReceiver, filter)
      @Suppress("DEPRECATION")
      registerReceiver(updateInstallFeedbackReceiver, IntentFilter(AppAutoUpdater.ACTION_INSTALL_FEEDBACK))
    }

    AppAutoUpdater.cleanupObsoleteApk(this)
    val justUpdated = AppAutoUpdater.consumeJustUpdatedCode(this)
    if (justUpdated > 0L) {
      Toast.makeText(
        this,
        "Đã cập nhật thành công lên Build $justUpdated (giữ nguyên dữ liệu)!",
        Toast.LENGTH_LONG,
      ).show()
    }

    // Hard gate: only start backend server after Termux:X11 is installed.
    val cachedApk = TermuxX11Manager.getApkCacheFile(this)
    if (cachedApk.isFile && cachedApk.length() > 100_000L) {
      downloadedApkFile = cachedApk
    }
    onX11StateRefresh(justInstalled = false)
    handleAuthDeepLink(intent)
    checkAppUpdateOnStartup()

    onBackPressedDispatcher.addCallback(
      this,
      object : OnBackPressedCallback(true) {
        override fun handleOnBackPressed() {
          val wv = webViewRef
          if (wv != null && wv.canGoBack()) {
            wv.goBack()
          } else {
            moveTaskToBack(true)
          }
        }
      },
    )

    setContent {
      LaunchedEffect(x11Installed) {
        if (!x11Installed) return@LaunchedEffect
        while (readyPort == 0 && errorMessage.isBlank()) {
          val p = OnLuyenServerService.serverPort
          val err = OnLuyenServerService.startupError
          bootStage = OnLuyenServerService.statusStage
          if (p > 0) {
            readyPort = p
            triggerBackgroundX11Bridge(p, launchApp = autoLaunchOnInstall)
            autoLaunchOnInstall = false
            break
          }
          if (err.isNotBlank()) {
            errorMessage = err
            break
          }
          delay(120L)
        }
      }

      Surface(
        modifier = Modifier
          .fillMaxSize()
          .background(Color(0xFF090D13))
          .safeDrawingPadding(),
        color = Color(0xFF090D13),
      ) {
        when {
          !x11Installed -> {
            renderTermuxX11Gate()
          }
          !x11SessionConfirmed -> {
            renderTermuxX11ConnectGate()
          }
          errorMessage.isNotBlank() -> {
            Column(
              modifier = Modifier
                .fillMaxSize()
                .padding(24.dp)
                .verticalScroll(rememberScrollState()),
              verticalArrangement = Arrangement.Center,
              horizontalAlignment = Alignment.CenterHorizontally,
            ) {
              Text(
                "Không khởi động được OnLuyen Studio (${OnLuyenServerService.BUILD_LABEL})",
                color = Color(0xFFEF4444),
                fontSize = 17.sp,
                fontWeight = FontWeight.Bold,
              )
              Spacer(modifier = Modifier.height(10.dp))
              Surface(
                modifier = Modifier.fillMaxWidth(),
                color = Color(0xFF131922),
                shape = RoundedCornerShape(12.dp),
              ) {
                Text(
                  errorMessage,
                  color = Color(0xFFA2B0C2),
                  fontSize = 12.sp,
                  fontFamily = FontFamily.Monospace,
                  modifier = Modifier.padding(12.dp),
                )
              }
              Spacer(modifier = Modifier.height(16.dp))
              Row(horizontalArrangement = Arrangement.Center) {
                Button(
                  onClick = {
                    OnLuyenServerService.clearStartupError()
                    errorMessage = ""
                    readyPort = 0
                    serverStartRequested = false
                    startBackendServiceOnce()
                  },
                  colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF6857F5)),
                ) {
                  Text("Thử lại", color = Color.White, fontWeight = FontWeight.Bold)
                }
                Spacer(modifier = Modifier.width(10.dp))
                OutlinedButton(
                  onClick = {
                    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    cm.setPrimaryClip(ClipData.newPlainText("OnLuyen Error", errorMessage))
                    Toast.makeText(this@MainActivity, "Đã sao chép lỗi", Toast.LENGTH_SHORT).show()
                  },
                ) {
                  Text("Sao chép lỗi", color = Color(0xFFE2E8F0))
                }
              }
            }
          }
          readyPort == 0 -> {
            Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
              Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier.padding(24.dp),
              ) {
                CircularProgressIndicator(color = Color(0xFF6857F5))
                Spacer(modifier = Modifier.height(14.dp))
                Text(
                  "Đang khởi chạy OnLuyen Studio (${OnLuyenServerService.BUILD_LABEL})…",
                  color = Color(0xFFF0F4F8),
                  fontSize = 15.sp,
                  fontWeight = FontWeight.SemiBold,
                  textAlign = TextAlign.Center,
                )
                Spacer(modifier = Modifier.height(6.dp))
                Text(bootStage, color = Color(0xFF94A3B8), fontSize = 12.sp, textAlign = TextAlign.Center)
                if (bridgeStatusText.isNotBlank()) {
                  Spacer(modifier = Modifier.height(8.dp))
                  Text(bridgeStatusText, color = Color(0xFF7EE8C0), fontSize = 11.5.sp, textAlign = TextAlign.Center)
                }
              }
            }
          }
          else -> {
            val baseUrl = "http://127.0.0.1:$readyPort/"
            Column(modifier = Modifier.fillMaxSize()) {
              renderAppUpdateBannerIfNeeded()
              AndroidView(
                modifier = Modifier.fillMaxWidth().weight(1f),
                factory = { ctx -> createDashboardWebView(ctx, baseUrl) },
              )
            }
          }
        }
      }
    }
  }

  @androidx.compose.runtime.Composable
  private fun renderTermuxX11Gate() {
    Column(
      modifier = Modifier
        .fillMaxSize()
        .padding(22.dp)
        .verticalScroll(rememberScrollState()),
      verticalArrangement = Arrangement.Center,
      horizontalAlignment = Alignment.CenterHorizontally,
    ) {
      Surface(
        modifier = Modifier.fillMaxWidth(),
        color = Color(0xFF131922),
        shape = RoundedCornerShape(22.dp),
      ) {
        Column(
          modifier = Modifier.padding(22.dp),
          horizontalAlignment = Alignment.CenterHorizontally,
        ) {
          Surface(
            color = Color(0x336857F5),
            shape = RoundedCornerShape(999.dp),
          ) {
            Text(
              OnLuyenServerService.BUILD_LABEL,
              color = Color(0xFFB7A4FF),
              fontSize = 11.5.sp,
              fontWeight = FontWeight.Bold,
              modifier = Modifier.padding(horizontal = 12.dp, vertical = 5.dp),
            )
          }
          Spacer(modifier = Modifier.height(14.dp))
          Text(
            "Yêu cầu cài đặt Termux:X11",
            color = Color(0xFFF4F0E8),
            fontSize = 21.sp,
            fontWeight = FontWeight.ExtraBold,
            textAlign = TextAlign.Center,
          )
          Spacer(modifier = Modifier.height(10.dp))
          Text(
            "Trước khi mở OnLuyen Studio trên Android, bạn cần tải và cài Termux:X11 để kết nối chạy giao diện web.",
            color = Color(0xFFA2B0C2),
            fontSize = 13.sp,
            lineHeight = 19.sp,
            textAlign = TextAlign.Center,
          )

          val needsPerm = !TermuxX11Manager.canInstallUnknownApps(this@MainActivity)
          val hasApk = downloadedApkFile != null
          val stepLabel = when {
            isDownloadingX11 -> "Đang tải gói cài đặt Termux:X11 từ GitHub…"
            hasApk && needsPerm -> "Bước 1/2: Cấp quyền cài ứng dụng không xác định"
            hasApk -> "Bước 2/2: Bấm nút xanh bên dưới để cài đặt"
            else -> "Bấm nút bên dưới để tự tải & cài Termux:X11"
          }
          Spacer(modifier = Modifier.height(12.dp))
          Surface(
            modifier = Modifier.fillMaxWidth(),
            color = if (hasApk && !needsPerm) Color(0x2610B981) else Color(0x266857F5),
            shape = RoundedCornerShape(12.dp),
          ) {
            Text(
              stepLabel,
              color = if (hasApk && !needsPerm) Color(0xFF6EE7B7) else Color(0xFFC4B5FD),
              fontSize = 12.sp,
              fontWeight = FontWeight.SemiBold,
              textAlign = TextAlign.Center,
              modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
            )
          }

          Spacer(modifier = Modifier.height(12.dp))
          Button(
            onClick = { startDownloadAndInstallX11() },
            enabled = !isDownloadingX11,
            modifier = Modifier
              .fillMaxWidth()
              .height(52.dp),
            shape = RoundedCornerShape(14.dp),
            colors = ButtonDefaults.buttonColors(
              containerColor = if (hasApk && !needsPerm) Color(0xFF10B981) else Color(0xFF6857F5),
              disabledContainerColor = Color(0x666857F5),
            ),
          ) {
            val label = when {
              isDownloadingX11 -> "Đang tải Termux:X11…"
              hasApk && needsPerm -> "1. Cấp quyền cài đặt"
              hasApk -> "2. Cài đặt Termux:X11 ngay"
              else -> "Tải & cài đặt Termux:X11"
            }
            Text(
              label,
              color = if (hasApk && !needsPerm) Color(0xFF06281D) else Color.White,
              fontSize = 15.sp,
              fontWeight = FontWeight.ExtraBold,
            )
          }

          if (isDownloadingX11 || downloadStatus.isNotBlank()) {
            Spacer(modifier = Modifier.height(14.dp))
            val frac = downloadProgress
            if (frac != null) {
              LinearProgressIndicator(
                progress = { frac },
                modifier = Modifier
                  .fillMaxWidth()
                  .height(10.dp)
                  .clip(RoundedCornerShape(999.dp)),
                color = Color(0xFF6857F5),
                trackColor = Color(0xFF252D3D),
              )
            } else {
              LinearProgressIndicator(
                modifier = Modifier
                  .fillMaxWidth()
                  .height(10.dp)
                  .clip(RoundedCornerShape(999.dp)),
                color = Color(0xFF6857F5),
                trackColor = Color(0xFF252D3D),
              )
            }
            Spacer(modifier = Modifier.height(8.dp))
            Text(
              downloadStatus,
              color = Color(0xFF7EE8C0),
              fontSize = 12.sp,
              fontWeight = FontWeight.SemiBold,
              textAlign = TextAlign.Center,
            )
          }

          if (downloadError.isNotBlank()) {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
              modifier = Modifier.fillMaxWidth(),
              color = Color(0x26EF4444),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text(
                downloadError,
                color = Color(0xFFFF8A9B),
                fontSize = 12.sp,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(10.dp),
              )
            }
          }

          if (hasApk && !isDownloadingX11) {
            Spacer(modifier = Modifier.height(10.dp))
            OutlinedButton(
              onClick = {
                downloadedApkFile = null
                startDownloadAndInstallX11()
              },
              modifier = Modifier.fillMaxWidth().height(44.dp),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text("Tải lại APK mới nhất", color = Color(0xFFA2B0C2), fontSize = 12.5.sp)
            }
          }

          Spacer(modifier = Modifier.height(10.dp))
          Surface(
            modifier = Modifier.fillMaxWidth(),
            color = Color(0xFF0B1018),
            shape = RoundedCornerShape(12.dp),
          ) {
            Text(
              TermuxX11Manager.REPO_URL,
              color = Color(0xFF7DB4FF),
              fontSize = 11.sp,
              fontFamily = FontFamily.Monospace,
              textAlign = TextAlign.Center,
              modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
            )
          }

          Spacer(modifier = Modifier.height(10.dp))
          Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
          ) {
            OutlinedButton(
              onClick = { openExternalUrlSafe(TermuxX11Manager.REPO_URL) },
              modifier = Modifier.weight(1f).height(44.dp),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text("Mở GitHub", color = Color(0xFFE2E8F0), fontSize = 12.5.sp)
            }
            OutlinedButton(
              onClick = { onX11StateRefresh(justInstalled = true) },
              modifier = Modifier.weight(1f).height(44.dp),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text("Kiểm tra lại", color = Color(0xFFE2E8F0), fontSize = 12.5.sp)
            }
          }
        }
      }
    }
  }

  @androidx.compose.runtime.Composable
  private fun renderAppUpdateBannerIfNeeded() {
    val upd = availableAppUpdate ?: return
    if (updateBannerDismissed) return
    Surface(
      modifier = Modifier
        .fillMaxWidth()
        .padding(horizontal = 10.dp, vertical = 6.dp),
      color = Color(0xFF1A1F32),
      shape = RoundedCornerShape(14.dp),
      shadowElevation = 6.dp,
    ) {
      Column(modifier = Modifier.padding(12.dp)) {
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Column(modifier = Modifier.weight(1f)) {
            Text(
              "Có bản mới v${upd.version} · Build ${upd.versionCode}",
              color = Color(0xFFF4F0E8),
              fontSize = 13.sp,
              fontWeight = FontWeight.Bold,
            )
            Text(
              appUpdateStatus.ifBlank {
                if (appUpdateError.isNotBlank()) appUpdateError
                else "Cập nhật code OTA trực tiếp bên trong app — không cần cài APK."
              },
              color = if (appUpdateError.isNotBlank()) Color(0xFFFF8A9B) else Color(0xFF94A3B8),
              fontSize = 11.5.sp,
              lineHeight = 15.sp,
            )
          }
          Spacer(modifier = Modifier.width(8.dp))
          OutlinedButton(
            onClick = { updateBannerDismissed = true },
            enabled = !isDownloadingAppUpdate && !isInstallingAppUpdate,
          ) {
            Text("Sau", color = Color(0xFFCBD5E1), fontSize = 11.5.sp)
          }
        }
        if (isDownloadingAppUpdate || isInstallingAppUpdate) {
          Spacer(modifier = Modifier.height(8.dp))
          val frac = appUpdateProgress
          if (frac != null) {
            LinearProgressIndicator(
              progress = { frac },
              modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
              color = Color(0xFF10B981),
              trackColor = Color(0xFF283247),
            )
          } else {
            LinearProgressIndicator(
              modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
              color = Color(0xFF10B981),
              trackColor = Color(0xFF283247),
            )
          }
        } else {
          Spacer(modifier = Modifier.height(8.dp))
          Button(
            onClick = { startInPlaceAppUpdate(upd) },
            modifier = Modifier.fillMaxWidth().height(38.dp),
            shape = RoundedCornerShape(10.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF6857F5)),
          ) {
            Text(
              "Cập nhật code ngay (không cài APK)",
              color = Color.White,
              fontSize = 12.5.sp,
              fontWeight = FontWeight.Bold,
            )
          }
        }
      }
    }
  }

  private fun checkAppUpdateOnStartup() {
    bgExecutor.execute {
      val upd = AppAutoUpdater.checkForUpdate(applicationContext)
      if (upd != null) {
        runOnUiThread {
          availableAppUpdate = upd
          updateBannerDismissed = false
        }
      }
    }
  }

  private fun startInPlaceAppUpdate(upd: AppUpdateInfo) {
    if (isDownloadingAppUpdate || isInstallingAppUpdate) return
    isDownloadingAppUpdate = true
    appUpdateError = ""
    appUpdateProgress = null
    appUpdateStatus = "Đang tải code OTA v${upd.version} · Build ${upd.versionCode}…"
    bgExecutor.execute {
      try {
        AppAutoUpdater.downloadAndApplyOtaBundle(applicationContext, upd) { p ->
          runOnUiThread {
            appUpdateProgress = p.fraction
            appUpdateStatus = p.statusText
          }
        }
        runOnUiThread {
          isDownloadingAppUpdate = false
          isInstallingAppUpdate = true
          appUpdateProgress = 1f
          appUpdateStatus = "Cập nhật xong! Đang tự khởi động lại app…"
        }
        Thread.sleep(650L)
        runOnUiThread {
          try { webViewRef?.clearCache(true) } catch (_: Throwable) {}
          AppAutoUpdater.restartAppProcess(this@MainActivity)
        }
      } catch (t: Throwable) {
        runOnUiThread {
          isDownloadingAppUpdate = false
          isInstallingAppUpdate = false
          appUpdateProgress = null
          appUpdateStatus = ""
          appUpdateError = t.message ?: "Không tải được gói cập nhật code OTA từ GitHub."
        }
      }
    }
  }

  private fun openUpdateInstaller(apk: File, targetVersionCode: Long) {
    isInstallingAppUpdate = true
    appUpdateError = ""
    bgExecutor.execute {
      try {
        val started = AppAutoUpdater.installApkWithSession(
          context = this,
          apkFile = apk,
          targetVersionCode = targetVersionCode,
        ) { p ->
          runOnUiThread {
            appUpdateProgress = p.fraction
            appUpdateStatus = p.statusText
          }
        }
        runOnUiThread {
          if (!started) {
            isInstallingAppUpdate = false
            awaitingUpdateUnknownSources = true
            appUpdateStatus = "Hãy bật \"Cài đặt ứng dụng không xác định\" rồi quay lại để cài ngầm."
          } else {
            awaitingUpdateUnknownSources = false
          }
        }
      } catch (t: Throwable) {
        runOnUiThread {
          isInstallingAppUpdate = false
          appUpdateError = "Không mở được trình cài đặt: ${t.message ?: t.javaClass.simpleName}"
        }
      }
    }
  }

  private fun copyTextWithToast(label: String, text: String, toastMsg: String) {
    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    cm.setPrimaryClip(ClipData.newPlainText(label, text))
    Toast.makeText(this, toastMsg, Toast.LENGTH_SHORT).show()
  }

  private fun refreshTermuxPermissionState() {
    termuxInstalled = TermuxX11Manager.isTermuxInstalled(this)
    runCmdPermGranted = termuxInstalled && TermuxX11Manager.hasRunCommandPermission(this)
  }

  @androidx.compose.runtime.Composable
  private fun renderTermuxX11ConnectGate() {
    Column(
      modifier = Modifier
        .fillMaxSize()
        .padding(20.dp)
        .verticalScroll(rememberScrollState()),
      verticalArrangement = Arrangement.Center,
      horizontalAlignment = Alignment.CenterHorizontally,
    ) {
      Surface(
        modifier = Modifier.fillMaxWidth(),
        color = Color(0xFF131922),
        shape = RoundedCornerShape(22.dp),
      ) {
        Column(
          modifier = Modifier.padding(22.dp),
          horizontalAlignment = Alignment.CenterHorizontally,
        ) {
          Surface(
            color = if (x11CommandSent) Color(0x2610B981) else Color(0x266857F5),
            shape = RoundedCornerShape(999.dp),
          ) {
            Text(
              if (x11CommandSent) "Termux:X11 đã kết nối · ${OnLuyenServerService.BUILD_LABEL}" else "Kết nối tự động · ${OnLuyenServerService.BUILD_LABEL}",
              color = if (x11CommandSent) Color(0xFF6EE7B7) else Color(0xFFC4B5FD),
              fontSize = 11.5.sp,
              fontWeight = FontWeight.Bold,
              modifier = Modifier.padding(horizontal = 12.dp, vertical = 5.dp),
            )
          }
          Spacer(modifier = Modifier.height(14.dp))
          if (!x11CommandSent && bridgeStatusText.isBlank()) {
            CircularProgressIndicator(color = Color(0xFF6857F5))
            Spacer(modifier = Modifier.height(14.dp))
          }
          Text(
            if (x11CommandSent) "Đã kết nối Termux:X11 (:0)" else "Đang tự kết nối Termux:X11 (:0)…",
            color = Color(0xFFF4F0E8),
            fontSize = 20.sp,
            fontWeight = FontWeight.ExtraBold,
            textAlign = TextAlign.Center,
          )
          Spacer(modifier = Modifier.height(8.dp))
          Text(
            "OnLuyen Studio tự khởi chạy `CmdEntryPoint :0` trực tiếp bằng `app_process` — không cần cài Termux và không cần dán lệnh thủ công.",
            color = Color(0xFFA2B0C2),
            fontSize = 12.5.sp,
            lineHeight = 18.sp,
            textAlign = TextAlign.Center,
          )
          if (bridgeStatusText.isNotBlank()) {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
              modifier = Modifier.fillMaxWidth(),
              color = if (x11CommandSent) Color(0x2610B981) else Color(0x26F59E0B),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text(
                bridgeStatusText,
                color = if (x11CommandSent) Color(0xFF6EE7B7) else Color(0xFFFDE68A),
                fontSize = 11.5.sp,
                lineHeight = 16.sp,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(10.dp),
              )
            }
          }
          Spacer(modifier = Modifier.height(16.dp))
          Button(
            onClick = {
              bridgeStatusText = ""
              triggerBackgroundX11Bridge(if (readyPort > 0) readyPort else 8765, launchApp = false, force = true)
            },
            modifier = Modifier
              .fillMaxWidth()
              .height(50.dp),
            shape = RoundedCornerShape(14.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF6857F5)),
          ) {
            Text(
              if (x11CommandSent) "Vào OnLuyen Studio ngay" else "Thử kết nối lại tự động",
              color = Color.White,
              fontSize = 14.5.sp,
              fontWeight = FontWeight.ExtraBold,
            )
          }
          Spacer(modifier = Modifier.height(10.dp))
          Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
          ) {
            OutlinedButton(
              onClick = {
                awaitingX11Return = true
                TermuxX11Manager.launchTermuxX11(this@MainActivity)
              },
              modifier = Modifier
                .weight(1f)
                .height(44.dp),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text("Mở Termux:X11", color = Color(0xFFE2E8F0), fontSize = 12.sp)
            }
            OutlinedButton(
              onClick = {
                awaitingX11Return = false
                x11SessionConfirmed = true
              },
              modifier = Modifier
                .weight(1f)
                .height(44.dp),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text("Tiếp tục vào tool", color = Color(0xFFE2E8F0), fontSize = 12.sp)
            }
          }
          if (termuxInstalled && !runCmdPermGranted) {
            Spacer(modifier = Modifier.height(8.dp))
            OutlinedButton(
              onClick = {
                try {
                  runCmdPermLauncher.launch(TermuxX11Manager.RUN_COMMAND_PERMISSION)
                } catch (_: Throwable) {
                  val i = Intent(
                    android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:$packageName"),
                  )
                  startActivity(i)
                }
              },
              modifier = Modifier.fillMaxWidth().height(42.dp),
              shape = RoundedCornerShape(12.dp),
            ) {
              Text("Dự phòng: cấp quyền RUN_COMMAND", color = Color(0xFF94A3B8), fontSize = 11.5.sp)
            }
          }
        }
      }
    }
  }

  override fun onResume() {
    super.onResume()
    refreshTermuxPermissionState()
    val wasInstalled = x11Installed
    val nowInstalled = TermuxX11Manager.isX11Installed(this)
    if (!wasInstalled && nowInstalled) {
      onX11StateRefresh(justInstalled = true)
      return
    }
    if (nowInstalled && awaitingX11Return) {
      awaitingX11Return = false
      x11SessionConfirmed = true
      triggerBackgroundX11Bridge(if (readyPort > 0) readyPort else 8765, launchApp = false)
      return
    }
    if (awaitingUpdateUnknownSources && TermuxX11Manager.canInstallUnknownApps(this)) {
      awaitingUpdateUnknownSources = false
      val target = availableAppUpdate?.versionCode ?: 0L
      downloadedUpdateApk?.let { openUpdateInstaller(it, target) }
      return
    }
    if (!nowInstalled && awaitingUnknownSources && TermuxX11Manager.canInstallUnknownApps(this)) {
      awaitingUnknownSources = false
      downloadedApkFile?.let { apk ->
        try {
          downloadStatus = "Đang mở trình cài đặt Termux:X11…"
          TermuxX11Manager.launchApkInstaller(this, apk)
        } catch (t: Throwable) {
          downloadError = "Không mở được trình cài đặt: ${t.message ?: t.javaClass.simpleName}"
        }
      }
    }
  }

  private fun onX11StateRefresh(justInstalled: Boolean) {
    refreshTermuxPermissionState()
    val installed = TermuxX11Manager.isX11Installed(this)
    x11Installed = installed
    if (installed) {
      downloadError = ""
      if (justInstalled) {
        autoLaunchOnInstall = true
        x11SessionConfirmed = true
        downloadStatus = "Đã cài Termux:X11! Đang mở và kết nối…"
        TermuxX11Manager.launchTermuxX11(this)
      } else if (!coldStartBridgeSent) {
        coldStartBridgeSent = true
        triggerBackgroundX11Bridge(if (readyPort > 0) readyPort else 8765, launchApp = false)
      }
      startBackendServiceOnce()
      if (readyPort > 0) {
        triggerBackgroundX11Bridge(readyPort, launchApp = justInstalled)
      }
    } else if (justInstalled) {
      downloadError = "Chưa phát hiện ứng dụng Termux:X11 (com.termux.x11). Vui lòng hoàn tất cài đặt trước khi mở tool."
    }
  }

  private fun startDownloadAndInstallX11() {
    val existing = downloadedApkFile
    if (existing != null && existing.isFile && existing.length() > 100_000L && !isDownloadingX11) {
      openInstallerForApk(existing)
      return
    }
    if (isDownloadingX11) return
    cancelDownload = false
    isDownloadingX11 = true
    downloadProgress = null
    downloadError = ""
    downloadStatus = "Đang kết nối GitHub…"
    bgExecutor.execute {
      try {
        val apk = TermuxX11Manager.downloadApkWithProgress(
          context = applicationContext,
          isCancelled = { cancelDownload },
          onProgress = { prog ->
            runOnUiThread {
              downloadProgress = prog.fraction
              downloadStatus = prog.statusText
            }
          },
        )
        runOnUiThread {
          isDownloadingX11 = false
          downloadProgress = 1f
          downloadedApkFile = apk
          openInstallerForApk(apk)
        }
      } catch (t: Throwable) {
        runOnUiThread {
          isDownloadingX11 = false
          downloadProgress = null
          downloadStatus = ""
          downloadError = t.message ?: "Tải Termux:X11 thất bại. Hãy thử bấm Mở GitHub."
        }
      }
    }
  }

  private fun openInstallerForApk(apk: File) {
    try {
      val opened = TermuxX11Manager.launchApkInstaller(this, apk)
      if (!opened) {
        awaitingUnknownSources = true
        downloadStatus = "Hãy bật quyền \"Cài đặt ứng dụng không xác định\" cho OnLuyen Studio rồi quay lại."
      } else {
        awaitingUnknownSources = false
        downloadStatus = "Hãy bấm Cài đặt trên hộp thoại Android. Sau khi xong, tool sẽ tự động mở và kết nối Termux:X11."
      }
    } catch (t: Throwable) {
      downloadError = "Không mở được trình cài đặt APK: ${t.message ?: t.javaClass.simpleName}"
    }
  }

  private fun triggerBackgroundX11Bridge(port: Int, launchApp: Boolean, force: Boolean = false) {
    if (bridgeStarted && !launchApp && !force) return
    bridgeStarted = true
    bgExecutor.execute {
      val res = TermuxX11Manager.connectInBackground(
        context = applicationContext,
        dashboardPort = port,
        autoLaunchApp = launchApp,
      )
      val homeDir = File(filesDir, "onluyen_home").absolutePath
      val runtimeDir = TermuxX11Manager.getX11RuntimeDir(applicationContext).absolutePath
      val xkbRoot = TermuxX11Manager.getX11XkbDir(applicationContext).absolutePath
      OnLuyenServerService.syncX11EnvToPython(
        homeDir = homeDir,
        display = res.display,
        installed = res.x11Installed,
        termuxInstalled = res.termuxInstalled,
        connected = res.x11Installed && res.commandDispatched,
        runtimeDir = runtimeDir,
        xkbRoot = xkbRoot,
      )
      runOnUiThread {
        termuxInstalled = res.termuxInstalled
        runCmdPermGranted = res.hasRunCommandPerm
        x11CommandSent = res.commandDispatched
        bridgeStatusText = res.detail
        if (res.commandDispatched) {
          x11SessionConfirmed = true
        }
      }
    }
  }

  override fun onNewIntent(intent: Intent) {
    super.onNewIntent(intent)
    handleAuthDeepLink(intent)
  }

  private fun startBackendServiceOnce() {
    if (serverStartRequested && OnLuyenServerService.serverPort > 0) return
    serverStartRequested = true
    val svc = Intent(this, OnLuyenServerService::class.java).apply {
      action = OnLuyenServerService.ACTION_START
    }
    ContextCompat.startForegroundService(this, svc)
  }

  private fun handleAuthDeepLink(intent: Intent?) {
    val data = intent?.data ?: return
    if (data.scheme == "onluyenstudio" && data.host == "auth") {
      val token = data.getQueryParameter("token") ?: return
      pendingAuthToken = token
      applyAuthTokenToWebView(token)
    }
  }

  private fun applyAuthTokenToWebView(token: String) {
    val wv = webViewRef ?: return
    val quoted = JSONObject.quote(token)
    pendingAuthToken = null
    wv.post {
      wv.evaluateJavascript(
        "try{localStorage.setItem('onluyen.dashboard.auth_token',$quoted);if(typeof refreshUserSession==='function'){refreshUserSession().then(function(){location.reload();});}else{location.reload();}}catch(e){}",
        null,
      )
    }
  }

  private fun openExternalUrlSafe(url: String) {
    val parsed = try { Uri.parse(url) } catch (_: Throwable) { return }
    val scheme = (parsed.scheme ?: "").lowercase()
    if (scheme != "https" && scheme != "http") return
    try {
      startActivity(Intent(Intent.ACTION_VIEW, parsed))
    } catch (_: Throwable) {}
  }

  @SuppressLint("SetJavaScriptEnabled")
  private fun createDashboardWebView(ctx: Context, initialUrl: String): WebView {
    return WebView(ctx).apply {
      layoutParams = ViewGroup.LayoutParams(
        ViewGroup.LayoutParams.MATCH_PARENT,
        ViewGroup.LayoutParams.MATCH_PARENT,
      )
      val prefs = ctx.getSharedPreferences("onluyen_studio_ui", Context.MODE_PRIVATE)
      if (prefs.getString("last_build", "") != OnLuyenServerService.BUILD_LABEL) {
        try { clearCache(true) } catch (_: Throwable) {}
        prefs.edit().putString("last_build", OnLuyenServerService.BUILD_LABEL).apply()
      }
      settings.apply {
        javaScriptEnabled = true
        domStorageEnabled = true
        allowFileAccess = true
        allowContentAccess = true
        setSupportZoom(false)
        builtInZoomControls = false
        displayZoomControls = false
        textZoom = 100
        cacheMode = WebSettings.LOAD_NO_CACHE
        mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
      }
      val targetWebView = this
      CookieManager.getInstance().apply {
        setAcceptCookie(true)
        setAcceptThirdPartyCookies(targetWebView, true)
      }
      addJavascriptInterface(AndroidBridge(), "OnLuyenAndroid")
      webViewClient = object : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
          val u = request?.url ?: return false
          val host = (u.host ?: "").lowercase()
          if (host == "127.0.0.1" || host == "localhost") {
            return false
          }
          try {
            startActivity(Intent(Intent.ACTION_VIEW, u))
          } catch (_: Throwable) {}
          return true
        }
      }
      webChromeClient = object : WebChromeClient() {
        override fun onShowFileChooser(
          webView: WebView?,
          filePathCallback: ValueCallback<Array<Uri>>?,
          fileChooserParams: FileChooserParams?,
        ): Boolean {
          fileChooserCallback?.onReceiveValue(null)
          fileChooserCallback = filePathCallback
          filePickerLauncher.launch("*/*")
          return true
        }
      }
      loadUrl(initialUrl)
      webViewRef = this
      pendingAuthToken?.let { applyAuthTokenToWebView(it) }
    }
  }

  override fun onDestroy() {
    cancelDownload = true
    try { unregisterReceiver(packageAddedReceiver) } catch (_: Throwable) {}
    try { unregisterReceiver(updateInstallFeedbackReceiver) } catch (_: Throwable) {}
    try { webViewRef?.destroy() } catch (_: Throwable) {}
    webViewRef = null
    bgExecutor.shutdownNow()
    super.onDestroy()
  }

  private inner class AndroidBridge {
    @JavascriptInterface
    fun openExternalAuth(url: String, @Suppress("UNUSED_PARAMETER") ticket: String) {
      openExternalUrl(url)
    }

    @JavascriptInterface
    fun restartAfterOtaUpdate(): Boolean {
      runOnUiThread {
        try { webViewRef?.clearCache(true) } catch (_: Throwable) {}
        AppAutoUpdater.restartAppProcess(this@MainActivity)
      }
      return true
    }

    @JavascriptInterface
    fun triggerInAppUpdate(): Boolean {
      runOnUiThread {
        val existing = availableAppUpdate
        if (existing != null) {
          updateBannerDismissed = false
          startInPlaceAppUpdate(existing)
        } else {
          bgExecutor.execute {
            val upd = AppAutoUpdater.checkForUpdate(applicationContext)
            if (upd != null) {
              runOnUiThread {
                availableAppUpdate = upd
                updateBannerDismissed = false
                startInPlaceAppUpdate(upd)
              }
            } else {
              runOnUiThread {
                Toast.makeText(this@MainActivity, "Đã ở phiên bản mới nhất!", Toast.LENGTH_SHORT).show()
              }
            }
          }
        }
      }
      return true
    }

    @JavascriptInterface
    fun openExternalUrl(url: String) {
      runOnUiThread { openExternalUrlSafe(url) }
    }

    @JavascriptInterface
    fun openTermuxX11(): Boolean {
      return TermuxX11Manager.launchTermuxX11(this@MainActivity)
    }

    @JavascriptInterface
    fun isTermuxX11Installed(): Boolean {
      return TermuxX11Manager.isX11Installed(this@MainActivity)
    }

    @JavascriptInterface
    fun reconnectTermuxX11(): String {
      val res = TermuxX11Manager.connectInBackground(
        context = applicationContext,
        dashboardPort = readyPort,
        autoLaunchApp = false,
      )
      return JSONObject()
        .put("x11_installed", res.x11Installed)
        .put("termux_installed", res.termuxInstalled)
        .put("has_run_command_perm", res.hasRunCommandPerm)
        .put("command_dispatched", res.commandDispatched)
        .put("x11_command", res.x11Command)
        .put("display", res.display)
        .put("detail", res.detail)
        .toString()
    }

    @JavascriptInterface
    fun runTermuxX11Command(): String {
      val res = TermuxX11Manager.connectInBackground(
        context = applicationContext,
        dashboardPort = readyPort,
        autoLaunchApp = true,
      )
      return JSONObject()
        .put("ok", res.commandDispatched)
        .put("x11_command", res.x11Command)
        .put("termux_installed", res.termuxInstalled)
        .put("has_run_command_perm", res.hasRunCommandPerm)
        .put("detail", res.detail)
        .toString()
    }
  }
}

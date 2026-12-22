package com.onluyen.quizpeek

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color as AndroidColor
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.onluyen.quizpeek.auth.AuthUser
import com.onluyen.quizpeek.auth.QuizPeekAuthManager
import com.onluyen.quizpeek.data.QuizPeekPrefs
import com.onluyen.quizpeek.service.QuizPeekOverlayService
import com.onluyen.quizpeek.ui.GeminiLoginActivity
import com.onluyen.quizpeek.update.QuizPeekAutoUpdater
import com.onluyen.quizpeek.update.QuizPeekUpdateInfo
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

class MainActivity : ComponentActivity() {
  private lateinit var prefs: QuizPeekPrefs

  private var hasOverlayPerm by mutableStateOf(false)
  private var serviceRunning by mutableStateOf(false)
  private var geminiLoggedIn by mutableStateOf(false)
  private var geminiEmail by mutableStateOf("")
  private var answerMode by mutableStateOf("fast")
  private var questionType by mutableStateOf("auto")
  private var newChatOnSolve by mutableStateOf(true)
  private var lastAnswer by mutableStateOf("")
  private var lastLabel by mutableStateOf("")
  private var statusMsg by mutableStateOf("")
  private var availableUpdate by mutableStateOf<QuizPeekUpdateInfo?>(null)
  private var updateDismissed by mutableStateOf(false)
  private var isCheckingUpdate by mutableStateOf(false)
  private var isDownloadingUpdate by mutableStateOf(false)
  private var updateProgress by mutableStateOf<Float?>(null)
  private var updateStatus by mutableStateOf("")
  private var updateError by mutableStateOf("")
  private var downloadedUpdateApk by mutableStateOf<File?>(null)
  private var awaitingUnknownSources by mutableStateOf(false)
  private var accountLoggedIn by mutableStateOf(false)
  private var accountUsername by mutableStateOf("")
  private var accountEmail by mutableStateOf("")
  private var accountRole by mutableStateOf("user")
  private var accountLicenseStatus by mutableStateOf("Chưa có key")
  private var passwordBusy by mutableStateOf(false)
  private var googleBusy by mutableStateOf(false)
  private var authWebViewRef: WebView? = null
  private val mainHandler = Handler(Looper.getMainLooper())
  private val updateExecutor = Executors.newSingleThreadExecutor()
  private val oauthExecutor = Executors.newSingleThreadExecutor()

  private val notifPermLauncher = registerForActivityResult(
    ActivityResultContracts.RequestPermission(),
  ) {
    requestScreenCaptureAndStartBubble()
  }

  private val overlayPermLauncher = registerForActivityResult(
    ActivityResultContracts.StartActivityForResult(),
  ) {
    refreshUiState()
  }

  private val projectionLauncher = registerForActivityResult(
    ActivityResultContracts.StartActivityForResult(),
  ) { result ->
    if (result.resultCode == Activity.RESULT_OK && result.data != null) {
      val svcIntent = Intent(this, QuizPeekOverlayService::class.java).apply {
        action = QuizPeekOverlayService.ACTION_START
        putExtra(QuizPeekOverlayService.EXTRA_RESULT_CODE, result.resultCode)
        putExtra(QuizPeekOverlayService.EXTRA_RESULT_DATA, result.data)
      }
      try {
        QuizPeekOverlayService.markStarting()
        ContextCompat.startForegroundService(this, svcIntent)
        serviceRunning = true
        statusMsg = "Đang khởi động bong bóng nổi…"
      } catch (t: Throwable) {
        serviceRunning = false
        statusMsg = "Không bật được bong bóng: ${t.message ?: t.javaClass.simpleName}"
      }
    } else {
      serviceRunning = QuizPeekOverlayService.isRunning
      statusMsg = "Bạn đã hủy cấp quyền chụp màn hình."
    }
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    prefs = QuizPeekPrefs(this)
    enableEdgeToEdge()
    refreshUiState()
    QuizPeekOverlayService.onStateChanged = {
      runOnUiThread {
        refreshUiState()
        val err = QuizPeekOverlayService.lastError
        if (err.isNotBlank()) {
          statusMsg = "Lỗi: $err"
        } else if (QuizPeekOverlayService.isRunning) {
          statusMsg = "Đã bật bong bóng nổi! Chuyển sang app/web thi và chạm bong bóng để chụp giải."
        }
      }
    }
    checkForUpdateAsync(manual = false)
    handleOAuthRedirectIntent(intent)
    if (accountLoggedIn && prefs.accountToken.isNotBlank() && prefs.accountUsernameKey.isNotBlank()) {
      refreshAccountSessionAsync()
    }

    setContent {
      Surface(
        modifier = Modifier
          .fillMaxSize()
          .background(Color(0xFF090D13))
          .safeDrawingPadding(),
        color = Color(0xFF090D13),
      ) {
        if (!accountLoggedIn) {
          AuthWebScreen()
        } else {
          MainControlScreen()
        }
      }
    }
  }

  override fun onNewIntent(intent: Intent) {
    super.onNewIntent(intent)
    handleOAuthRedirectIntent(intent)
  }

  private fun applyAuthenticatedUser(user: AuthUser, remember: Boolean? = null) {
    prefs.accountLoggedIn = true
    prefs.accountUsername = user.username
    prefs.accountUsernameKey = user.usernameKey
    prefs.accountEmail = user.email
    prefs.accountRole = user.role
    prefs.accountProvider = user.provider
    prefs.accountToken = user.token
    prefs.accountLicenseKey = user.licenseKey
    prefs.accountLicenseStatus = user.licenseStatus
    if (remember == true) prefs.rememberedUsername = user.username
    else if (remember == false) prefs.rememberedUsername = ""
    accountLoggedIn = true
    accountUsername = user.username
    accountEmail = user.email
    accountRole = user.role
    accountLicenseStatus = user.licenseStatus
  }

  private fun pushAuthJsResult(kind: String, ok: Boolean, message: String) {
    val wv = authWebViewRef ?: return
    val payload = JSONObject()
      .put("kind", kind)
      .put("ok", ok)
      .put("message", message)
      .toString()
    wv.post {
      wv.evaluateJavascript("if(window.onQuizPeekAuthResult){window.onQuizPeekAuthResult($payload);}", null)
    }
  }

  @SuppressLint("SetJavaScriptEnabled")
  @Composable
  private fun AuthWebScreen() {
    AndroidView(
      modifier = Modifier.fillMaxSize(),
      factory = { ctx ->
        WebView(ctx).apply {
          layoutParams = ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT,
          )
          setBackgroundColor(AndroidColor.parseColor("#07080D"))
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
          }
          addJavascriptInterface(QuizPeekAuthBridge(), "QuizPeekAuthBridge")
          webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
              val u = request?.url ?: return false
              val scheme = (u.scheme ?: "").lowercase()
              if (scheme == "file") return false
              if (scheme == "http" || scheme == "https") {
                openExternalUrl(u.toString())
                return true
              }
              return true
            }
          }
          loadUrl("file:///android_asset/auth/auth.html")
          authWebViewRef = this
        }
      },
      onRelease = { wv ->
        if (authWebViewRef === wv) authWebViewRef = null
        try { wv.destroy() } catch (_: Throwable) {}
      },
    )
  }

  private inner class QuizPeekAuthBridge {
    @JavascriptInterface
    fun getSavedUsername(): String = prefs.rememberedUsername

    @JavascriptInterface
    fun login(username: String, password: String, remember: Boolean) {
      runOnUiThread { performPasswordLogin(username, password, remember) }
    }

    @JavascriptInterface
    fun register(username: String, email: String, password: String) {
      runOnUiThread { performRegister(username, email, password) }
    }

    @JavascriptInterface
    fun googleLogin() {
      runOnUiThread { startGoogleSignIn() }
    }

    @JavascriptInterface
    fun cancelGoogle() {
      runOnUiThread {
        googleBusy = false
        QuizPeekAuthManager.cancelGoogleOAuth()
      }
    }

    @JavascriptInterface
    fun sendSupport(username: String, message: String) {
      updateExecutor.execute {
        val (ok, msg) = QuizPeekAuthManager.sendSupport(username, message)
        runOnUiThread { pushAuthJsResult("support", ok, msg) }
      }
    }

    @JavascriptInterface
    fun setTheme(theme: String) {
      runOnUiThread {
        val bg = if (theme == "light") AndroidColor.parseColor("#FFFFFF") else AndroidColor.parseColor("#07080D")
        authWebViewRef?.setBackgroundColor(bg)
      }
    }

    @JavascriptInterface
    fun openExternalUrl(url: String) {
      runOnUiThread { this@MainActivity.openExternalUrl(url) }
    }
  }

  private fun performPasswordLogin(username: String, password: String, remember: Boolean) {
    if (passwordBusy) return
    // Always cancel any stale Google OAuth listener so password login is never blocked.
    if (googleBusy) {
      googleBusy = false
      QuizPeekAuthManager.cancelGoogleOAuth()
    }
    passwordBusy = true
    updateExecutor.execute {
      val res = QuizPeekAuthManager.login(username, password)
      runOnUiThread {
        passwordBusy = false
        pushAuthJsResult("login", res.ok, res.message)
        if (res.ok && res.user != null) {
          mainHandler.postDelayed({ applyAuthenticatedUser(res.user, remember = remember) }, 360L)
        }
      }
    }
  }

  private fun performRegister(username: String, email: String, password: String) {
    if (passwordBusy) return
    if (googleBusy) {
      googleBusy = false
      QuizPeekAuthManager.cancelGoogleOAuth()
    }
    passwordBusy = true
    updateExecutor.execute {
      val res = QuizPeekAuthManager.register(username, email, password)
      runOnUiThread {
        passwordBusy = false
        pushAuthJsResult("register", res.ok, res.message)
        if (res.ok && res.user != null) {
          mainHandler.postDelayed({ applyAuthenticatedUser(res.user, remember = true) }, 520L)
        }
      }
    }
  }

  private fun startGoogleSignIn() {
    googleBusy = true
    oauthExecutor.execute {
      QuizPeekAuthManager.startGoogleLoopbackOAuth(applicationContext) { res ->
        runOnUiThread {
          googleBusy = false
          pushAuthJsResult("google", res.ok, res.message)
          if (res.ok && res.user != null) {
            mainHandler.postDelayed({ applyAuthenticatedUser(res.user, remember = true) }, 400L)
          }
        }
      }
    }
  }

  private fun handleOAuthRedirectIntent(intent: Intent?) {
    val data = intent?.data ?: return
    if (data.scheme == "quizpeek" && data.host == "auth") {
      // Loopback ServerSocket / local poll completes the exchange and updates UI automatically.
      return
    }
  }

  private fun refreshAccountSessionAsync() {
    val uk = prefs.accountUsernameKey
    val tok = prefs.accountToken
    if (uk.isBlank() || tok.isBlank()) return
    updateExecutor.execute {
      val res = QuizPeekAuthManager.refreshMe(uk, tok)
      runOnUiThread {
        if (res.ok && res.user != null) {
          applyAuthenticatedUser(res.user)
        }
      }
    }
  }

  private fun logoutAccount() {
    val u = prefs.accountUsername
    val uk = prefs.accountUsernameKey
    val em = prefs.accountEmail
    val tok = prefs.accountToken
    if (u.isNotBlank() || uk.isNotBlank()) {
      updateExecutor.execute { QuizPeekAuthManager.logout(u, uk, em, tok) }
    }
    googleBusy = false
    passwordBusy = false
    QuizPeekAuthManager.cancelGoogleOAuth()
    stopBubble()
    prefs.clearAccountSession()
    accountLoggedIn = false
    accountUsername = ""
    accountEmail = ""
    accountRole = "user"
    accountLicenseStatus = "Chưa có key"
  }

  private fun requestQuizPeekKey() {
    statusMsg = "Đang gửi yêu cầu key tới Discord (#yêu-cầu-key-qp)…"
    val u = prefs.accountUsername
    val em = prefs.accountEmail
    updateExecutor.execute {
      val (_, msg) = QuizPeekAuthManager.requestKey(u, em)
      runOnUiThread { statusMsg = msg }
    }
  }

  private fun openExternalUrl(url: String) {
    try {
      startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    } catch (_: Throwable) {}
  }

  override fun onResume() {
    super.onResume()
    refreshUiState()
    if (awaitingUnknownSources && QuizPeekAutoUpdater.canInstallUnknownApps(this)) {
      awaitingUnknownSources = false
      downloadedUpdateApk?.let { openUpdateInstaller(it) }
    }
  }

  override fun onDestroy() {
    QuizPeekAuthManager.cancelGoogleOAuth()
    QuizPeekOverlayService.onStateChanged = null
    authWebViewRef = null
    updateExecutor.shutdownNow()
    oauthExecutor.shutdownNow()
    super.onDestroy()
  }

  private fun checkForUpdateAsync(manual: Boolean) {
    if (isCheckingUpdate || isDownloadingUpdate) return
    isCheckingUpdate = true
    if (manual) {
      updateError = ""
      updateStatus = "Đang kiểm tra bản mới trên GitHub…"
    }
    updateExecutor.execute {
      val found = QuizPeekAutoUpdater.checkForUpdate(applicationContext)
      runOnUiThread {
        isCheckingUpdate = false
        if (found != null) {
          availableUpdate = found
          updateDismissed = false
          updateError = ""
          updateStatus = ""
        } else if (manual) {
          updateStatus = ""
          statusMsg = "Bạn đang dùng bản QuizPeek mới nhất (v${QuizPeekAutoUpdater.currentVersionName(this)})."
        }
      }
    }
  }

  private fun startInPlaceUpdate(info: QuizPeekUpdateInfo) {
    val existing = downloadedUpdateApk
    if (existing != null && existing.isFile && existing.length() > 200_000L) {
      openUpdateInstaller(existing)
      return
    }
    if (isDownloadingUpdate) return
    isDownloadingUpdate = true
    updateError = ""
    updateProgress = null
    updateStatus = "Đang tải QuizPeek v${info.version}…"
    updateExecutor.execute {
      try {
        val apk = QuizPeekAutoUpdater.downloadUpdateApk(applicationContext, info) { p ->
          runOnUiThread {
            updateProgress = p.fraction
            updateStatus = p.statusText
          }
        }
        runOnUiThread {
          isDownloadingUpdate = false
          updateProgress = 1f
          downloadedUpdateApk = apk
          openUpdateInstaller(apk)
        }
      } catch (t: Throwable) {
        runOnUiThread {
          isDownloadingUpdate = false
          updateProgress = null
          updateStatus = ""
          updateError = t.message ?: "Không tải được bản cập nhật từ GitHub."
        }
      }
    }
  }

  private fun openUpdateInstaller(apk: File) {
    try {
      val opened = QuizPeekAutoUpdater.launchApkInstaller(this, apk)
      if (!opened) {
        awaitingUnknownSources = true
        updateStatus = "Hãy bật \"Cài đặt ứng dụng không xác định\" cho QuizPeek rồi quay lại."
      } else {
        awaitingUnknownSources = false
        updateStatus = "Đang mở trình cài đè (giữ nguyên dữ liệu)…"
      }
    } catch (t: Throwable) {
      updateError = "Không mở được trình cài đặt: ${t.message ?: t.javaClass.simpleName}"
    }
  }

  private fun refreshUiState() {
    hasOverlayPerm = Settings.canDrawOverlays(this)
    serviceRunning = QuizPeekOverlayService.isRunning || QuizPeekOverlayService.isStarting
    val svcErr = QuizPeekOverlayService.lastError
    if (svcErr.isNotBlank() && !QuizPeekOverlayService.isRunning && !QuizPeekOverlayService.isStarting) {
      statusMsg = "Lỗi: $svcErr"
    }
    geminiLoggedIn = prefs.geminiLoggedIn
    geminiEmail = prefs.geminiEmail
    answerMode = prefs.answerMode
    questionType = prefs.questionType
    newChatOnSolve = prefs.newChatOnSolve
    lastAnswer = prefs.lastAnswer
    lastLabel = prefs.lastQuestionLabel
    accountLoggedIn = prefs.accountLoggedIn
    accountUsername = prefs.accountUsername
    accountEmail = prefs.accountEmail
    accountRole = prefs.accountRole
    accountLicenseStatus = prefs.accountLicenseStatus
  }

  private fun startBubbleFlow() {
    if (!Settings.canDrawOverlays(this)) {
      statusMsg = "Hãy bật quyền 'Hiển thị trên ứng dụng khác' cho QuizPeek rồi quay lại."
      val intent = Intent(
        Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
        Uri.parse("package:$packageName"),
      )
      overlayPermLauncher.launch(intent)
      return
    }
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
      ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
    ) {
      notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
      return
    }
    requestScreenCaptureAndStartBubble()
  }

  private fun requestScreenCaptureAndStartBubble() {
    val mgr = getSystemService(MediaProjectionManager::class.java)
    if (mgr == null) {
      statusMsg = "Thiết bị không hỗ trợ MediaProjection."
      return
    }
    projectionLauncher.launch(mgr.createScreenCaptureIntent())
  }

  private fun stopBubble() {
    QuizPeekOverlayService.clearError()
    startService(
      Intent(this, QuizPeekOverlayService::class.java).apply {
        action = QuizPeekOverlayService.ACTION_STOP
      },
    )
    serviceRunning = false
    statusMsg = "Đã tắt bong bóng."
  }

  @Composable
  private fun MainControlScreen() {
    Column(
      modifier = Modifier
        .fillMaxSize()
        .verticalScroll(rememberScrollState())
        .padding(16.dp),
      verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
      // Header
      Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
      ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
          Box(
            modifier = Modifier
              .size(40.dp)
              .clip(RoundedCornerShape(12.dp))
              .background(Brush.linearGradient(listOf(Color(0xFF7B61FF), Color(0xFF3D8BFF)))),
            contentAlignment = Alignment.Center,
          ) {
            Text("✦", color = Color.White, fontSize = 20.sp, fontWeight = FontWeight.Bold)
          }
          Column {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
              Text("QuizPeek", color = Color(0xFFF0F4F8), fontSize = 18.sp, fontWeight = FontWeight.ExtraBold)
              Box(
                modifier = Modifier
                  .clip(RoundedCornerShape(99.dp))
                  .background(Color(0x266857F5))
                  .border(1.dp, Color(0x5C6857F5), RoundedCornerShape(99.dp))
                  .padding(horizontal = 7.dp, vertical = 2.dp),
              ) {
                Text("v${QuizPeekAutoUpdater.currentVersionName(this@MainActivity)}", color = Color(0xFF8A7BF8), fontSize = 10.sp, fontWeight = FontWeight.Bold)
              }
            }
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
              Box(
                modifier = Modifier
                  .size(8.dp)
                  .clip(CircleShape)
                  .background(if (serviceRunning) Color(0xFF2ECC71) else Color(0xFF76859A)),
              )
              Text(
                text = if (serviceRunning) "Bong bóng đang chạy ngầm" else "Chưa bật bong bóng",
                color = if (serviceRunning) Color(0xFF2ECC71) else Color(0xFFA2B0C2),
                fontSize = 12.sp,
              )
            }
          }
        }
        OutlinedButton(
          onClick = { checkForUpdateAsync(manual = true) },
          enabled = !isCheckingUpdate && !isDownloadingUpdate,
          shape = RoundedCornerShape(10.dp),
        ) {
          Text(
            if (isCheckingUpdate) "…" else "Cập nhật",
            color = Color(0xFFC4B5FD),
            fontSize = 11.5.sp,
            fontWeight = FontWeight.SemiBold,
          )
        }
      }

      val upd = availableUpdate
      if (upd != null && !updateDismissed) {
        SectionCard {
          Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
          ) {
            Column(modifier = Modifier.weight(1f)) {
              Text(
                "Có bản mới QuizPeek v${upd.version} (B${upd.versionCode})",
                color = Color(0xFFF0F4F8),
                fontSize = 13.5.sp,
                fontWeight = FontWeight.Bold,
              )
              Text(
                updateStatus.ifBlank {
                  if (updateError.isNotBlank()) updateError
                  else upd.releaseNotes.ifBlank { "Cập nhật trực tiếp trên app, không cần gỡ cài đặt." }
                },
                color = if (updateError.isNotBlank()) Color(0xFFFF8A9B) else Color(0xFF94A3B8),
                fontSize = 11.5.sp,
                lineHeight = 15.sp,
              )
            }
            OutlinedButton(
              onClick = { updateDismissed = true },
              enabled = !isDownloadingUpdate,
              shape = RoundedCornerShape(9.dp),
            ) {
              Text("Sau", color = Color(0xFFCBD5E1), fontSize = 11.5.sp)
            }
          }
          Spacer(modifier = Modifier.height(8.dp))
          if (isDownloadingUpdate) {
            val frac = updateProgress
            if (frac != null) {
              LinearProgressIndicator(
                progress = { frac },
                modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                color = Color(0xFF2ECC71),
                trackColor = Color(0xFF253042),
              )
            } else {
              LinearProgressIndicator(
                modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                color = Color(0xFF2ECC71),
                trackColor = Color(0xFF253042),
              )
            }
          } else {
            Button(
              onClick = { startInPlaceUpdate(upd) },
              modifier = Modifier.fillMaxWidth().height(40.dp),
              shape = RoundedCornerShape(10.dp),
              colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF6857F5)),
            ) {
              Text(
                if (downloadedUpdateApk != null) "Cài đặt v${upd.version} ngay"
                else "Cập nhật ngay (giữ dữ liệu)",
                color = Color.White,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.Bold,
              )
            }
          }
        }
      }

      // Account bar
      SectionCard {
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.weight(1f)) {
            Box(
              modifier = Modifier
                .size(34.dp)
                .clip(CircleShape)
                .background(Color(0x336857F5)),
              contentAlignment = Alignment.Center,
            ) {
              Text(
                accountUsername.firstOrNull()?.uppercaseChar()?.toString() ?: "U",
                color = Color(0xFFC4B5FD),
                fontSize = 14.sp,
                fontWeight = FontWeight.ExtraBold,
              )
            }
            Column(modifier = Modifier.weight(1f)) {
              Text(
                accountUsername.ifBlank { "Người dùng" },
                color = Color(0xFFF0F4F8),
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
              )
              Text(
                if (accountEmail.isNotBlank()) "$accountEmail · $accountLicenseStatus" else accountLicenseStatus,
                color = Color(0xFF94A3B8),
                fontSize = 11.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
              )
            }
          }
          Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            OutlinedButton(
              onClick = { requestQuizPeekKey() },
              shape = RoundedCornerShape(9.dp),
            ) {
              Text("Xin key", color = Color(0xFFC4B5FD), fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
            }
            OutlinedButton(
              onClick = { logoutAccount() },
              shape = RoundedCornerShape(9.dp),
            ) {
              Text("Đăng xuất", color = Color(0xFFFF8A9B), fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
            }
          }
        }
      }

      // Card 1: Gemini Web Session
      SectionCard {
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Column(modifier = Modifier.weight(1f)) {
            Text("1. Gemini Web ẩn (miễn phí)", color = Color(0xFFF0F4F8), fontWeight = FontWeight.Bold, fontSize = 14.sp)
            Spacer(modifier = Modifier.height(2.dp))
            Text(
              text = if (geminiLoggedIn) {
                "Đã đăng nhập · ${geminiEmail.ifBlank { "Gemini Session" }}"
              } else {
                "Đăng nhập 1 lần qua gemini.google.com để chạy ngầm"
              },
              color = if (geminiLoggedIn) Color(0xFF2ECC71) else Color(0xFFA2B0C2),
              fontSize = 12.sp,
              maxLines = 2,
              overflow = TextOverflow.Ellipsis,
            )
          }
        }
        Spacer(modifier = Modifier.height(10.dp))
        OutlinedButton(
          onClick = { startActivity(Intent(this@MainActivity, GeminiLoginActivity::class.java)) },
          modifier = Modifier.fillMaxWidth(),
          shape = RoundedCornerShape(10.dp),
        ) {
          Text(
            text = if (geminiLoggedIn) "Kiểm tra / Đổi tài khoản Gemini" else "Mở & Đăng nhập Gemini Web",
            color = Color(0xFFF0F4F8),
            fontWeight = FontWeight.SemiBold,
          )
        }
      }

      // Card 2: Overlay Permission
      SectionCard {
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Column(modifier = Modifier.weight(1f)) {
            Text("2. Quyền bong bóng nổi", color = Color(0xFFF0F4F8), fontWeight = FontWeight.Bold, fontSize = 14.sp)
            Text(
              text = if (hasOverlayPerm) "Đã cấp quyền hiển thị trên ứng dụng khác" else "Cần bật để hiện bong bóng & khung đáp án góc màn hình",
              color = if (hasOverlayPerm) Color(0xFF2ECC71) else Color(0xFFF59E0B),
              fontSize = 12.sp,
            )
          }
          if (!hasOverlayPerm) {
            Button(
              onClick = {
                overlayPermLauncher.launch(
                  Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")),
                )
              },
              shape = RoundedCornerShape(9.dp),
              colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF6857F5)),
            ) {
              Text("Cấp quyền", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Bold)
            }
          }
        }
      }

      // Card 3: Mode & Question Type
      SectionCard {
        Text("CHẾ ĐỘ TRẢ LỜI", color = Color(0xFF76859A), fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
        Spacer(modifier = Modifier.height(6.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
          SelectPill(
            modifier = Modifier.weight(1f),
            label = "⚡ Nhanh",
            selected = answerMode == "fast",
          ) {
            answerMode = "fast"
            prefs.answerMode = "fast"
          }
          SelectPill(
            modifier = Modifier.weight(1f),
            label = "🎯 Chính xác",
            selected = answerMode == "accurate",
          ) {
            answerMode = "accurate"
            prefs.answerMode = "accurate"
          }
        }

        Spacer(modifier = Modifier.height(12.dp))
        Text("LOẠI CÂU HỎI", color = Color(0xFF76859A), fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
        Spacer(modifier = Modifier.height(6.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
          val types = listOf("auto" to "Tự động", "mcq" to "Trắc nghiệm", "fill" to "Điền", "essay" to "Tự luận")
          for ((k, title) in types) {
            SelectPill(
              modifier = Modifier.weight(1f),
              label = title,
              selected = questionType == k,
            ) {
              questionType = k
              prefs.questionType = k
            }
          }
        }

        Spacer(modifier = Modifier.height(10.dp))
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Text("Mở chat mới mỗi lần chụp", color = Color(0xFFA2B0C2), fontSize = 13.sp)
          Switch(
            checked = newChatOnSolve,
            onCheckedChange = {
              newChatOnSolve = it
              prefs.newChatOnSolve = it
            },
            colors = SwitchDefaults.colors(checkedTrackColor = Color(0xFF6857F5)),
          )
        }
      }

      // Main CTA
      Button(
        onClick = { if (serviceRunning) stopBubble() else startBubbleFlow() },
        modifier = Modifier
          .fillMaxWidth()
          .height(52.dp),
        shape = RoundedCornerShape(14.dp),
        colors = ButtonDefaults.buttonColors(
          containerColor = if (serviceRunning) Color(0xFFE74C3C) else Color(0xFF6857F5),
        ),
      ) {
        Text(
          text = if (serviceRunning) "Tắt bong bóng nổi" else "Bật Bong Bóng Chụp & Giải",
          color = Color.White,
          fontSize = 15.sp,
          fontWeight = FontWeight.ExtraBold,
        )
      }

      if (statusMsg.isNotBlank()) {
        Text(
          text = statusMsg,
          color = Color(0xFFC4B5FD),
          fontSize = 12.5.sp,
          modifier = Modifier.padding(horizontal = 4.dp),
        )
      }

      // Last answer preview
      SectionCard {
        Row(
          modifier = Modifier.fillMaxWidth(),
          horizontalArrangement = Arrangement.SpaceBetween,
          verticalAlignment = Alignment.CenterVertically,
        ) {
          Text("ĐÁP ÁN GẦN NHẤT", color = Color(0xFF76859A), fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
          if (lastLabel.isNotBlank()) {
            Text(lastLabel, color = Color(0xFFC4B5FD), fontSize = 11.5.sp, fontWeight = FontWeight.Bold)
          }
        }
        Spacer(modifier = Modifier.height(6.dp))
        Box(
          modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(Color(0xFF182030))
            .clickable(enabled = lastAnswer.isNotBlank()) {
              val cm = getSystemService(ClipboardManager::class.java)
              cm?.setPrimaryClip(ClipData.newPlainText("QuizPeek Answer", lastAnswer))
              statusMsg = "Đã chép đáp án vào bộ nhớ tạm!"
            }
            .padding(12.dp),
        ) {
          Text(
            text = lastAnswer.ifBlank { "Chạm vào bong bóng khi đang mở đề thi để chụp màn hình và xem đáp án ở góc." },
            color = if (lastAnswer.isNotBlank()) Color.White else Color(0xFF76859A),
            fontSize = if (lastAnswer.isNotBlank() && lastAnswer.length <= 6) 24.sp else 13.5.sp,
            fontWeight = if (lastAnswer.isNotBlank()) FontWeight.Bold else FontWeight.Normal,
          )
        }
      }
    }
  }

  @Composable
  private fun SectionCard(content: @Composable () -> Unit) {
    Column(
      modifier = Modifier
        .fillMaxWidth()
        .clip(RoundedCornerShape(14.dp))
        .background(Color(0xFF121824))
        .border(1.dp, Color(0x14FFFFFF), RoundedCornerShape(14.dp))
        .padding(13.dp),
    ) {
      content()
    }
  }

  @Composable
  private fun SelectPill(
    modifier: Modifier = Modifier,
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
  ) {
    Box(
      modifier = modifier
        .clip(RoundedCornerShape(10.dp))
        .background(if (selected) Color(0x296857F5) else Color(0xFF182030))
        .border(1.dp, if (selected) Color(0x666857F5) else Color(0x14FFFFFF), RoundedCornerShape(10.dp))
        .clickable(onClick = onClick)
        .padding(vertical = 8.dp, horizontal = 6.dp),
      contentAlignment = Alignment.Center,
    ) {
      Text(
        text = label,
        color = if (selected) Color.White else Color(0xFFA2B0C2),
        fontSize = 11.5.sp,
        fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
        maxLines = 1,
      )
    }
  }
}

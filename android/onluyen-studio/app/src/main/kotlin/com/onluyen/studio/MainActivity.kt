package com.onluyen.studio

import android.Manifest
import android.annotation.SuppressLint
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.view.ViewGroup
import android.widget.Toast
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.onluyen.studio.service.OnLuyenServerService
import kotlinx.coroutines.delay
import org.json.JSONObject

class MainActivity : ComponentActivity() {
  private var readyPort by mutableIntStateOf(0)
  private var errorMessage by mutableStateOf("")
  private var bootStage by mutableStateOf("Đang chuẩn bị…")
  private var webViewRef: WebView? = null
  private var pendingAuthToken: String? = null
  private var fileChooserCallback: ValueCallback<Array<Uri>>? = null

  private val notifLauncher = registerForActivityResult(
    ActivityResultContracts.RequestPermission(),
  ) { }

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

    startBackendService()
    handleAuthDeepLink(intent)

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
      LaunchedEffect(Unit) {
        while (readyPort == 0 && errorMessage.isBlank()) {
          val p = OnLuyenServerService.serverPort
          val err = OnLuyenServerService.startupError
          bootStage = OnLuyenServerService.statusStage
          if (p > 0) {
            readyPort = p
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
          errorMessage.isNotBlank() -> {
            Column(
              modifier = Modifier
                .fillMaxSize()
                .padding(24.dp)
                .verticalScroll(rememberScrollState()),
              verticalArrangement = Arrangement.Center,
              horizontalAlignment = Alignment.CenterHorizontally,
            ) {
              Text("Không khởi động được OnLuyen Studio (${OnLuyenServerService.BUILD_LABEL})", color = Color(0xFFEF4444), fontSize = 17.sp, fontWeight = FontWeight.Bold)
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
                    startBackendService()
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
              Column(horizontalAlignment = Alignment.CenterHorizontally) {
                CircularProgressIndicator(color = Color(0xFF6857F5))
                Spacer(modifier = Modifier.height(14.dp))
                Text("Đang khởi chạy OnLuyen Studio (${OnLuyenServerService.BUILD_LABEL})…", color = Color(0xFFF0F4F8), fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                Spacer(modifier = Modifier.height(6.dp))
                Text(bootStage, color = Color(0xFF94A3B8), fontSize = 12.sp)
              }
            }
          }
          else -> {
            val baseUrl = "http://127.0.0.1:$readyPort/"
            AndroidView(
              modifier = Modifier.fillMaxSize(),
              factory = { ctx -> createDashboardWebView(ctx, baseUrl) },
            )
          }
        }
      }
    }
  }

  override fun onNewIntent(intent: Intent) {
    super.onNewIntent(intent)
    handleAuthDeepLink(intent)
  }

  private fun startBackendService() {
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

  @SuppressLint("SetJavaScriptEnabled")
  private fun createDashboardWebView(ctx: android.content.Context, initialUrl: String): WebView {
    return WebView(ctx).apply {
      layoutParams = ViewGroup.LayoutParams(
        ViewGroup.LayoutParams.MATCH_PARENT,
        ViewGroup.LayoutParams.MATCH_PARENT,
      )
      // Clear stale CSS/JS cache once whenever a new APK build label is installed.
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
    try { webViewRef?.destroy() } catch (_: Throwable) {}
    webViewRef = null
    super.onDestroy()
  }

  private inner class AndroidBridge {
    @JavascriptInterface
    fun openExternalAuth(url: String, @Suppress("UNUSED_PARAMETER") ticket: String) {
      openExternalUrl(url)
    }

    @JavascriptInterface
    fun openExternalUrl(url: String) {
      val parsed = try { Uri.parse(url) } catch (_: Throwable) { return }
      val scheme = (parsed.scheme ?: "").lowercase()
      if (scheme != "https" && scheme != "http") return
      runOnUiThread {
        try {
          startActivity(Intent(Intent.ACTION_VIEW, parsed))
        } catch (_: Throwable) {}
      }
    }
  }
}

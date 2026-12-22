package com.onluyen.quizpeek.ui

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.onluyen.quizpeek.data.GeminiSessionInfo
import com.onluyen.quizpeek.data.QuizPeekPrefs
import com.onluyen.quizpeek.engine.HiddenGeminiWebEngine
import com.onluyen.quizpeek.service.QuizPeekOverlayService

class GeminiLoginActivity : ComponentActivity() {
  private lateinit var prefs: QuizPeekPrefs
  private var loggedInState by mutableStateOf(false)
  private var emailState by mutableStateOf("")
  private var webViewRef: WebView? = null

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    prefs = QuizPeekPrefs(this)
    loggedInState = prefs.geminiLoggedIn
    emailState = prefs.geminiEmail

    setContent {
      Surface(
        modifier = Modifier
          .fillMaxSize()
          .background(Color(0xFF090D13))
          .safeDrawingPadding(),
        color = Color(0xFF090D13),
      ) {
        Column(modifier = Modifier.fillMaxSize()) {
          Row(
            modifier = Modifier
              .fillMaxWidth()
              .background(Color(0xFF121824))
              .padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
          ) {
            Column(modifier = Modifier.weight(1f)) {
              Text(
                text = if (loggedInState) "Gemini Web đã sẵn sàng" else "Đăng nhập Gemini Web",
                color = if (loggedInState) Color(0xFF2ECC71) else Color(0xFFF0F4F8),
                fontWeight = FontWeight.Bold,
                fontSize = 15.sp,
              )
              Text(
                text = if (emailState.isNotBlank()) emailState else "Đăng nhập tài khoản Google của bạn ở bên dưới",
                color = Color(0xFFA2B0C2),
                fontSize = 12.sp,
                maxLines = 1,
              )
            }
            Button(
              onClick = { finishWithSync() },
              shape = RoundedCornerShape(10.dp),
              colors = ButtonDefaults.buttonColors(
                containerColor = if (loggedInState) Color(0xFF10B981) else Color(0xFF6857F5),
              ),
            ) {
              Text(
                text = if (loggedInState) "Xong & Ẩn" else "Đóng",
                color = Color.White,
                fontWeight = FontWeight.Bold,
              )
            }
          }

          AndroidView(
            modifier = Modifier
              .fillMaxWidth()
              .weight(1f),
            factory = { ctx -> createLoginWebView(ctx) },
          )
        }
      }
    }
  }

  @SuppressLint("SetJavaScriptEnabled")
  private fun createLoginWebView(ctx: android.content.Context): WebView {
    val bridgeScript = assets.open("gemini_android_bridge.js").bufferedReader(Charsets.UTF_8).use { it.readText() }
    return WebView(ctx).apply {
      settings.apply {
        javaScriptEnabled = true
        domStorageEnabled = true
        setSupportZoom(false)
        builtInZoomControls = false
        displayZoomControls = false
        textZoom = 100
        mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        userAgentString = (userAgentString ?: "").replace("; wv)", ")").replace("Version/4.0 ", "")
      }
      val targetWebView = this
      CookieManager.getInstance().apply {
        setAcceptCookie(true)
        setAcceptThirdPartyCookies(targetWebView, true)
      }
      addJavascriptInterface(LoginBridge(), "QuizPeekBridge")
      webViewClient = object : WebViewClient() {
        override fun onPageFinished(view: WebView?, url: String?) {
          super.onPageFinished(view, url)
          CookieManager.getInstance().flush()
          view?.evaluateJavascript(bridgeScript, null)
          view?.postDelayed({
            view.evaluateJavascript("window.__qpCheckSession && window.__qpCheckSession()", null)
          }, 900L)
        }
      }
      loadUrl(HiddenGeminiWebEngine.GEMINI_URL)
      webViewRef = this
    }
  }

  private fun finishWithSync() {
    CookieManager.getInstance().flush()
    if (QuizPeekOverlayService.isRunning) {
      startService(
        Intent(this, QuizPeekOverlayService::class.java).apply {
          action = QuizPeekOverlayService.ACTION_RELOAD_GEMINI
        },
      )
    }
    finish()
  }

  override fun onDestroy() {
    try { webViewRef?.destroy() } catch (_: Throwable) {}
    webViewRef = null
    super.onDestroy()
  }

  private inner class LoginBridge {
    @JavascriptInterface
    fun getPendingImageDataUrl(): String = ""

    @JavascriptInterface
    fun onSessionResult(json: String) {
      val info = GeminiSessionInfo.fromJson(json)
      runOnUiThread {
        prefs.geminiLoggedIn = info.loggedIn
        if (info.email.isNotBlank()) prefs.geminiEmail = info.email
        loggedInState = info.loggedIn
        emailState = info.email
      }
    }

    @JavascriptInterface
    fun onSolveResult(@Suppress("UNUSED_PARAMETER") json: String) = Unit
  }
}

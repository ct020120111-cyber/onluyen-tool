package com.onluyen.quizpeek.engine

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.PixelFormat
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.core.content.FileProvider
import com.onluyen.quizpeek.data.GeminiSessionInfo
import com.onluyen.quizpeek.data.SolveResult
import org.json.JSONObject
import java.io.File

class HiddenGeminiWebEngine(
  private val context: Context,
  private val windowManager: WindowManager,
  private val onSessionUpdate: (GeminiSessionInfo) -> Unit,
) {
  companion object {
    const val GEMINI_URL = "https://gemini.google.com/app"
  }

  private val mainHandler = Handler(Looper.getMainLooper())
  private var hostContainer: FrameLayout? = null
  private var webView: WebView? = null
  private var bridgeJsCache: String? = null

  private var pendingDataUrl: String = ""
  private var pendingCaptureUri: Uri? = null
  private var pendingSolveCallback: ((SolveResult) -> Unit)? = null
  private var pendingSessionCallback: ((GeminiSessionInfo) -> Unit)? = null
  private var pageReady = false

  @SuppressLint("SetJavaScriptEnabled")
  fun ensureStarted() {
    if (webView != null) return

    val dm = context.resources.displayMetrics
    val widthPx = (412 * dm.density).toInt().coerceAtLeast(360)
    val heightPx = (780 * dm.density).toInt().coerceAtLeast(640)

    val container = FrameLayout(context)
    val wv = WebView(context).apply {
      settings.apply {
        javaScriptEnabled = true
        domStorageEnabled = true
        allowFileAccess = true
        allowContentAccess = true
        useWideViewPort = true
        loadWithOverviewMode = true
        mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        userAgentString = cleanUserAgent(userAgentString)
      }

      val targetWebView = this
      CookieManager.getInstance().apply {
        setAcceptCookie(true)
        setAcceptThirdPartyCookies(targetWebView, true)
      }

      addJavascriptInterface(NativeBridge(), "QuizPeekBridge")

      webViewClient = object : WebViewClient() {
        override fun onPageFinished(view: WebView?, url: String?) {
          super.onPageFinished(view, url)
          pageReady = true
          injectBridgeScript()
          mainHandler.postDelayed({
            view?.evaluateJavascript("window.__qpCheckSession && window.__qpCheckSession()", null)
          }, 900L)
        }
      }

      webChromeClient = object : WebChromeClient() {
        override fun onShowFileChooser(
          webView: WebView?,
          filePathCallback: ValueCallback<Array<Uri>>?,
          fileChooserParams: FileChooserParams?,
        ): Boolean {
          val uri = pendingCaptureUri
          if (uri != null && filePathCallback != null) {
            filePathCallback.onReceiveValue(arrayOf(uri))
            return true
          }
          filePathCallback?.onReceiveValue(null)
          return true
        }
      }
    }

    container.addView(wv, FrameLayout.LayoutParams(widthPx, heightPx))

    val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
    } else {
      @Suppress("DEPRECATION")
      WindowManager.LayoutParams.TYPE_PHONE
    }

    val params = WindowManager.LayoutParams(
      widthPx,
      heightPx,
      0,
      0,
      type,
      WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
        WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
        WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
      PixelFormat.TRANSLUCENT,
    ).apply {
      gravity = Gravity.TOP or Gravity.START
      // Keep the WebView attached offscreen without extreme x coordinates rejected by some OEMs.
      alpha = 0f
    }

    windowManager.addView(container, params)
    hostContainer = container
    webView = wv
    wv.loadUrl(GEMINI_URL)
  }

  fun reloadSession() {
    mainHandler.post {
      CookieManager.getInstance().flush()
      if (webView == null) {
        ensureStarted()
      } else {
        pageReady = false
        webView?.loadUrl(GEMINI_URL)
      }
    }
  }

  fun checkSession(callback: (GeminiSessionInfo) -> Unit) {
    mainHandler.post {
      ensureStarted()
      pendingSessionCallback = callback
      val wv = webView ?: return@post
      injectBridgeScript()
      wv.evaluateJavascript("window.__qpCheckSession && window.__qpCheckSession()", null)
    }
  }

  fun solve(
    dataUrl: String,
    jpegBytes: ByteArray,
    mode: String,
    questionType: String,
    lang: String,
    newChat: Boolean,
    callback: (SolveResult) -> Unit,
  ) {
    mainHandler.post {
      ensureStarted()
      pendingSolveCallback = callback
      pendingDataUrl = dataUrl
      pendingCaptureUri = writeTempCaptureUri(jpegBytes)

      val runSolve = {
        injectBridgeScript()
        val optsJson = JSONObject().apply {
          put("mode", mode)
          put("questionType", questionType)
          put("lang", lang)
          put("newChat", newChat)
        }.toString()
        val quoted = JSONObject.quote(optsJson)
        webView?.evaluateJavascript("window.__qpSolve && window.__qpSolve($quoted)", null)
      }

      if (pageReady) {
        runSolve()
      } else {
        mainHandler.postDelayed({ runSolve() }, 1800L)
      }
    }
  }

  private fun injectBridgeScript() {
    val script = bridgeJsCache ?: context.assets.open("gemini_android_bridge.js")
      .bufferedReader(Charsets.UTF_8)
      .use { it.readText() }
      .also { bridgeJsCache = it }
    webView?.evaluateJavascript(script, null)
  }

  private fun writeTempCaptureUri(bytes: ByteArray): Uri? {
    return try {
      val f = File(context.cacheDir, "quiz_capture.jpg")
      f.writeBytes(bytes)
      FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", f)
    } catch (_: Throwable) {
      null
    }
  }

  private fun cleanUserAgent(ua: String?): String {
    return (ua ?: "")
      .replace("; wv)", ")")
      .replace("Version/4.0 ", "")
  }

  fun destroy() {
    mainHandler.post {
      pendingSolveCallback = null
      pendingSessionCallback = null
      pendingDataUrl = ""
      try {
        webView?.stopLoading()
        webView?.destroy()
      } catch (_: Throwable) {}
      webView = null
      hostContainer?.let {
        try { windowManager.removeView(it) } catch (_: Throwable) {}
      }
      hostContainer = null
    }
  }

  private inner class NativeBridge {
    @JavascriptInterface
    fun getPendingImageDataUrl(): String = pendingDataUrl

    @JavascriptInterface
    fun onSessionResult(json: String) {
      val info = GeminiSessionInfo.fromJson(json)
      mainHandler.post {
        onSessionUpdate(info)
        pendingSessionCallback?.invoke(info)
        pendingSessionCallback = null
      }
    }

    @JavascriptInterface
    fun onSolveResult(json: String) {
      val res = SolveResult.fromJson(json)
      mainHandler.post {
        pendingDataUrl = ""
        val cb = pendingSolveCallback
        pendingSolveCallback = null
        cb?.invoke(res)
      }
    }
  }
}

package com.onluyen.studio.browser

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import android.view.MotionEvent
import android.view.View
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import com.onluyen.studio.x11.TermuxX11Manager
import com.onluyen.studio.x11.X11FrameMirror
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.SecureRandom
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * Localhost-only HTTP/JSON bridge exposing embedded Android WebViews as CDP-compatible tabs so
 * OnLuyen Studio's Python workers run directly on Android WITHOUT Termux or external Chromium.
 */
object EmbeddedBrowserBridge {
  private const val TAG = "WebViewBridge"
  private const val DEFAULT_VIEW_W = 1280
  private const val DEFAULT_VIEW_H = 800

  private val mainHandler = Handler(Looper.getMainLooper())
  private val tabs = ConcurrentHashMap<String, TabHolder>()
  private val pendingEvals = ConcurrentHashMap<String, CompletableFuture<String>>()
  private val evalSeq = AtomicInteger(0)

  @Volatile private var appContext: Context? = null
  @Volatile private var serverSocket: ServerSocket? = null
  @Volatile private var serverPort: Int = 0
  @Volatile private var authToken: String = ""
  @Volatile private var running: Boolean = false
  @Volatile private var activeMirrorTabId: String = ""
  @Volatile private var x11AutoLaunchedOnce: Boolean = false
  @Volatile private var overlayListener: ((WebView?, String) -> Unit)? = null
  private var acceptExecutor = Executors.newCachedThreadPool()

  private class TabHolder(
    val id: String,
    val webView: WebView,
    @Volatile var currentUrl: String = "",
    @Volatile var currentTitle: String = "",
  )

  fun setOverlayListener(listener: ((WebView?, String) -> Unit)?) {
    overlayListener = listener
  }

  fun getBaseUrl(): String = if (serverPort > 0) "http://127.0.0.1:$serverPort" else ""

  fun getAuthToken(): String = authToken

  fun getPort(): Int = serverPort

  @Synchronized
  fun start(context: Context): Pair<String, String> {
    appContext = context.applicationContext
    if (running && serverPort > 0 && serverSocket != null && !serverSocket!!.isClosed) {
      return getBaseUrl() to authToken
    }
    val rng = SecureRandom()
    val tokBytes = ByteArray(18)
    rng.nextBytes(tokBytes)
    authToken = Base64.encodeToString(tokBytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)

    val ss = ServerSocket(0, 24, InetAddress.getByName("127.0.0.1"))
    serverSocket = ss
    serverPort = ss.localPort
    running = true
    if (acceptExecutor.isShutdown) {
      acceptExecutor = Executors.newCachedThreadPool()
    }
    acceptExecutor.execute {
      Log.i(TAG, "EmbeddedBrowserBridge listening on 127.0.0.1:$serverPort")
      while (running && !ss.isClosed) {
        val sock = try {
          ss.accept()
        } catch (_: Throwable) {
          break
        }
        acceptExecutor.execute { handleClient(sock) }
      }
    }
    ensureX11MirrorStarted()
    return getBaseUrl() to authToken
  }

  private fun ensureX11MirrorStarted() {
    val ctx = appContext ?: return
    val sockFile = TermuxX11Manager.getX11SocketFile(ctx)
    X11FrameMirror.start(
      socketFile = sockFile,
      frameProvider = { captureActiveMirrorBitmap() },
      onTap = { x, y ->
        val tid = activeMirrorTabId
        if (tid.isNotBlank()) {
          dispatchClick(tid, x, y, fromViewPixels = true)
        }
      },
    )
  }

  private fun targetViewSize(ctx: Context): Pair<Int, Int> {
    return DEFAULT_VIEW_W to DEFAULT_VIEW_H
  }

  private fun desktopInitialScalePercent(ctx: Context): Int {
    val density = ctx.resources.displayMetrics.density.coerceAtLeast(1f)
    return (100f / density).toInt().coerceIn(20, 100)
  }

  private fun captureActiveMirrorBitmap(): Bitmap? {
    val tid = activeMirrorTabId.ifBlank { tabs.keys().toList().firstOrNull().orEmpty() }
    if (tid.isBlank()) return null
    val holder = tabs[tid] ?: return null
    val out = CompletableFuture<Bitmap?>()
    mainHandler.post {
      try {
        val wv = holder.webView
        val (fw, fh) = targetViewSize(wv.context)
        val w = if (wv.width > 0) wv.width else fw
        val h = if (wv.height > 0) wv.height else fh
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        wv.draw(canvas)
        out.complete(bmp)
      } catch (_: Throwable) {
        out.complete(null)
      }
    }
    return try {
      out.get(2500L, TimeUnit.MILLISECONDS)
    } catch (_: Throwable) {
      null
    }
  }

  @Synchronized
  fun stop() {
    running = false
    activeMirrorTabId = ""
    X11FrameMirror.stop()
    try { serverSocket?.close() } catch (_: Throwable) {}
    serverSocket = null
    serverPort = 0
    val toClose = tabs.keys().toList()
    for (id in toClose) {
      closeTab(id)
    }
  }

  private fun runOnMainSync(timeoutMs: Long = 10_000L, block: () -> Unit) {
    if (Looper.myLooper() == Looper.getMainLooper()) {
      block()
      return
    }
    val f = CompletableFuture<Unit>()
    mainHandler.post {
      try {
        block()
        f.complete(Unit)
      } catch (t: Throwable) {
        f.completeExceptionally(t)
      }
    }
    f.get(timeoutMs, TimeUnit.MILLISECONDS)
  }

  @SuppressLint("SetJavaScriptEnabled")
  private fun getOrCreateTab(tabId: String, initialUrl: String = ""): TabHolder {
    tabs[tabId]?.let { existing ->
      if (initialUrl.isNotBlank() && existing.currentUrl.isBlank()) {
        runOnMainSync { existing.webView.loadUrl(initialUrl) }
      }
      return existing
    }
    val ctx = appContext ?: throw IllegalStateException("EmbeddedBrowserBridge not initialized")
    var holderRef: TabHolder? = null
    runOnMainSync {
      val wv = WebView(ctx)
      // Use software layer so off-screen draw(canvas) reliably paints every frame to Termux:X11
      wv.setLayerType(View.LAYER_TYPE_SOFTWARE, null)
      val desktopScale = desktopInitialScalePercent(ctx)
      wv.setInitialScale(desktopScale)
      wv.settings.apply {
        javaScriptEnabled = true
        domStorageEnabled = true
        allowFileAccess = true
        allowContentAccess = true
        javaScriptCanOpenWindowsAutomatically = true
        mediaPlaybackRequiresUserGesture = false
        mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
        cacheMode = WebSettings.LOAD_DEFAULT
        useWideViewPort = true
        loadWithOverviewMode = true
        setSupportZoom(true)
        builtInZoomControls = false
        displayZoomControls = false
        textZoom = 100
        // Use clean Chrome UA so OnLuyen & Web AI render full interactive web apps cleanly
        userAgentString = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
      }
      CookieManager.getInstance().apply {
        setAcceptCookie(true)
        setAcceptThirdPartyCookies(wv, true)
      }
      val holder = TabHolder(id = tabId, webView = wv, currentUrl = initialUrl)
      try { wv.resumeTimers() } catch (_: Throwable) {}
      wv.addJavascriptInterface(
        object {
          @JavascriptInterface
          fun resolve(callId: String, jsonPayload: String) {
            pendingEvals.remove(callId)?.complete(jsonPayload)
          }
        },
        "OlBridge",
      )
      wv.webViewClient = object : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
          return false
        }

        override fun onPageFinished(view: WebView?, url: String?) {
          holder.currentUrl = url ?: holder.currentUrl
          holder.currentTitle = view?.title ?: holder.currentTitle
          val scaleCss = (1f / ctx.resources.displayMetrics.density.coerceAtLeast(1f))
          val scaleStr = String.format(java.util.Locale.US, "%.4f", scaleCss)
          view?.evaluateJavascript(
            """
            (function(){
              try {
                var m = document.querySelector('meta[name="viewport"]');
                if (!m) { m = document.createElement('meta'); m.name = 'viewport'; document.head && document.head.appendChild(m); }
                if (m) m.setAttribute('content', 'width=$DEFAULT_VIEW_W, initial-scale=$scaleStr, minimum-scale=0.1, maximum-scale=3.0');
              } catch (_) {}
            })();
            """.trimIndent(),
            null,
          )
        }
      }
      wv.webChromeClient = object : WebChromeClient() {
        override fun onReceivedTitle(view: WebView?, title: String?) {
          holder.currentTitle = title ?: holder.currentTitle
        }
      }
      val (vw, vh) = targetViewSize(ctx)
      val wSpec = View.MeasureSpec.makeMeasureSpec(vw, View.MeasureSpec.EXACTLY)
      val hSpec = View.MeasureSpec.makeMeasureSpec(vh, View.MeasureSpec.EXACTLY)
      wv.measure(wSpec, hSpec)
      wv.layout(0, 0, vw, vh)
      if (initialUrl.isNotBlank()) {
        wv.loadUrl(initialUrl)
      }
      tabs[tabId] = holder
      holderRef = holder
    }
    val finalHolder = holderRef!!
    if (!tabId.startsWith("webai_")) {
      activeMirrorTabId = tabId
      ensureX11MirrorStarted()
    } else if (activeMirrorTabId.isBlank()) {
      activeMirrorTabId = tabId
      ensureX11MirrorStarted()
    }
    return finalHolder
  }

  private fun closeTab(tabId: String) {
    val holder = tabs.remove(tabId) ?: return
    if (activeMirrorTabId == tabId) {
      activeMirrorTabId = tabs.keys().toList().firstOrNull().orEmpty()
    }
    mainHandler.post {
      try {
        overlayListener?.invoke(null, "")
        holder.webView.stopLoading()
        holder.webView.loadUrl("about:blank")
        holder.webView.destroy()
      } catch (_: Throwable) {}
    }
  }

  private fun evalJs(tabId: String, expr: String, awaitPromise: Boolean, timeoutMs: Long): JSONObject {
    val holder = tabs[tabId] ?: return JSONObject().put("ok", false).put("error", "Tab not found: $tabId")
    val callId = "ev_${evalSeq.incrementAndGet()}"
    val future = CompletableFuture<String>()
    pendingEvals[callId] = future

    val exprJson = JSONObject.quote(expr)
    val callIdJson = JSONObject.quote(callId)
    val wrapper = if (awaitPromise) {
      "(async()=>{try{const v=await (0,eval)($exprJson);window.OlBridge.resolve($callIdJson,JSON.stringify({ok:true,value:v===undefined?null:v}));}catch(e){window.OlBridge.resolve($callIdJson,JSON.stringify({ok:false,error:String(e&&e.stack||e)}));}})();"
    } else {
      "(()=>{try{const v=(0,eval)($exprJson);if(v&&typeof v.then==='function'){v.then(r=>window.OlBridge.resolve($callIdJson,JSON.stringify({ok:true,value:r===undefined?null:r}))).catch(e=>window.OlBridge.resolve($callIdJson,JSON.stringify({ok:false,error:String(e&&e.stack||e)})));}else{window.OlBridge.resolve($callIdJson,JSON.stringify({ok:true,value:v===undefined?null:v}));}}catch(e){window.OlBridge.resolve($callIdJson,JSON.stringify({ok:false,error:String(e&&e.stack||e)}));}})();"
    }

    mainHandler.post {
      try {
        holder.webView.evaluateJavascript(wrapper, null)
      } catch (t: Throwable) {
        pendingEvals.remove(callId)?.complete(
          JSONObject().put("ok", false).put("error", t.message ?: t.javaClass.simpleName).toString(),
        )
      }
    }

    return try {
      val raw = future.get(timeoutMs.coerceIn(1000L, 60_000L), TimeUnit.MILLISECONDS)
      JSONObject(raw)
    } catch (_: Throwable) {
      pendingEvals.remove(callId)
      JSONObject().put("ok", false).put("error", "WebView JS eval timed out after ${timeoutMs}ms")
    }
  }

  private fun capturePngBase64(tabId: String): JSONObject {
    val holder = tabs[tabId] ?: return JSONObject().put("ok", false).put("error", "Tab not found: $tabId")
    val out = CompletableFuture<JSONObject>()
    mainHandler.post {
      try {
        val wv = holder.webView
        val w = if (wv.width > 0) wv.width else DEFAULT_VIEW_W
        val h = if (wv.height > 0) wv.height else DEFAULT_VIEW_H
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        wv.draw(canvas)
        val baos = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.PNG, 90, baos)
        bmp.recycle()
        val b64 = Base64.encodeToString(baos.toByteArray(), Base64.NO_WRAP)
        out.complete(JSONObject().put("ok", true).put("data", b64))
      } catch (t: Throwable) {
        out.complete(JSONObject().put("ok", false).put("error", t.message ?: t.javaClass.simpleName))
      }
    }
    return try {
      out.get(10_000L, TimeUnit.MILLISECONDS)
    } catch (_: Throwable) {
      JSONObject().put("ok", false).put("error", "Screenshot timeout")
    }
  }

  private fun dispatchClick(
    tabId: String,
    x: Float,
    y: Float,
    fromViewPixels: Boolean = false,
  ): JSONObject {
    val holder = tabs[tabId] ?: return JSONObject().put("ok", false).put("error", "Tab not found: $tabId")
    var viewW = DEFAULT_VIEW_W
    var viewH = DEFAULT_VIEW_H
    runOnMainSync {
      viewW = holder.webView.width.coerceAtLeast(DEFAULT_VIEW_W)
      viewH = holder.webView.height.coerceAtLeast(DEFAULT_VIEW_H)
    }
    // Convert view pixels (from Termux:X11 taps) to CSS viewport coordinates, then trigger a real
    // DOM pointer/mouse/click sequence because detached offscreen WebViews drop MotionEvents.
    val clickJs = """
      (() => {
        const rx = ${x.toDouble()}, ry = ${y.toDouble()};
        const fromView = ${if (fromViewPixels) "true" else "false"};
        const vw = $viewW, vh = $viewH;
        const cx = fromView ? (rx * (window.innerWidth || vw) / vw) : rx;
        const cy = fromView ? (ry * (window.innerHeight || vh) / vh) : ry;
        const el = document.elementFromPoint(cx, cy);
        if (!el) return { ok: false, reason: 'NO_ELEMENT', cx, cy };
        const clickable = el.closest('button,a,[role="button"],[role="radio"],[role="checkbox"],[role="option"],label,input,select,textarea,[onclick]') || el;
        try { clickable.focus({ preventScroll: true }); } catch (_) {}
        const opts = { bubbles: true, cancelable: true, view: window, clientX: cx, clientY: cy };
        for (const ev of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
          try {
            const Ctor = ev.startsWith('pointer') && typeof PointerEvent === 'function' ? PointerEvent : MouseEvent;
            el.dispatchEvent(new Ctor(ev, opts));
          } catch (_) {}
        }
        try {
          if (typeof el.click === 'function') el.click();
          else if (clickable !== el && typeof clickable.click === 'function') clickable.click();
        } catch (e) {
          return { ok: false, reason: 'CLICK_ERR', error: String(e) };
        }
        return { ok: true, method: 'dom-point', tag: (clickable.tagName || '').toLowerCase(), cx, cy };
      })()
    """.trimIndent()
    val domRes = evalJs(tabId, clickJs, awaitPromise = false, timeoutMs = 5000L)
    val innerRes = domRes.optJSONObject("value")
    if (domRes.optBoolean("ok", false) && innerRes != null && innerRes.optBoolean("ok", false)) {
      return innerRes
    }
    // Fallback to raw Android MotionEvent for non-DOM surfaces (canvas/iframe).
    runOnMainSync {
      val now = SystemClock.uptimeMillis()
      val down = MotionEvent.obtain(now, now, MotionEvent.ACTION_DOWN, x, y, 0)
      val up = MotionEvent.obtain(now, now + 45L, MotionEvent.ACTION_UP, x, y, 0)
      holder.webView.dispatchTouchEvent(down)
      holder.webView.dispatchTouchEvent(up)
      down.recycle()
      up.recycle()
    }
    return JSONObject().put("ok", true).put("method", "motion-event")
  }

  private fun insertText(tabId: String, text: String): JSONObject {
    val quoted = JSONObject.quote(text)
    val js = """
      (() => {
        const el = document.activeElement;
        if (!el) return false;
        if (el.isContentEditable) {
          document.execCommand('insertText', false, $quoted);
          el.dispatchEvent(new Event('input', { bubbles: true }));
          return true;
        }
        const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
        const prev = el.value || '';
        const next = prev + $quoted;
        if (setter) setter.call(el, next); else el.value = next;
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
        return true;
      })()
    """.trimIndent()
    return evalJs(tabId, js, awaitPromise = false, timeoutMs = 8000L)
  }

  private fun handleClient(sock: Socket) {
    sock.use {
      try {
        sock.soTimeout = 30_000
        val input = BufferedInputStream(sock.getInputStream())
        val headerBuf = ByteArrayOutputStream()
        var matchState = 0
        while (true) {
          val b = input.read()
          if (b < 0) return
          headerBuf.write(b)
          matchState = when {
            matchState == 0 && b == '\r'.code -> 1
            matchState == 1 && b == '\n'.code -> 2
            matchState == 2 && b == '\r'.code -> 3
            matchState == 3 && b == '\n'.code -> 4
            b == '\r'.code -> 1
            else -> 0
          }
          if (matchState == 4) break
          if (headerBuf.size() > 32_768) return
        }
        val headerStr = headerBuf.toString("UTF-8")
        val lines = headerStr.split("\r\n").filter { it.isNotEmpty() }
        if (lines.isEmpty()) return
        val reqParts = lines[0].split(" ")
        if (reqParts.size < 2) return
        val method = reqParts[0].uppercase()
        val path = reqParts[1].substringBefore("?")
        val headers = HashMap<String, String>()
        for (i in 1 until lines.size) {
          val idx = lines[i].indexOf(':')
          if (idx > 0) {
            headers[lines[i].substring(0, idx).trim().lowercase()] = lines[i].substring(idx + 1).trim()
          }
        }
        val tokenHdr = headers["x-bridge-token"] ?: ""
        if (tokenHdr != authToken) {
          writeJson(sock, 403, JSONObject().put("ok", false).put("error", "Forbidden"))
          return
        }
        val contentLen = (headers["content-length"] ?: "0").toIntOrNull() ?: 0
        val bodyBytes = ByteArray(contentLen.coerceIn(0, 8 * 1024 * 1024))
        var read = 0
        while (read < bodyBytes.size) {
          val n = input.read(bodyBytes, read, bodyBytes.size - read)
          if (n <= 0) break
          read += n
        }
        val body = if (bodyBytes.isNotEmpty()) {
          try { JSONObject(String(bodyBytes, 0, read, Charsets.UTF_8)) } catch (_: Throwable) { JSONObject() }
        } else {
          JSONObject()
        }

        val (status, resp) = dispatch(method, path, body)
        writeJson(sock, status, resp)
      } catch (t: Throwable) {
        try {
          writeJson(sock, 500, JSONObject().put("ok", false).put("error", t.message ?: t.javaClass.simpleName))
        } catch (_: Throwable) {}
      }
    }
  }

  private fun dispatch(method: String, path: String, body: JSONObject): Pair<Int, JSONObject> {
      if (method == "GET" && path == "/health") {
      return 200 to JSONObject()
        .put("ok", true)
        .put("tabs", tabs.size)
        .put("active_mirror_tab", activeMirrorTabId)
        .put("sdk", Build.VERSION.SDK_INT)
        .put("x11_mirror_connected", X11FrameMirror.isConnected())
        .put("x11_frames_sent", X11FrameMirror.getFramesSent())
        .put("x11_error", X11FrameMirror.getLastError())
    }
    if (method == "GET" && path == "/tabs") {
      val arr = JSONArray()
      for (h in tabs.values) {
        arr.put(JSONObject().put("id", h.id).put("url", h.currentUrl).put("title", h.currentTitle))
      }
      return 200 to JSONObject().put("ok", true).put("tabs", arr)
    }
    val tabId = body.optString("tab_id").ifBlank { "default" }
    return when (path) {
      "/open" -> {
        val url = body.optString("url")
        val h = getOrCreateTab(tabId, url)
        val ctx = appContext
        if (ctx != null && !tabId.startsWith("webai_") && TermuxX11Manager.isX11Installed(ctx)) {
          ensureX11MirrorStarted()
          if (!TermuxX11Manager.isDirectX11Alive(ctx)) {
            TermuxX11Manager.startDirectX11Server(ctx, waitMs = 3500L)
          }
          // Run X11 mirroring in the background; only auto-switch to Termux:X11 once per session
          // to stop aggressive app <-> Termux:X11 bouncing.
          if (!x11AutoLaunchedOnce && body.optBoolean("auto_launch_x11", false)) {
            x11AutoLaunchedOnce = true
            TermuxX11Manager.launchTermuxX11(ctx)
          }
        }
        200 to JSONObject()
          .put("ok", true)
          .put("tab_id", h.id)
          .put("url", h.currentUrl)
          .put("x11_mirror", X11FrameMirror.isConnected())
          .put("x11_background", true)
      }
      "/navigate" -> {
        val url = body.optString("url")
        val h = getOrCreateTab(tabId, url)
        runOnMainSync {
          h.currentUrl = url
          h.webView.loadUrl(url)
        }
        200 to JSONObject().put("ok", true).put("tab_id", h.id).put("url", url)
      }
      "/eval" -> {
        val expr = body.optString("expression")
        val awaitP = body.optBoolean("await_promise", false)
        val timeoutMs = body.optLong("timeout_ms", 20_000L)
        200 to evalJs(tabId, expr, awaitP, timeoutMs)
      }
      "/click" -> {
        val x = body.optDouble("x", 0.0).toFloat()
        val y = body.optDouble("y", 0.0).toFloat()
        val fromView = body.optBoolean("from_view_pixels", false)
        200 to dispatchClick(tabId, x, y, fromViewPixels = fromView)
      }
      "/type" -> {
        200 to insertText(tabId, body.optString("text"))
      }
      "/screenshot" -> {
        200 to capturePngBase64(tabId)
      }
      "/front" -> {
        val h = tabs[tabId]
        if (h != null) {
          activeMirrorTabId = tabId
          ensureX11MirrorStarted()
          // Keep mirroring silently in the background; do NOT hijack foreground activity repeatedly.
          if (body.optBoolean("launch_x11", false)) {
            appContext?.let { ctx ->
              if (TermuxX11Manager.isX11Installed(ctx)) {
                TermuxX11Manager.launchTermuxX11(ctx)
              }
            }
          }
          mainHandler.post {
            try { h.webView.resumeTimers() } catch (_: Throwable) {}
            overlayListener?.invoke(h.webView, h.currentTitle.ifBlank { h.currentUrl.ifBlank { tabId } })
          }
          200 to JSONObject().put("ok", true).put("x11_mirror", X11FrameMirror.isConnected())
        } else {
          404 to JSONObject().put("ok", false).put("error", "Tab not found")
        }
      }
      "/close" -> {
        closeTab(tabId)
        200 to JSONObject().put("ok", true)
      }
      else -> 404 to JSONObject().put("ok", false).put("error", "Unknown path: $path")
    }
  }

  private fun writeJson(sock: Socket, status: Int, obj: JSONObject) {
    val bytes = obj.toString().toByteArray(Charsets.UTF_8)
    val reason = when (status) {
      200 -> "OK"
      403 -> "Forbidden"
      404 -> "Not Found"
      else -> "Error"
    }
    val head = "HTTP/1.1 $status $reason\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n\r\n"
    val out = sock.getOutputStream()
    out.write(head.toByteArray(Charsets.US_ASCII))
    out.write(bytes)
    out.flush()
  }
}

package com.onluyen.quizpeek.auth

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Base64
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.BindException
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.ServerSocket
import java.net.SocketTimeoutException
import java.net.URL
import java.net.URLEncoder
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

data class AuthUser(
  val username: String,
  val usernameKey: String,
  val email: String,
  val role: String,
  val provider: String,
  val token: String,
  val licenseKey: String,
  val licenseStatus: String,
)

data class AuthResult(
  val ok: Boolean,
  val message: String,
  val user: AuthUser? = null,
)

object QuizPeekAuthManager {
  const val AUTH_BASE_URL = "https://onluyen-key-vault-proxy.onluyen-vault.workers.dev"
  const val GOOGLE_CLIENT_ID = "379835639374-1710l0ar95lv2hk4od094ihsr63t1vmt.apps.googleusercontent.com"
  const val GOOGLE_REDIRECT_HOST = "127.0.0.1"
  const val GOOGLE_REDIRECT_PORT = 8765
  const val GOOGLE_REDIRECT_PATH = "/auth/google/callback"
  const val GOOGLE_REDIRECT_URI = "http://$GOOGLE_REDIRECT_HOST:$GOOGLE_REDIRECT_PORT$GOOGLE_REDIRECT_PATH"
  const val QUIZPEEK_RETURN_DEEP_LINK = "quizpeek://auth?ok=1"
  const val DISCORD_INVITE_URL = "https://discord.gg/QnC3xJ8UHM"

  private const val USER_AGENT = "QuizPeek-tool/1.1.7"
  private const val OAUTH_TIMEOUT_MS = 180_000

  fun deviceLabel(): String =
    "${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL} (Android ${android.os.Build.VERSION.RELEASE})".trim()

  private val activeServerSocket = AtomicReference<ServerSocket?>(null)
  private val cancelFlag = AtomicBoolean(false)

  private fun b64Url(bytes: ByteArray): String =
    Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)

  fun cancelGoogleOAuth() {
    cancelFlag.set(true)
    val sock = activeServerSocket.getAndSet(null)
    if (sock != null) {
      try { sock.close() } catch (_: Throwable) {}
    }
  }

  /**
   * Starts Google OAuth 2.0 via the verified Web Client ID and loopback redirect
   * (http://127.0.0.1:8765/auth/google/callback) so Android never hits
   * "400: invalid_request — Custom URI scheme is not enabled".
   *
   * If port 8765 is already bound (e.g. OnLuyen Studio is running on the same device),
   * falls back to delegating through OnLuyen's local /api/auth/google/url & /poll endpoints.
   */
  fun startGoogleLoopbackOAuth(
    context: Context,
    onResult: (AuthResult) -> Unit,
  ) {
    cancelGoogleOAuth()
    cancelFlag.set(false)

    val appCtx = context.applicationContext
    val state = b64Url(ByteArray(24).also { SecureRandom().nextBytes(it) })

    val serverSocket: ServerSocket? = try {
      ServerSocket(GOOGLE_REDIRECT_PORT, 4, InetAddress.getByName(GOOGLE_REDIRECT_HOST)).apply {
        reuseAddress = true
        soTimeout = OAUTH_TIMEOUT_MS
      }
    } catch (_: BindException) {
      null
    } catch (t: Throwable) {
      onResult(AuthResult(false, "Không mở được cổng xác thực Google nội bộ: ${t.message ?: t.javaClass.simpleName}"))
      return
    }

    if (serverSocket == null) {
      runViaLocalOnLuyenServer(appCtx, onResult)
      return
    }

    activeServerSocket.set(serverSocket)
    try {
      val enc = { s: String -> URLEncoder.encode(s, "UTF-8") }
      val authUrl = "https://accounts.google.com/o/oauth2/auth" +
        "?client_id=${enc(GOOGLE_CLIENT_ID)}" +
        "&redirect_uri=${enc(GOOGLE_REDIRECT_URI)}" +
        "&response_type=code" +
        "&scope=${enc("openid email profile")}" +
        "&access_type=online" +
        "&prompt=select_account" +
        "&state=${enc(state)}"

      val intent = Intent(Intent.ACTION_VIEW, Uri.parse(authUrl)).apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      }
      appCtx.startActivity(intent)
    } catch (t: Throwable) {
      cancelGoogleOAuth()
      onResult(AuthResult(false, "Không mở được trình duyệt đăng nhập Google: ${t.message ?: t.javaClass.simpleName}"))
      return
    }

    var callbackQuery: String? = null
    try {
      val deadline = System.currentTimeMillis() + OAUTH_TIMEOUT_MS
      while (!cancelFlag.get() && System.currentTimeMillis() < deadline) {
        val remaining = (deadline - System.currentTimeMillis()).toInt().coerceAtLeast(1000)
        serverSocket.soTimeout = remaining
        val client = try {
          serverSocket.accept()
        } catch (_: SocketTimeoutException) {
          break
        }
        client.use { sock ->
          sock.soTimeout = 5000
          val reader = BufferedReader(InputStreamReader(sock.getInputStream(), Charsets.UTF_8))
          val reqLine = reader.readLine().orEmpty()
          // Drain headers briefly
          var line = reader.readLine()
          while (!line.isNullOrEmpty()) {
            line = reader.readLine()
          }
          val pathAndQuery = reqLine.split(" ").getOrNull(1).orEmpty()
          val uri = Uri.parse("http://127.0.0.1$pathAndQuery")
          if (uri.path == GOOGLE_REDIRECT_PATH) {
            val err = uri.getQueryParameter("error")
            val ok = err.isNullOrBlank() && !uri.getQueryParameter("code").isNullOrBlank()
            val html = buildCallbackHtml(
              ok = ok,
              title = if (ok) "Đăng nhập Google thành công" else "Đăng nhập Google thất bại",
              message = if (ok) "Chạm nút bên dưới để quay lại ứng dụng QuizPeek." else "Google từ chối hoặc yêu cầu không hợp lệ.",
            )
            val htmlBytes = html.toByteArray(Charsets.UTF_8)
            val resp = buildString {
              append("HTTP/1.1 ${if (ok) "200 OK" else "400 Bad Request"}\r\n")
              append("Content-Type: text/html; charset=utf-8\r\n")
              append("Cache-Control: no-store\r\n")
              append("Connection: close\r\n")
              append("Content-Length: ${htmlBytes.size}\r\n\r\n")
            }
            val out = sock.getOutputStream()
            out.write(resp.toByteArray(Charsets.US_ASCII))
            out.write(htmlBytes)
            out.flush()
            callbackQuery = pathAndQuery
          } else {
            val notFound = "HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n"
            sock.getOutputStream().write(notFound.toByteArray(Charsets.US_ASCII))
            sock.getOutputStream().flush()
          }
        }
        if (callbackQuery != null) break
      }
    } catch (_: Throwable) {
      if (cancelFlag.get()) return
    } finally {
      activeServerSocket.compareAndSet(serverSocket, null)
      try { serverSocket.close() } catch (_: Throwable) {}
    }

    if (cancelFlag.get()) return
    val rawPath = callbackQuery
    if (rawPath.isNullOrBlank()) {
      onResult(AuthResult(false, "Hết thời gian chờ đăng nhập Google. Vui lòng thử lại."))
      return
    }
    val cbUri = Uri.parse("http://127.0.0.1$rawPath")
    val errParam = cbUri.getQueryParameter("error")
    if (!errParam.isNullOrBlank()) {
      onResult(AuthResult(false, "Google từ chối đăng nhập: $errParam"))
      return
    }
    val retState = cbUri.getQueryParameter("state").orEmpty()
    if (retState != state) {
      onResult(AuthResult(false, "Phiên xác thực Google không hợp lệ (state mismatch)."))
      return
    }
    val code = cbUri.getQueryParameter("code").orEmpty()
    if (code.isBlank()) {
      onResult(AuthResult(false, "Không nhận được mã xác thực từ Google."))
      return
    }
    val body = JSONObject()
      .put("code", code)
      .put("redirect_uri", GOOGLE_REDIRECT_URI)
      .put("device", deviceLabel())
    onResult(postAuthJson("/auth/google-code", body))
  }

  private fun runViaLocalOnLuyenServer(
    appCtx: Context,
    onResult: (AuthResult) -> Unit,
  ) {
    val ticket = "qp_" + b64Url(ByteArray(16).also { SecureRandom().nextBytes(it) })
    val urlResp = try {
      httpGet("http://$GOOGLE_REDIRECT_HOST:$GOOGLE_REDIRECT_PORT/api/auth/google/url?source=quizpeek&ticket=${URLEncoder.encode(ticket, "UTF-8")}")
    } catch (_: Throwable) {
      onResult(AuthResult(false, "Cổng 8765 đang bận. Hãy tạm đóng OnLuyen Studio hoặc đăng nhập bằng tài khoản/mật khẩu."))
      return
    }
    if (urlResp.first !in 200..299) {
      onResult(AuthResult(false, "Cổng 8765 đang bận. Hãy tạm đóng OnLuyen Studio để đăng nhập Google."))
      return
    }
    val authUrl = try { JSONObject(urlResp.second).optString("url", "") } catch (_: Throwable) { "" }
    if (authUrl.isBlank()) {
      onResult(AuthResult(false, "Không lấy được liên kết đăng nhập Google từ OnLuyen Studio."))
      return
    }
    try {
      appCtx.startActivity(
        Intent(Intent.ACTION_VIEW, Uri.parse(authUrl)).apply {
          addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        },
      )
    } catch (t: Throwable) {
      onResult(AuthResult(false, "Không mở được trình duyệt đăng nhập Google: ${t.message ?: t.javaClass.simpleName}"))
      return
    }

    val pollUrl = "http://$GOOGLE_REDIRECT_HOST:$GOOGLE_REDIRECT_PORT/api/auth/google/poll?ticket=${URLEncoder.encode(ticket, "UTF-8")}"
    for (i in 0 until 160) {
      if (cancelFlag.get()) return
      try {
        Thread.sleep(900L)
      } catch (_: InterruptedException) {
        return
      }
      val (code, text) = try {
        httpGet(pollUrl)
      } catch (_: Throwable) {
        continue
      }
      if (code !in 200..299) continue
      val obj = try { JSONObject(text) } catch (_: Throwable) { continue }
      if (obj.optBoolean("ready", false)) {
        val userObj = obj.optJSONObject("user")
        val tok = obj.optString("token", "")
        if (userObj != null) {
          val parsed = parseAuthUser(userObj, tok, overrideProvider = "google_local")
          onResult(AuthResult(true, "Đăng nhập Google thành công!", parsed))
          return
        }
      }
    }
    onResult(AuthResult(false, "Hết thời gian chờ đăng nhập Google. Vui lòng thử lại."))
  }

  private fun buildCallbackHtml(ok: Boolean, title: String, message: String): String {
    val color = if (ok) "#10B981" else "#EF4444"
    val autoScript = if (ok) {
      "<script>setTimeout(function(){window.location.href='$QUIZPEEK_RETURN_DEEP_LINK';},280);</script>"
    } else {
      ""
    }
    return """<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>$title</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#090D13;color:#F0F4F8;font-family:system-ui,sans-serif;padding:20px}
.card{max-width:420px;width:100%;background:#121824;border:1px solid rgba(255,255,255,.12);border-radius:16px;padding:22px;text-align:center}
h1{margin:0 0 8px;font-size:19px;color:$color}p{margin:0 0 14px;color:#A2B0C2;font-size:13.5px;line-height:1.5}
a{display:inline-block;padding:12px 18px;border-radius:12px;background:#6857F5;color:#fff;text-decoration:none;font-weight:700}</style></head>
<body><div class="card"><h1>$title</h1><p>$message</p><a href="$QUIZPEEK_RETURN_DEEP_LINK">Quay lại QuizPeek</a></div>$autoScript</body></html>"""
  }

  fun register(username: String, email: String, password: String): AuthResult {
    val body = JSONObject()
      .put("username", username.trim())
      .put("email", email.trim())
      .put("password", password)
      .put("device", deviceLabel())
    return postAuthJson("/auth/register", body)
  }

  fun login(username: String, password: String): AuthResult {
    val body = JSONObject()
      .put("username", username.trim())
      .put("password", password)
      .put("device", deviceLabel())
    return postAuthJson("/auth/login", body)
  }

  fun logout(username: String, usernameKey: String, email: String, token: String) {
    try {
      val body = JSONObject()
        .put("username", username)
        .put("username_key", usernameKey)
        .put("email", email)
        .put("token", token)
        .put("device", deviceLabel())
      httpPostJson("$AUTH_BASE_URL/auth/logout", body.toString())
    } catch (_: Throwable) {}
  }

  fun sendSupport(username: String, message: String): Pair<Boolean, String> {
    return try {
      val body = JSONObject()
        .put("username", username.ifBlank { "Khách" })
        .put("message", message.trim())
        .put("device", deviceLabel())
      val (code, resp) = httpPostJson("$AUTH_BASE_URL/quizpeek/support", body.toString())
      val obj = try { JSONObject(resp) } catch (_: Throwable) { JSONObject() }
      val ok = code in 200..299 && obj.optBoolean("ok", false)
      val msg = obj.optString("message", if (ok) "Đã gửi hỗ trợ tới Discord!" else "Không gửi được hỗ trợ.")
      ok to msg
    } catch (t: Throwable) {
      false to "Lỗi kết nối: ${t.message ?: t.javaClass.simpleName}"
    }
  }

  fun requestKey(username: String, email: String, note: String = ""): Pair<Boolean, String> {
    return try {
      val body = JSONObject()
        .put("username", username.ifBlank { email.ifBlank { "Khách" } })
        .put("email", email)
        .put("message", note.ifBlank { "Yêu cầu cấp key sử dụng QuizPeek tool." })
        .put("device", deviceLabel())
      val (code, resp) = httpPostJson("$AUTH_BASE_URL/quizpeek/request-key", body.toString())
      val obj = try { JSONObject(resp) } catch (_: Throwable) { JSONObject() }
      val ok = code in 200..299 && obj.optBoolean("ok", false)
      val msg = obj.optString("message", if (ok) "Đã gửi yêu cầu key tới Discord!" else "Không gửi được yêu cầu key.")
      ok to msg
    } catch (t: Throwable) {
      false to "Lỗi kết nối: ${t.message ?: t.javaClass.simpleName}"
    }
  }

  fun refreshMe(usernameKey: String, token: String): AuthResult {
    val body = JSONObject()
      .put("username_key", usernameKey)
      .put("token", token)
    return postAuthJson("/auth/me", body, overrideToken = token)
  }

  private fun parseAuthUser(userObj: JSONObject, token: String, overrideProvider: String? = null): AuthUser {
    val licObj = userObj.optJSONObject("license")
    val licKey = licObj?.optString("key", "")?.ifBlank { licObj.optString("deleted_key", "") } ?: ""
    val licStatus = when {
      licObj == null -> "Chưa có key"
      licObj.optBoolean("deleted_by_admin", false) -> "Đã bị Admin xóa"
      licObj.optBoolean("revoked", false) -> "Đã thu hồi"
      licObj.optBoolean("permanent", false) -> "VIP Vĩnh viễn"
      licKey.isNotBlank() -> {
        val exp = licObj.optString("expires_at_str", "")
        if (exp.isNotBlank()) "Đang hoạt động ($exp)" else "Đang hoạt động"
      }
      else -> "Chưa có key"
    }
    return AuthUser(
      username = userObj.optString("username", ""),
      usernameKey = userObj.optString("username_key", ""),
      email = userObj.optString("email", ""),
      role = userObj.optString("role", "user"),
      provider = overrideProvider ?: userObj.optString("provider", "password"),
      token = token,
      licenseKey = licKey,
      licenseStatus = licStatus,
    )
  }

  private fun postAuthJson(path: String, body: JSONObject, overrideToken: String = ""): AuthResult {
    return try {
      val (code, respText) = httpPostJson("$AUTH_BASE_URL$path", body.toString())
      val obj = try { JSONObject(respText) } catch (_: Throwable) { JSONObject() }
      val ok = code in 200..299 && obj.optBoolean("ok", false)
      val msg = obj.optString("message", if (ok) "Thành công!" else "Lỗi xác thực (HTTP $code).")
      if (!ok) {
        return AuthResult(false, msg)
      }
      val userObj = obj.optJSONObject("user") ?: return AuthResult(false, "Phản hồi tài khoản không hợp lệ.")
      val tok = obj.optString("token", overrideToken)
      AuthResult(
        ok = true,
        message = msg,
        user = parseAuthUser(userObj, tok),
      )
    } catch (t: Throwable) {
      AuthResult(false, "Lỗi kết nối máy chủ: ${t.message ?: t.javaClass.simpleName}")
    }
  }

  private fun httpGet(urlStr: String): Pair<Int, String> {
    val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
      requestMethod = "GET"
      connectTimeout = 4_000
      readTimeout = 5_000
      setRequestProperty("Accept", "application/json")
      setRequestProperty("User-Agent", USER_AGENT)
    }
    try {
      val code = conn.responseCode
      val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
      val text = stream.bufferedReader(Charsets.UTF_8).use { it.readText() }
      return code to text
    } finally {
      try { conn.disconnect() } catch (_: Throwable) {}
    }
  }

  private fun httpPostJson(urlStr: String, jsonBody: String): Pair<Int, String> {
    val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
      requestMethod = "POST"
      doOutput = true
      connectTimeout = 12_000
      readTimeout = 15_000
      setRequestProperty("Content-Type", "application/json; charset=utf-8")
      setRequestProperty("Accept", "application/json")
      setRequestProperty("User-Agent", USER_AGENT)
    }
    try {
      OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(jsonBody) }
      val code = conn.responseCode
      val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
      val text = stream.bufferedReader(Charsets.UTF_8).use { it.readText() }
      return code to text
    } finally {
      try { conn.disconnect() } catch (_: Throwable) {}
    }
  }
}

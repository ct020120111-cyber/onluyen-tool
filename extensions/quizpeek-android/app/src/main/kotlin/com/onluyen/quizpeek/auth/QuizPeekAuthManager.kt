package com.onluyen.quizpeek.auth

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Base64
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom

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
  const val GOOGLE_CLIENT_ID = "379835639374-83m2u1e4drdenc5tmobjkuiha7ljmlfj.apps.googleusercontent.com"
  const val GOOGLE_REDIRECT_SCHEME = "com.googleusercontent.apps.379835639374-83m2u1e4drdenc5tmobjkuiha7ljmlfj"
  const val GOOGLE_REDIRECT_URI = "$GOOGLE_REDIRECT_SCHEME:/oauth2redirect"
  const val DISCORD_INVITE_URL = "https://discord.gg/QnC3xJ8UHM"

  private const val PREFS_PKCE = "quizpeek_oauth_pkce"

  private fun b64Url(bytes: ByteArray): String =
    Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)

  fun startGoogleOAuthInBrowser(context: Context) {
    val verifierBytes = ByteArray(32).also { SecureRandom().nextBytes(it) }
    val verifier = b64Url(verifierBytes)
    val stateBytes = ByteArray(16).also { SecureRandom().nextBytes(it) }
    val state = b64Url(stateBytes)
    val challenge = b64Url(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray(Charsets.US_ASCII)))

    context.getSharedPreferences(PREFS_PKCE, Context.MODE_PRIVATE).edit()
      .putString("verifier", verifier)
      .putString("state", state)
      .apply()

    val enc = { s: String -> URLEncoder.encode(s, "UTF-8") }
    val url = "https://accounts.google.com/o/oauth2/v2/auth" +
      "?client_id=${enc(GOOGLE_CLIENT_ID)}" +
      "&redirect_uri=${enc(GOOGLE_REDIRECT_URI)}" +
      "&response_type=code" +
      "&scope=${enc("openid email profile")}" +
      "&code_challenge=${enc(challenge)}" +
      "&code_challenge_method=S256" +
      "&state=${enc(state)}" +
      "&prompt=select_account"

    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
      addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    context.startActivity(intent)
  }

  fun exchangeGoogleRedirect(context: Context, uri: Uri): AuthResult {
    val errParam = uri.getQueryParameter("error")
    if (!errParam.isNullOrBlank()) {
      return AuthResult(false, "Google từ chối đăng nhập: $errParam")
    }
    val code = uri.getQueryParameter("code").orEmpty()
    val state = uri.getQueryParameter("state").orEmpty()
    val sp = context.getSharedPreferences(PREFS_PKCE, Context.MODE_PRIVATE)
    val savedVerifier = sp.getString("verifier", "").orEmpty()
    val savedState = sp.getString("state", "").orEmpty()
    sp.edit().clear().apply()

    if (code.isBlank()) return AuthResult(false, "Không nhận được mã xác thực từ Google.")
    if (savedState.isNotBlank() && state != savedState) {
      return AuthResult(false, "Phiên xác thực Google không hợp lệ (state mismatch).")
    }
    if (savedVerifier.isBlank()) {
      return AuthResult(false, "Thiếu PKCE verifier. Hãy bấm Đăng nhập Google lại.")
    }

    val enc = { s: String -> URLEncoder.encode(s, "UTF-8") }
    val form = "code=${enc(code)}" +
      "&client_id=${enc(GOOGLE_CLIENT_ID)}" +
      "&code_verifier=${enc(savedVerifier)}" +
      "&redirect_uri=${enc(GOOGLE_REDIRECT_URI)}" +
      "&grant_type=authorization_code"

    val (tCode, tBody) = httpPostForm("https://oauth2.googleapis.com/token", form)
    if (tCode !in 200..299) {
      val hint = try { JSONObject(tBody).optString("error_description", JSONObject(tBody).optString("error", "")) } catch (_: Throwable) { "" }
      return AuthResult(false, "Đổi token Google thất bại (HTTP $tCode)${if (hint.isNotBlank()) ": $hint" else ""}.")
    }
    val idToken = try { JSONObject(tBody).optString("id_token", "") } catch (_: Throwable) { "" }
    if (idToken.isBlank()) {
      return AuthResult(false, "Google không trả về id_token.")
    }
    return postAuthJson("/auth/google", JSONObject().put("id_token", idToken))
  }

  fun register(username: String, email: String, password: String): AuthResult {
    val body = JSONObject()
      .put("username", username.trim())
      .put("email", email.trim())
      .put("password", password)
    return postAuthJson("/auth/register", body)
  }

  fun login(username: String, password: String): AuthResult {
    val body = JSONObject()
      .put("username", username.trim())
      .put("password", password)
    return postAuthJson("/auth/login", body)
  }

  fun refreshMe(usernameKey: String, token: String): AuthResult {
    val body = JSONObject()
      .put("username_key", usernameKey)
      .put("token", token)
    return postAuthJson("/auth/me", body, overrideToken = token)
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
      val licObj = userObj.optJSONObject("license")
      val licKey = licObj?.optString("key", "")?.ifBlank { licObj.optString("deleted_key", "") } ?: ""
      val licStatus = when {
        licObj == null -> "Chưa có key"
        licObj.optBoolean("deleted_by_admin", false) -> "Đã bị Admin xóa"
        licObj.optBoolean("revoked", false) -> "Đã thu hồi"
        licObj.optBoolean("permanent", false) -> "VIP Vĩnh viễn"
        licKey.isNotBlank() -> "Đang hoạt động (${licObj.optString("expires_at_str", "")})"
        else -> "Chưa có key"
      }
      val tok = obj.optString("token", overrideToken)
      AuthResult(
        ok = true,
        message = msg,
        user = AuthUser(
          username = userObj.optString("username", ""),
          usernameKey = userObj.optString("username_key", ""),
          email = userObj.optString("email", ""),
          role = userObj.optString("role", "user"),
          provider = userObj.optString("provider", "password"),
          token = tok,
          licenseKey = licKey,
          licenseStatus = licStatus,
        ),
      )
    } catch (t: Throwable) {
      AuthResult(false, "Lỗi kết nối máy chủ: ${t.message ?: t.javaClass.simpleName}")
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
      setRequestProperty("User-Agent", "QuizPeek-Android/1.1.4")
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

  private fun httpPostForm(urlStr: String, formBody: String): Pair<Int, String> {
    val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
      requestMethod = "POST"
      doOutput = true
      connectTimeout = 12_000
      readTimeout = 15_000
      setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
      setRequestProperty("Accept", "application/json")
      setRequestProperty("User-Agent", "QuizPeek-Android/1.1.4")
    }
    try {
      OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(formBody) }
      val code = conn.responseCode
      val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
      val text = stream.bufferedReader(Charsets.UTF_8).use { it.readText() }
      return code to text
    } finally {
      try { conn.disconnect() } catch (_: Throwable) {}
    }
  }
}

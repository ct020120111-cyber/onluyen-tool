package com.onluyen.quizpeek.data

import android.content.Context
import android.content.SharedPreferences

class QuizPeekPrefs(context: Context) {
  private val prefs: SharedPreferences =
    context.applicationContext.getSharedPreferences("quizpeek_prefs", Context.MODE_PRIVATE)

  var answerMode: String
    get() = prefs.getString("answer_mode", "fast") ?: "fast"
    set(value) = prefs.edit().putString("answer_mode", if (value == "accurate") "accurate" else "fast").apply()

  var questionType: String
    get() = prefs.getString("question_type", "auto") ?: "auto"
    set(value) {
      val clean = if (value in setOf("mcq", "fill", "essay")) value else "auto"
      prefs.edit().putString("question_type", clean).apply()
    }

  var newChatOnSolve: Boolean
    get() = prefs.getBoolean("new_chat_on_solve", true)
    set(value) = prefs.edit().putBoolean("new_chat_on_solve", value).apply()

  var lang: String
    get() = prefs.getString("lang", "vi") ?: "vi"
    set(value) = prefs.edit().putString("lang", if (value == "en") "en" else "vi").apply()

  var bubbleX: Int
    get() = prefs.getInt("bubble_x", Int.MIN_VALUE)
    set(value) = prefs.edit().putInt("bubble_x", value).apply()

  var bubbleY: Int
    get() = prefs.getInt("bubble_y", 280)
    set(value) = prefs.edit().putInt("bubble_y", value).apply()

  var geminiLoggedIn: Boolean
    get() = prefs.getBoolean("gemini_logged_in", false)
    set(value) = prefs.edit().putBoolean("gemini_logged_in", value).apply()

  var geminiEmail: String
    get() = prefs.getString("gemini_email", "") ?: ""
    set(value) = prefs.edit().putString("gemini_email", value).apply()

  var lastAnswer: String
    get() = prefs.getString("last_answer", "") ?: ""
    set(value) = prefs.edit().putString("last_answer", value).apply()

  var lastQuestionLabel: String
    get() = prefs.getString("last_question_label", "") ?: ""
    set(value) = prefs.edit().putString("last_question_label", value).apply()

  var lastQuestionType: String
    get() = prefs.getString("last_question_type", "mcq") ?: "mcq"
    set(value) = prefs.edit().putString("last_question_type", value).apply()

  var accountLoggedIn: Boolean
    get() = prefs.getBoolean("account_logged_in", false)
    set(value) = prefs.edit().putBoolean("account_logged_in", value).apply()

  var accountUsername: String
    get() = prefs.getString("account_username", "") ?: ""
    set(value) = prefs.edit().putString("account_username", value).apply()

  var accountUsernameKey: String
    get() = prefs.getString("account_username_key", "") ?: ""
    set(value) = prefs.edit().putString("account_username_key", value).apply()

  var accountEmail: String
    get() = prefs.getString("account_email", "") ?: ""
    set(value) = prefs.edit().putString("account_email", value).apply()

  var accountRole: String
    get() = prefs.getString("account_role", "user") ?: "user"
    set(value) = prefs.edit().putString("account_role", value).apply()

  var accountProvider: String
    get() = prefs.getString("account_provider", "password") ?: "password"
    set(value) = prefs.edit().putString("account_provider", value).apply()

  var accountToken: String
    get() = prefs.getString("account_token", "") ?: ""
    set(value) = prefs.edit().putString("account_token", value).apply()

  var accountLicenseKey: String
    get() = prefs.getString("account_license_key", "") ?: ""
    set(value) = prefs.edit().putString("account_license_key", value).apply()

  var accountLicenseStatus: String
    get() = prefs.getString("account_license_status", "Chưa có key") ?: "Chưa có key"
    set(value) = prefs.edit().putString("account_license_status", value).apply()

  var rememberedUsername: String
    get() = prefs.getString("remembered_username", "") ?: ""
    set(value) = prefs.edit().putString("remembered_username", value).apply()

  fun clearAccountSession() {
    prefs.edit()
      .putBoolean("account_logged_in", false)
      .remove("account_token")
      .remove("account_username")
      .remove("account_username_key")
      .remove("account_email")
      .remove("account_role")
      .remove("account_provider")
      .remove("account_license_key")
      .remove("account_license_status")
      .apply()
  }
}

package com.onluyen.quizpeek.ui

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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
fun QuizPeekAuthScreen(
  savedUsername: String,
  isBusy: Boolean,
  errorText: String,
  successText: String,
  onLogin: (username: String, password: String, remember: Boolean) -> Unit,
  onRegister: (username: String, email: String, password: String) -> Unit,
  onGoogleLogin: () -> Unit,
  onOpenDiscord: () -> Unit,
  onClearFeedback: () -> Unit,
) {
  var isRegister by remember { mutableStateOf(false) }
  var username by remember { mutableStateOf(savedUsername) }
  var email by remember { mutableStateOf("") }
  var password by remember { mutableStateOf("") }
  var confirmPassword by remember { mutableStateOf("") }
  var showPassword by remember { mutableStateOf(false) }
  var rememberUser by remember { mutableStateOf(savedUsername.isNotBlank()) }
  var localError by remember { mutableStateOf("") }

  val shownErr = localError.ifBlank { errorText }

  val pwScore = remember(password) {
    var s = 0
    if (password.length >= 6) s++
    if (password.length >= 8) s++
    if (password.any { it.isUpperCase() } && password.any { it.isDigit() }) s++
    if (password.any { !it.isLetterOrDigit() }) s++
    s
  }
  val pwColors = listOf(Color(0xFF475569), Color(0xFFEF4444), Color(0xFFF59E0B), Color(0xFF3B82F6), Color(0xFF10B981))
  val pwLabels = listOf("Chưa nhập", "Yếu", "Trung bình", "Khá", "Mạnh")

  val fieldColors = OutlinedTextFieldDefaults.colors(
    focusedBorderColor = Color(0xFF7B61FF),
    unfocusedBorderColor = Color(0x28FFFFFF),
    focusedTextColor = Color(0xFFF0F4F8),
    unfocusedTextColor = Color(0xFFF0F4F8),
    focusedLabelColor = Color(0xFFC4B5FD),
    unfocusedLabelColor = Color(0xFF94A3B8),
    cursorColor = Color(0xFF7B61FF),
    focusedContainerColor = Color(0xFF0E1420),
    unfocusedContainerColor = Color(0xFF0E1420),
  )

  Column(
    modifier = Modifier
      .fillMaxSize()
      .background(Color(0xFF090D13))
      .verticalScroll(rememberScrollState())
      .padding(20.dp),
    horizontalAlignment = Alignment.CenterHorizontally,
    verticalArrangement = Arrangement.Center,
  ) {
    Box(
      modifier = Modifier
        .size(56.dp)
        .clip(RoundedCornerShape(16.dp))
        .background(Brush.linearGradient(listOf(Color(0xFF7B61FF), Color(0xFF3D8BFF)))),
      contentAlignment = Alignment.Center,
    ) {
      Text("✦", color = Color.White, fontSize = 28.sp, fontWeight = FontWeight.Bold)
    }
    Spacer(modifier = Modifier.height(10.dp))
    Text("QuizPeek · OnLuyen", color = Color(0xFFF0F4F8), fontSize = 22.sp, fontWeight = FontWeight.ExtraBold)
    Text(
      "Đăng nhập đồng bộ tài khoản & bản quyền với OnLuyen Studio",
      color = Color(0xFF94A3B8),
      fontSize = 12.5.sp,
      textAlign = TextAlign.Center,
    )
    Spacer(modifier = Modifier.height(18.dp))

    Column(
      modifier = Modifier
        .fillMaxWidth()
        .clip(RoundedCornerShape(18.dp))
        .background(Color(0xFF121824))
        .border(1.dp, Color(0x1FFFFFFF), RoundedCornerShape(18.dp))
        .padding(16.dp),
      verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
      // Segmented Login / Register Tabs
      Row(
        modifier = Modifier
          .fillMaxWidth()
          .clip(RoundedCornerShape(12.dp))
          .background(Color(0xFF0B1018))
          .padding(4.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
      ) {
        TabPill(modifier = Modifier.weight(1f), label = "Đăng nhập", selected = !isRegister) {
          isRegister = false
          localError = ""
          onClearFeedback()
        }
        TabPill(modifier = Modifier.weight(1f), label = "Đăng ký", selected = isRegister) {
          isRegister = true
          localError = ""
          onClearFeedback()
        }
      }

      Text(
        if (isRegister) "Tạo tài khoản mới" else "Chào mừng trở lại!",
        color = Color(0xFFF0F4F8),
        fontSize = 17.sp,
        fontWeight = FontWeight.Bold,
      )

      OutlinedTextField(
        value = username,
        onValueChange = { username = it; localError = "" },
        label = { Text(if (isRegister) "Tên tài khoản (3–40 ký tự)" else "Tên tài khoản hoặc Email") },
        singleLine = true,
        enabled = !isBusy,
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        colors = fieldColors,
      )

      if (isRegister) {
        OutlinedTextField(
          value = email,
          onValueChange = { email = it; localError = "" },
          label = { Text("Email khôi phục") },
          singleLine = true,
          enabled = !isBusy,
          keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
          modifier = Modifier.fillMaxWidth(),
          shape = RoundedCornerShape(12.dp),
          colors = fieldColors,
        )
      }

      OutlinedTextField(
        value = password,
        onValueChange = { password = it; localError = "" },
        label = { Text("Mật khẩu") },
        singleLine = true,
        enabled = !isBusy,
        visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        trailingIcon = {
          Text(
            text = if (showPassword) "Ẩn" else "Hiện",
            color = Color(0xFFC4B5FD),
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            modifier = Modifier
              .clickable { showPassword = !showPassword }
              .padding(end = 10.dp),
          )
        },
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        colors = fieldColors,
      )

      if (isRegister) {
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
          Box(
            modifier = Modifier
              .weight(1f)
              .height(5.dp)
              .clip(RoundedCornerShape(99.dp))
              .background(Color(0xFF232C3F)),
          ) {
            Box(
              modifier = Modifier
                .fillMaxWidth(fraction = (pwScore / 4f).coerceIn(0f, 1f))
                .height(5.dp)
                .background(pwColors[pwScore.coerceIn(0, 4)]),
            )
          }
          Text(pwLabels[pwScore.coerceIn(0, 4)], color = pwColors[pwScore.coerceIn(0, 4)], fontSize = 11.sp)
        }

        OutlinedTextField(
          value = confirmPassword,
          onValueChange = { confirmPassword = it; localError = "" },
          label = { Text("Xác nhận mật khẩu") },
          singleLine = true,
          enabled = !isBusy,
          visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
          keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
          modifier = Modifier.fillMaxWidth(),
          shape = RoundedCornerShape(12.dp),
          colors = fieldColors,
        )
      } else {
        Row(verticalAlignment = Alignment.CenterVertically) {
          Checkbox(
            checked = rememberUser,
            onCheckedChange = { rememberUser = it },
            colors = CheckboxDefaults.colors(checkedColor = Color(0xFF6857F5)),
          )
          Text("Ghi nhớ tài khoản", color = Color(0xFFA2B0C2), fontSize = 12.5.sp)
        }
      }

      if (shownErr.isNotBlank()) {
        Text(shownErr, color = Color(0xFFFF6B81), fontSize = 12.sp, lineHeight = 16.sp)
      }
      if (successText.isNotBlank()) {
        Text(successText, color = Color(0xFF2ECC71), fontSize = 12.sp, lineHeight = 16.sp)
      }

      Button(
        onClick = {
          localError = ""
          if (isRegister) {
            when {
              username.trim().length < 3 -> localError = "Tên tài khoản phải có ít nhất 3 ký tự."
              !email.contains("@") || !email.contains(".") -> localError = "Vui lòng nhập email hợp lệ."
              password.length < 6 -> localError = "Mật khẩu phải có ít nhất 6 ký tự."
              password != confirmPassword -> localError = "Mật khẩu xác nhận không khớp."
              else -> onRegister(username.trim(), email.trim(), password)
            }
          } else {
            when {
              username.trim().isBlank() || password.isBlank() -> localError = "Vui lòng nhập đủ tài khoản và mật khẩu."
              else -> onLogin(username.trim(), password, rememberUser)
            }
          }
        },
        enabled = !isBusy,
        modifier = Modifier.fillMaxWidth().height(48.dp),
        shape = RoundedCornerShape(12.dp),
        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF6857F5)),
      ) {
        if (isBusy) {
          CircularProgressIndicator(modifier = Modifier.size(20.dp), color = Color.White, strokeWidth = 2.dp)
        } else {
          Text(
            if (isRegister) "Tạo tài khoản" else "Đăng nhập",
            color = Color.White,
            fontSize = 14.5.sp,
            fontWeight = FontWeight.Bold,
          )
        }
      }

      Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
      ) {
        Box(modifier = Modifier.weight(1f).height(1.dp).background(Color(0x1FFFFFFF)))
        Text("HOẶC", color = Color(0xFF64748B), fontSize = 10.5.sp, fontWeight = FontWeight.Bold)
        Box(modifier = Modifier.weight(1f).height(1.dp).background(Color(0x1FFFFFFF)))
      }

      OutlinedButton(
        onClick = onGoogleLogin,
        enabled = !isBusy,
        modifier = Modifier.fillMaxWidth().height(46.dp),
        shape = RoundedCornerShape(12.dp),
      ) {
        Text(
          if (isRegister) "Đăng ký nhanh bằng Google" else "Tiếp tục với Google",
          color = Color(0xFFF0F4F8),
          fontSize = 13.5.sp,
          fontWeight = FontWeight.SemiBold,
        )
      }

      Spacer(modifier = Modifier.height(2.dp))
      Text(
        "Cần hỗ trợ hoặc cấp key? Chạm để tham gia Discord Admin",
        color = Color(0xFF8A7BF8),
        fontSize = 11.5.sp,
        textAlign = TextAlign.Center,
        modifier = Modifier
          .fillMaxWidth()
          .clickable(onClick = onOpenDiscord)
          .padding(vertical = 4.dp),
      )
    }

    Spacer(modifier = Modifier.height(12.dp))
    Text("OnLuyen Tool · Secure Access", color = Color(0xFF475569), fontSize = 11.sp)
  }
}

@Composable
private fun TabPill(
  modifier: Modifier = Modifier,
  label: String,
  selected: Boolean,
  onClick: () -> Unit,
) {
  Box(
    modifier = modifier
      .clip(RoundedCornerShape(9.dp))
      .background(if (selected) Color(0xFF6857F5) else Color.Transparent)
      .clickable(onClick = onClick)
      .padding(vertical = 9.dp),
    contentAlignment = Alignment.Center,
  ) {
    Text(
      text = label,
      color = if (selected) Color.White else Color(0xFF94A3B8),
      fontSize = 13.sp,
      fontWeight = FontWeight.Bold,
    )
  }
}

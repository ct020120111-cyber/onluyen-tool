package com.onluyen.quizpeek.overlay

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.GridLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.onluyen.quizpeek.data.AnswerFormatters

class AnswerOverlayCard(
  private val context: Context,
  private val windowManager: WindowManager,
) {
  private val mainHandler = Handler(Looper.getMainLooper())
  private var cardView: LinearLayout? = null
  private val dismissRunnable = Runnable { hide() }

  private fun dp(v: Int): Int =
    TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), context.resources.displayMetrics).toInt()

  fun showLoading(lang: String = "vi", questionLabel: String = "") {
    showAnswer(
      text = "...",
      loading = true,
      questionType = "mcq",
      lang = lang,
      autoCopy = false,
      questionLabel = questionLabel,
    )
  }

  fun showError(message: String, lang: String = "vi", onClickAction: (() -> Unit)? = null) {
    val prefix = if (lang == "en") "Error" else "Lỗi"
    showAnswer(
      text = "$prefix: $message",
      loading = false,
      questionType = "essay",
      lang = lang,
      autoCopy = false,
      questionLabel = "",
      onCustomClick = onClickAction,
    )
  }

  fun showAnswer(
    text: String,
    loading: Boolean,
    questionType: String,
    lang: String,
    autoCopy: Boolean,
    questionLabel: String,
    onCustomClick: (() -> Unit)? = null,
  ) {
    mainHandler.removeCallbacks(dismissRunnable)
    hideImmediate()

    val isEn = lang == "en"
    val isError = text.startsWith("Lỗi:") || text.startsWith("Error:")
    val tfItems = if (!loading && !isError) AnswerFormatters.parseTrueFalseItems(text) else null
    val isTf = tfItems != null || questionType == "tf"
    val isWritten = !loading && !isError && (questionType == "fill" || questionType == "essay")
    val isEssay = !loading && !isError && !isTf && (questionType == "essay" || text.length > 40 || text.contains("\n"))
    val isLongEssay = isEssay && (text.length > 180 || text.count { it == '\n' } >= 4)
    val isMultiOrLong = !isEssay && !isTf && (questionType == "fill" || (text.length > 5 && text != "..."))
    val shouldAutoCopy = autoCopy && !loading && !isError && text != "?" && (questionType == "essay" || questionType == "fill")

    val dm = context.resources.displayMetrics
    val screenW = dm.widthPixels
    val screenH = dm.heightPixels
    val safeMarginH = dp(16)
    val safeMaxW = (screenW - safeMarginH * 2).coerceAtLeast(dp(180))
    val essayFontSp = when {
      text.length > 500 -> 9.5f
      text.length > 320 -> 10.5f
      text.length > 180 -> 11.5f
      text.length > 90 -> 12.5f
      else -> 13.5f
    }
    val tfMaxW = (safeMaxW * 0.72f).toInt().coerceIn(dp(170).coerceAtMost(safeMaxW), dp(250).coerceAtMost(safeMaxW))
    val tfCellMinW = ((tfMaxW - dp(36)) / 2).coerceAtLeast(dp(64))
    val tfFontSp = if (tfItems != null && tfItems.any { it.value.length > 2 || it.key.length > 2 }) 13f else 15f
    val maxEssayScrollH = if (isLongEssay) {
      (screenH / 4).coerceIn(dp(110), dp(220))
    } else {
      (screenH / 4).coerceIn(dp(90), dp(190))
    }

    val container = LinearLayout(context).apply {
      orientation = LinearLayout.VERTICAL
      gravity = if (isEssay) Gravity.START else Gravity.CENTER_HORIZONTAL
      elevation = dp(12).toFloat()
      val padH = dp(if (isEssay) 12 else if (isTf) 10 else if (isMultiOrLong) 14 else 18)
      val padV = dp(if (isEssay) 9 else if (isTf) 9 else 11)
      setPadding(padH, padV, padH, padV)
      background = GradientDrawable().apply {
        shape = GradientDrawable.RECTANGLE
        cornerRadius = dp(14).toFloat()
        setColor(Color.parseColor(if (isError) "#F27F1D1D" else "#F211111B"))
        setStroke(dp(1), Color.parseColor("#24FFFFFF"))
      }
      setOnClickListener {
        if (onCustomClick != null) {
          hide()
          onCustomClick()
          return@setOnClickListener
        }
        if (!loading && !isError && text.isNotBlank() && text != "?") {
          copyToClipboard(text)
        }
        hide()
      }
    }

    if (questionLabel.isNotBlank() || loading) {
      val parts = mutableListOf<String>()
      if (questionLabel.isNotBlank()) parts.add(questionLabel)
      if (loading) {
        parts.add(if (isEn) "Solving..." else "Đang giải...")
      } else if (isTf) {
        parts.add(if (isEn) "True/False" else "Đúng / Sai")
      }
      val pill = TextView(context).apply {
        this.text = parts.joinToString(" · ")
        setTextColor(Color.parseColor("#C4B5FD"))
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f)
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        setPadding(dp(9), dp(3), dp(9), dp(3))
        background = GradientDrawable().apply {
          shape = GradientDrawable.RECTANGLE
          cornerRadius = dp(99).toFloat()
          setColor(Color.parseColor("#388A7BF8"))
          setStroke(dp(1), Color.parseColor("#738A7BF8"))
        }
      }
      val lp = LinearLayout.LayoutParams(
        LinearLayout.LayoutParams.WRAP_CONTENT,
        LinearLayout.LayoutParams.WRAP_CONTENT,
      ).apply {
        bottomMargin = if (loading && questionLabel.isBlank()) 0 else dp(8)
      }
      container.addView(pill, lp)
    }

    if (tfItems != null) {
      val grid = GridLayout(context).apply {
        columnCount = 2
        rowCount = (tfItems.size + 1) / 2
      }
      for ((idx, item) in tfItems.withIndex()) {
        val isTrue = item.value == "Đ"
        val cell = TextView(context).apply {
          this.text = "${item.key}) ${item.value}"
          gravity = Gravity.CENTER
          setTextSize(TypedValue.COMPLEX_UNIT_SP, tfFontSp)
          maxLines = 2
          typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
          setTextColor(Color.parseColor(if (isTrue) "#6EE7B7" else "#FCA5A5"))
          setPadding(dp(8), dp(6), dp(8), dp(6))
          minWidth = tfCellMinW
          maxWidth = tfCellMinW + dp(12)
          background = GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = dp(9).toFloat()
            setColor(Color.parseColor(if (isTrue) "#2E10B981" else "#2EEF4444"))
            setStroke(dp(1), Color.parseColor(if (isTrue) "#7310B981" else "#73EF4444"))
          }
        }
        val glp = GridLayout.LayoutParams(
          GridLayout.spec(idx / 2),
          GridLayout.spec(idx % 2, 1f),
        ).apply {
          val m = dp(3)
          width = 0
          setMargins(m, m, m, m)
        }
        grid.addView(cell, glp)
      }
      val gridLp = LinearLayout.LayoutParams(
        tfMaxW - dp(20),
        LinearLayout.LayoutParams.WRAP_CONTENT,
      )
      container.addView(grid, gridLp)
    } else if (!(loading && questionLabel.isNotBlank())) {
      val mainText = TextView(context).apply {
        this.text = text
        setTextColor(Color.WHITE)
        gravity = if (isEssay) Gravity.START else Gravity.CENTER
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        setTextSize(
          TypedValue.COMPLEX_UNIT_SP,
          when {
            isEssay -> essayFontSp
            isMultiOrLong -> if (text.length > 22) 15f else 18f
            else -> 26f
          },
        )
        setLineSpacing(dp(1).toFloat(), if (isLongEssay) 1.08f else 1.12f)
      }
      if (isEssay) {
        val scroll = ScrollView(context).apply {
          isVerticalScrollBarEnabled = true
          addView(
            mainText,
            android.widget.FrameLayout.LayoutParams(
              android.widget.FrameLayout.LayoutParams.MATCH_PARENT,
              android.widget.FrameLayout.LayoutParams.WRAP_CONTENT,
            ),
          )
        }
        val slp = LinearLayout.LayoutParams(
          LinearLayout.LayoutParams.MATCH_PARENT,
          if (isLongEssay) maxEssayScrollH else LinearLayout.LayoutParams.WRAP_CONTENT,
        )
        container.addView(scroll, slp)
        if (!isLongEssay) {
          container.post {
            if (scroll.height > maxEssayScrollH) {
              scroll.layoutParams = scroll.layoutParams.apply { height = maxEssayScrollH }
              scroll.requestLayout()
            }
          }
        }
      } else {
        container.addView(
          mainText,
          LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT,
          ),
        )
      }
    }

    if (shouldAutoCopy) {
      val copied = copyToClipboard(text)
      val divider = View(context).apply {
        setBackgroundColor(Color.parseColor("#24FFFFFF"))
      }
      container.addView(
        divider,
        LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(1)).apply {
          topMargin = dp(8)
          bottomMargin = dp(6)
        },
      )
      val hint = TextView(context).apply {
        this.text = if (copied) {
          if (isEn) "✓ Copied — long press field to paste" else "✓ Đã chép vào bộ nhớ tạm — chạm giữ để dán"
        } else {
          if (isEn) "Tap box to copy" else "Chạm vào khung để sao chép"
        }
        setTextColor(Color.parseColor(if (copied) "#6EE7B7" else "#FCD34D"))
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f)
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
      }
      container.addView(hint)
    }

    val maxWidthPx = when {
      isEssay -> safeMaxW.coerceAtMost(dp(340))
      isTf -> tfMaxW
      isMultiOrLong -> safeMaxW.coerceAtMost(dp(280))
      else -> safeMaxW.coerceAtMost(dp(220))
    }

    val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
    } else {
      @Suppress("DEPRECATION")
      WindowManager.LayoutParams.TYPE_PHONE
    }

    val maxHeightPx = (screenH / 4).coerceIn(dp(120), dp(260))
    val params = WindowManager.LayoutParams(
      when {
        isEssay -> maxWidthPx
        isTf -> tfMaxW
        else -> WindowManager.LayoutParams.WRAP_CONTENT
      },
      WindowManager.LayoutParams.WRAP_CONTENT,
      type,
      WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
      PixelFormat.TRANSLUCENT,
    ).apply {
      gravity = Gravity.BOTTOM or Gravity.END
      x = safeMarginH
      y = dp(24)
    }
    container.measure(
      View.MeasureSpec.makeMeasureSpec(maxWidthPx, View.MeasureSpec.AT_MOST),
      View.MeasureSpec.makeMeasureSpec(if (isEssay) maxHeightPx + dp(56) else screenH / 2, View.MeasureSpec.AT_MOST),
    )
    if (container.measuredWidth > maxWidthPx) {
      params.width = maxWidthPx
    }

    container.alpha = 0f
    container.scaleX = 0.92f
    container.scaleY = 0.92f
    windowManager.addView(container, params)
    cardView = container

    container.animate()
      .alpha(1f)
      .scaleX(1f)
      .scaleY(1f)
      .setDuration(180L)
      .start()

    if (!loading) {
      val timeoutMs = when {
        questionType == "essay" || (isWritten && isEssay) -> 16000L
        isWritten -> 10000L
        isTf -> 6500L
        isEssay -> 6000L
        isMultiOrLong -> 4500L
        else -> 3500L
      }
      mainHandler.postDelayed(dismissRunnable, timeoutMs)
    }
  }

  fun setTemporaryHidden(hidden: Boolean) {
    cardView?.visibility = if (hidden) View.INVISIBLE else View.VISIBLE
  }

  fun hide() {
    mainHandler.removeCallbacks(dismissRunnable)
    hideImmediate()
  }

  private fun hideImmediate() {
    cardView?.let { v ->
      try { windowManager.removeView(v) } catch (_: Throwable) {}
    }
    cardView = null
  }

  private fun copyToClipboard(text: String): Boolean {
    return try {
      val cm = context.getSystemService(ClipboardManager::class.java) ?: return false
      cm.setPrimaryClip(ClipData.newPlainText("QuizPeek Answer", text))
      true
    } catch (_: Throwable) {
      false
    }
  }
}

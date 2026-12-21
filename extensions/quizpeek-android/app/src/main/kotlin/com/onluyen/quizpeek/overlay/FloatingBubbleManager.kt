package com.onluyen.quizpeek.overlay

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.view.animation.DecelerateInterpolator
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import com.onluyen.quizpeek.data.QuizPeekPrefs
import kotlin.math.abs

class FloatingBubbleManager(
  private val context: Context,
  private val windowManager: WindowManager,
  private val prefs: QuizPeekPrefs,
  private val onCaptureTap: () -> Unit,
  private val onOpenGeminiWeb: () -> Unit,
  private val onOpenMainApp: () -> Unit,
  private val onStopBubble: () -> Unit,
) {
  enum class BubbleState { READY, WORKING, NEEDS_LOGIN, NEEDS_PROJECTION }

  private var bubbleView: FrameLayout? = null
  private var bubbleParams: WindowManager.LayoutParams? = null
  private var statusDot: View? = null
  private var iconText: TextView? = null
  private var menuView: LinearLayout? = null
  private var currentState: BubbleState = BubbleState.READY

  private fun dp(v: Int): Int =
    TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), context.resources.displayMetrics).toInt()

  private fun overlayType(): Int =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
    } else {
      @Suppress("DEPRECATION")
      WindowManager.LayoutParams.TYPE_PHONE
    }

  @SuppressLint("ClickableViewAccessibility")
  fun show() {
    if (bubbleView != null) return

    val sizePx = dp(56)
    val orb = FrameLayout(context).apply {
      background = GradientDrawable(
        GradientDrawable.Orientation.TL_BR,
        intArrayOf(Color.parseColor("#7B61FF"), Color.parseColor("#3D8BFF")),
      ).apply {
        shape = GradientDrawable.OVAL
        setStroke(dp(2), Color.parseColor("#CCFFFFFF"))
      }
      elevation = dp(10).toFloat()
    }

    val glyph = TextView(context).apply {
      text = "✦"
      setTextColor(Color.WHITE)
      setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
      typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
      gravity = Gravity.CENTER
    }
    orb.addView(glyph, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
    iconText = glyph

    val dot = View(context).apply {
      background = GradientDrawable().apply {
        shape = GradientDrawable.OVAL
        setColor(Color.parseColor("#2ECC71"))
        setStroke(dp(2), Color.parseColor("#090D13"))
      }
    }
    orb.addView(
      dot,
      FrameLayout.LayoutParams(dp(14), dp(14)).apply {
        gravity = Gravity.BOTTOM or Gravity.END
        rightMargin = dp(2)
        bottomMargin = dp(2)
      },
    )
    statusDot = dot

    val dm = context.resources.displayMetrics
    val maxStartX = (dm.widthPixels - sizePx).coerceAtLeast(0)
    val startX = if (prefs.bubbleX == Int.MIN_VALUE) (maxStartX - dp(10)).coerceAtLeast(0) else prefs.bubbleX.coerceIn(0, maxStartX)
    val startY = prefs.bubbleY.coerceIn(dp(60), (dm.heightPixels - sizePx - dp(80)).coerceAtLeast(dp(60)))

    val lp = WindowManager.LayoutParams(
      sizePx,
      sizePx,
      overlayType(),
      WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
      PixelFormat.TRANSLUCENT,
    ).apply {
      gravity = Gravity.TOP or Gravity.START
      x = startX
      y = startY
    }

    val touchSlop = ViewConfiguration.get(context).scaledTouchSlop
    var initX = 0
    var initY = 0
    var touchX = 0f
    var touchY = 0f
    var moved = false
    var longPressFired = false
    val longPressRunnable = Runnable {
      longPressFired = true
      toggleQuickMenu()
    }

    orb.setOnTouchListener { v, ev ->
      when (ev.actionMasked) {
        MotionEvent.ACTION_DOWN -> {
          initX = lp.x
          initY = lp.y
          touchX = ev.rawX
          touchY = ev.rawY
          moved = false
          longPressFired = false
          v.animate().scaleX(0.92f).scaleY(0.92f).setDuration(90L).start()
          v.postDelayed(longPressRunnable, ViewConfiguration.getLongPressTimeout().toLong())
          true
        }
        MotionEvent.ACTION_MOVE -> {
          val dx = (ev.rawX - touchX).toInt()
          val dy = (ev.rawY - touchY).toInt()
          if (!moved && (abs(dx) > touchSlop || abs(dy) > touchSlop)) {
            moved = true
            v.removeCallbacks(longPressRunnable)
            dismissQuickMenu()
          }
          if (moved) {
            val screenW = context.resources.displayMetrics.widthPixels
            val screenH = context.resources.displayMetrics.heightPixels
            lp.x = (initX + dx).coerceIn(0, (screenW - sizePx).coerceAtLeast(0))
            lp.y = (initY + dy).coerceIn(dp(24), (screenH - sizePx - dp(24)).coerceAtLeast(dp(24)))
            windowManager.updateViewLayout(v, lp)
          }
          true
        }
        MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
          v.removeCallbacks(longPressRunnable)
          v.animate().scaleX(1f).scaleY(1f).setDuration(110L).start()
          if (moved) {
            snapToNearestEdge(v, lp, sizePx)
          } else if (!longPressFired && ev.actionMasked == MotionEvent.ACTION_UP) {
            if (menuView != null) {
              dismissQuickMenu()
            } else {
              onCaptureTap()
            }
          }
          true
        }
        else -> false
      }
    }

    windowManager.addView(orb, lp)
    bubbleView = orb
    bubbleParams = lp
    setState(currentState)
  }

  private fun snapToNearestEdge(view: View, lp: WindowManager.LayoutParams, sizePx: Int) {
    val screenW = context.resources.displayMetrics.widthPixels
    val margin = dp(10)
    val targetX = if (lp.x + sizePx / 2 < screenW / 2) margin else (screenW - sizePx - margin).coerceAtLeast(0)
    val startX = lp.x
    prefs.bubbleX = targetX
    prefs.bubbleY = lp.y

    ValueAnimator.ofInt(startX, targetX).apply {
      duration = 200L
      interpolator = DecelerateInterpolator()
      addUpdateListener { anim ->
        if (bubbleView != null) {
          lp.x = anim.animatedValue as Int
          try { windowManager.updateViewLayout(view, lp) } catch (_: Throwable) {}
        }
      }
      start()
    }
  }

  fun setState(state: BubbleState) {
    currentState = state
    val dotColor = when (state) {
      BubbleState.READY -> "#2ECC71"
      BubbleState.WORKING -> "#F59E0B"
      BubbleState.NEEDS_LOGIN -> "#EF4444"
      BubbleState.NEEDS_PROJECTION -> "#EF4444"
    }
    (statusDot?.background as? GradientDrawable)?.setColor(Color.parseColor(dotColor))
    iconText?.text = when (state) {
      BubbleState.WORKING -> "…"
      BubbleState.NEEDS_LOGIN -> "!"
      BubbleState.NEEDS_PROJECTION -> "!"
      BubbleState.READY -> "✦"
    }
  }

  fun setTemporaryHidden(hidden: Boolean) {
    bubbleView?.visibility = if (hidden) View.INVISIBLE else View.VISIBLE
    menuView?.visibility = if (hidden) View.INVISIBLE else View.VISIBLE
  }

  private fun toggleQuickMenu() {
    if (menuView != null) {
      dismissQuickMenu()
      return
    }
    val lpBubble = bubbleParams ?: return
    val isRight = lpBubble.x > context.resources.displayMetrics.widthPixels / 2

    val card = LinearLayout(context).apply {
      orientation = LinearLayout.VERTICAL
      setPadding(dp(12), dp(10), dp(12), dp(10))
      elevation = dp(12).toFloat()
      background = GradientDrawable().apply {
        shape = GradientDrawable.RECTANGLE
        cornerRadius = dp(14).toFloat()
        setColor(Color.parseColor("#F5121824"))
        setStroke(dp(1), Color.parseColor("#2AFFFFFF"))
      }
    }

    fun addTitle(txt: String) {
      card.addView(
        TextView(context).apply {
          text = txt
          setTextColor(Color.parseColor("#94A3B8"))
          setTextSize(TypedValue.COMPLEX_UNIT_SP, 10.5f)
          typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
          setPadding(0, dp(4), 0, dp(4))
        },
      )
    }

    fun addActionBtn(label: String, active: Boolean = false, onClick: () -> Unit) {
      card.addView(
        TextView(context).apply {
          text = label
          setTextColor(Color.parseColor(if (active) "#FFFFFF" else "#E2E8F0"))
          setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f)
          typeface = Typeface.create(Typeface.DEFAULT, if (active) Typeface.BOLD else Typeface.NORMAL)
          setPadding(dp(10), dp(7), dp(10), dp(7))
          background = GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = dp(9).toFloat()
            setColor(Color.parseColor(if (active) "#6857F5" else "#1E293B"))
          }
          setOnClickListener {
            onClick()
            dismissQuickMenu()
          }
        },
        LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
          bottomMargin = dp(5)
        },
      )
    }

    addTitle("CHẾ ĐỘ GIẢI")
    addActionBtn("⚡ Nhanh (tức thì)", prefs.answerMode == "fast") { prefs.answerMode = "fast" }
    addActionBtn("🎯 Chính xác (kỹ hơn)", prefs.answerMode == "accurate") { prefs.answerMode = "accurate" }

    addTitle("LOẠI CÂU HỎI")
    addActionBtn("✨ Tự động", prefs.questionType == "auto") { prefs.questionType = "auto" }
    addActionBtn("🔘 Trắc nghiệm / Đúng-Sai", prefs.questionType == "mcq") { prefs.questionType = "mcq" }
    addActionBtn("✏️ Điền ngắn", prefs.questionType == "fill") { prefs.questionType = "fill" }
    addActionBtn("📝 Tự luận (tự copy)", prefs.questionType == "essay") { prefs.questionType = "essay" }

    addTitle("TIỆN ÍCH")
    addActionBtn("🌐 Mở Gemini Web") { onOpenGeminiWeb() }
    addActionBtn("📱 Mở ứng dụng") { onOpenMainApp() }
    addActionBtn("✕ Tắt bong bóng") { onStopBubble() }

    val menuLp = WindowManager.LayoutParams(
      dp(210),
      WindowManager.LayoutParams.WRAP_CONTENT,
      overlayType(),
      WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
      PixelFormat.TRANSLUCENT,
    ).apply {
      gravity = Gravity.TOP or Gravity.START
      x = if (isRight) (lpBubble.x - dp(218)).coerceAtLeast(dp(10)) else lpBubble.x + dp(64)
      y = lpBubble.y.coerceIn(dp(40), (context.resources.displayMetrics.heightPixels - dp(380)).coerceAtLeast(dp(40)))
    }

    windowManager.addView(card, menuLp)
    menuView = card
  }

  fun dismissQuickMenu() {
    menuView?.let { v ->
      try { windowManager.removeView(v) } catch (_: Throwable) {}
    }
    menuView = null
  }

  fun hide() {
    dismissQuickMenu()
    bubbleView?.let { v ->
      try { windowManager.removeView(v) } catch (_: Throwable) {}
    }
    bubbleView = null
    bubbleParams = null
  }
}

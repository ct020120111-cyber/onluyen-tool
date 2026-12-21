package com.onluyen.quizpeek.service

import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.view.WindowManager
import com.onluyen.quizpeek.MainActivity
import com.onluyen.quizpeek.R
import com.onluyen.quizpeek.data.QuizPeekPrefs
import com.onluyen.quizpeek.engine.HiddenGeminiWebEngine
import com.onluyen.quizpeek.engine.ScreenCaptureEngine
import com.onluyen.quizpeek.overlay.AnswerOverlayCard
import com.onluyen.quizpeek.overlay.FloatingBubbleManager
import com.onluyen.quizpeek.ui.GeminiLoginActivity
import com.onluyen.quizpeek.ui.RegrantProjectionActivity

class QuizPeekOverlayService : Service() {
  companion object {
    const val ACTION_START = "com.onluyen.quizpeek.ACTION_START"
    const val ACTION_UPDATE_PROJECTION = "com.onluyen.quizpeek.ACTION_UPDATE_PROJECTION"
    const val ACTION_RELOAD_GEMINI = "com.onluyen.quizpeek.ACTION_RELOAD_GEMINI"
    const val ACTION_STOP = "com.onluyen.quizpeek.ACTION_STOP"
    const val EXTRA_RESULT_CODE = "result_code"
    const val EXTRA_RESULT_DATA = "result_data"

    private const val CHANNEL_ID = "quizpeek_overlay_channel"
    private const val NOTIF_ID = 4109

    @Volatile
    var isRunning: Boolean = false
      private set

    @Volatile
    var isStarting: Boolean = false
      private set

    @Volatile
    var lastError: String = ""
      private set

    @Volatile
    var onStateChanged: (() -> Unit)? = null

    fun markStarting() {
      lastError = ""
      isStarting = true
      onStateChanged?.invoke()
    }

    fun clearError() {
      lastError = ""
    }
  }

  private lateinit var prefs: QuizPeekPrefs
  private lateinit var windowManager: WindowManager
  private lateinit var captureEngine: ScreenCaptureEngine
  private lateinit var geminiEngine: HiddenGeminiWebEngine
  private lateinit var answerCard: AnswerOverlayCard
  private lateinit var bubbleManager: FloatingBubbleManager

  private var busySolving = false

  override fun onCreate() {
    super.onCreate()
    isStarting = false
    lastError = ""
    isRunning = true
    prefs = QuizPeekPrefs(this)
    windowManager = getSystemService(WindowManager::class.java)

    ensureNotificationChannel()
    val notif = buildNotification()
    try {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
        startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
      } else {
        startForeground(NOTIF_ID, notif)
      }
    } catch (t: Throwable) {
      isRunning = false
      lastError = "Không khởi động được dịch vụ nền: ${t.javaClass.simpleName}: ${t.message ?: ""}"
      onStateChanged?.invoke()
      stopSelf()
      return
    }

    answerCard = AnswerOverlayCard(this, windowManager)

    captureEngine = ScreenCaptureEngine(this) {
      if (::bubbleManager.isInitialized) {
        bubbleManager.setState(FloatingBubbleManager.BubbleState.NEEDS_PROJECTION)
      }
    }

    geminiEngine = HiddenGeminiWebEngine(this, windowManager) { session ->
      prefs.geminiLoggedIn = session.loggedIn
      if (session.email.isNotBlank()) prefs.geminiEmail = session.email
      if (::bubbleManager.isInitialized) {
        updateBubbleReadyState()
      }
    }
    try {
      geminiEngine.ensureStarted()
    } catch (t: Throwable) {
      // Do not kill the floating bubble just because hidden Gemini WebView overlay failed to attach.
      lastError = "Gemini Web ẩn lỗi khởi tạo: ${t.message ?: t.javaClass.simpleName}"
    }

    bubbleManager = FloatingBubbleManager(
      context = this,
      windowManager = windowManager,
      prefs = prefs,
      onCaptureTap = { handleBubbleTap() },
      onOpenGeminiWeb = { openGeminiLogin() },
      onOpenMainApp = { openMainApp() },
      onStopBubble = { stopSelf() },
    )
    try {
      bubbleManager.show()
      updateBubbleReadyState()
      onStateChanged?.invoke()
    } catch (t: Throwable) {
      isRunning = false
      lastError = "Không hiện được bong bóng nổi: ${t.message ?: t.javaClass.simpleName}. Hãy kiểm tra quyền 'Hiển thị trên ứng dụng khác'."
      onStateChanged?.invoke()
      stopSelf()
    }
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    if (!isRunning || !::bubbleManager.isInitialized || !::captureEngine.isInitialized) {
      return START_NOT_STICKY
    }
    when (intent?.action) {
      ACTION_STOP -> {
        stopSelf()
        return START_NOT_STICKY
      }
      ACTION_RELOAD_GEMINI -> {
        if (::geminiEngine.isInitialized) {
          geminiEngine.reloadSession()
        }
      }
      ACTION_START, ACTION_UPDATE_PROJECTION -> {
        val code = intent.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED)
        val data: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
          intent.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
        } else {
          @Suppress("DEPRECATION")
          intent.getParcelableExtra(EXTRA_RESULT_DATA)
        }
        if (code == Activity.RESULT_OK && data != null) {
          val ok = try {
            captureEngine.startProjection(code, data)
          } catch (t: Throwable) {
            lastError = "Không kích hoạt được chụp màn hình: ${t.message ?: t.javaClass.simpleName}"
            false
          }
          if (!ok && lastError.isBlank()) {
            lastError = "Không thể khởi tạo MediaProjection. Hãy bấm bật lại."
          }
          updateBubbleReadyState()
          onStateChanged?.invoke()
        }
      }
    }
    return START_STICKY
  }

  private fun updateBubbleReadyState() {
    val state = when {
      busySolving -> FloatingBubbleManager.BubbleState.WORKING
      !captureEngine.isReady -> FloatingBubbleManager.BubbleState.NEEDS_PROJECTION
      else -> FloatingBubbleManager.BubbleState.READY
    }
    bubbleManager.setState(state)
  }

  private fun handleBubbleTap() {
    if (busySolving) return
    if (!captureEngine.isReady) {
      answerCard.showError("Chưa cấp quyền chụp màn hình — đang mở hộp thoại cấp quyền...", prefs.lang)
      startActivity(
        Intent(this, RegrantProjectionActivity::class.java).apply {
          addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        },
      )
      return
    }

    busySolving = true
    updateBubbleReadyState()
    bubbleManager.setTemporaryHidden(true)
    answerCard.setTemporaryHidden(true)

    captureEngine.captureJpeg(
      delayMs = 150L,
      onCaptured = { dataUrl, jpegBytes ->
        bubbleManager.setTemporaryHidden(false)
        answerCard.showLoading(prefs.lang)
        geminiEngine.solve(
          dataUrl = dataUrl,
          jpegBytes = jpegBytes,
          mode = prefs.answerMode,
          questionType = prefs.questionType,
          lang = prefs.lang,
          newChat = prefs.newChatOnSolve,
        ) { res ->
          busySolving = false
          updateBubbleReadyState()
          if (res.ok) {
            prefs.lastAnswer = res.answer
            prefs.lastQuestionType = res.questionType
            prefs.lastQuestionLabel = res.questionLabel
            answerCard.showAnswer(
              text = res.answer,
              loading = false,
              questionType = res.questionType,
              lang = prefs.lang,
              autoCopy = res.autoCopy,
              questionLabel = res.questionLabel,
            )
          } else {
            if (res.needsLogin) {
              prefs.geminiLoggedIn = false
              bubbleManager.setState(FloatingBubbleManager.BubbleState.NEEDS_LOGIN)
              answerCard.showError(
                res.error.ifBlank { "Chưa đăng nhập Gemini Web — chạm vào khung này để đăng nhập" },
                prefs.lang,
                onClickAction = { openGeminiLogin() },
              )
            } else {
              answerCard.showError(
                res.error.ifBlank { "Không nhận được đáp án từ Gemini Web" },
                prefs.lang,
              )
            }
          }
        }
      },
      onError = { errMsg ->
        busySolving = false
        bubbleManager.setTemporaryHidden(false)
        updateBubbleReadyState()
        answerCard.showError(errMsg, prefs.lang)
      },
    )
  }

  private fun openGeminiLogin() {
    startActivity(
      Intent(this, GeminiLoginActivity::class.java).apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      },
    )
  }

  private fun openMainApp() {
    startActivity(
      Intent(this, MainActivity::class.java).apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
      },
    )
  }

  private fun ensureNotificationChannel() {
    val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (nm.getNotificationChannel(CHANNEL_ID) == null) {
      val ch = NotificationChannel(
        CHANNEL_ID,
        "Bong bóng QuizPeek Gemini",
        NotificationManager.IMPORTANCE_LOW,
      ).apply {
        description = "Giữ bong bóng chụp màn hình và Gemini Web ẩn hoạt động."
      }
      nm.createNotificationChannel(ch)
    }
  }

  private fun buildNotification(): Notification {
    val openIntent = PendingIntent.getActivity(
      this,
      1,
      Intent(this, MainActivity::class.java),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
    val stopIntent = PendingIntent.getService(
      this,
      2,
      Intent(this, QuizPeekOverlayService::class.java).setAction(ACTION_STOP),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
    return Notification.Builder(this, CHANNEL_ID)
      .setContentTitle("QuizPeek Gemini đang bật")
      .setContentText("Chạm bong bóng để chụp câu hỏi và xem đáp án")
      .setSmallIcon(R.mipmap.ic_launcher)
      .setContentIntent(openIntent)
      .addAction(Notification.Action.Builder(null, "Tắt bong bóng", stopIntent).build())
      .setOngoing(true)
      .build()
  }

  override fun onDestroy() {
    isRunning = false
    isStarting = false
    if (::answerCard.isInitialized) try { answerCard.hide() } catch (_: Throwable) {}
    if (::bubbleManager.isInitialized) try { bubbleManager.hide() } catch (_: Throwable) {}
    if (::geminiEngine.isInitialized) try { geminiEngine.destroy() } catch (_: Throwable) {}
    if (::captureEngine.isInitialized) try { captureEngine.stop() } catch (_: Throwable) {}
    onStateChanged?.invoke()
    super.onDestroy()
  }

  override fun onBind(intent: Intent?): IBinder? = null
}

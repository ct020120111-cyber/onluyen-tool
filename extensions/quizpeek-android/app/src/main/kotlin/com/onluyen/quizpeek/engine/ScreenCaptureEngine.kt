package com.onluyen.quizpeek.engine

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.util.Base64
import android.view.WindowManager
import java.io.ByteArrayOutputStream
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

class ScreenCaptureEngine(
  private val context: Context,
  private val onProjectionStopped: () -> Unit,
) {
  companion object {
    private const val MAX_DIMENSION = 1366
    private const val JPEG_QUALITY = 82
  }

  private val mainHandler = Handler(Looper.getMainLooper())
  private var captureThread: HandlerThread? = null
  private var captureHandler: Handler? = null

  private var mediaProjection: MediaProjection? = null
  private var virtualDisplay: VirtualDisplay? = null
  private var imageReader: ImageReader? = null

  private var screenWidth = 1080
  private var screenHeight = 1920
  private var densityDpi = 420

  val isReady: Boolean
    get() = mediaProjection != null && virtualDisplay != null && imageReader != null

  fun startProjection(resultCode: Int, data: Intent): Boolean {
    stop()
    val mgr = context.getSystemService(MediaProjectionManager::class.java) ?: return false
    val proj = try {
      mgr.getMediaProjection(resultCode, data)
    } catch (_: SecurityException) {
      null
    } ?: return false

    computeMetrics()

    val thread = HandlerThread("quizpeek-capture").apply { start() }
    val bgHandler = Handler(thread.looper)
    captureThread = thread
    captureHandler = bgHandler

    proj.registerCallback(
      object : MediaProjection.Callback() {
        override fun onStop() {
          mainHandler.post {
            stop()
            onProjectionStopped()
          }
        }
      },
      mainHandler,
    )

    val reader = ImageReader.newInstance(screenWidth, screenHeight, PixelFormat.RGBA_8888, 2)
    val display = proj.createVirtualDisplay(
      "QuizPeekCapture",
      screenWidth,
      screenHeight,
      densityDpi,
      DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
      reader.surface,
      null,
      bgHandler,
    )

    mediaProjection = proj
    imageReader = reader
    virtualDisplay = display
    return true
  }

  fun captureJpeg(
    delayMs: Long = 160L,
    onCaptured: (dataUrl: String, jpegBytes: ByteArray) -> Unit,
    onError: (String) -> Unit,
  ) {
    val handler = captureHandler
    val reader = imageReader
    if (handler == null || reader == null || !isReady) {
      onError("Chưa có quyền chụp màn hình. Chạm để cấp lại.")
      return
    }

    handler.postDelayed({
      try {
        var img = reader.acquireLatestImage()
        if (img == null) {
          Thread.sleep(110)
          img = reader.acquireLatestImage()
        }
        if (img == null) {
          mainHandler.post { onError("Không lấy được khung hình màn hình. Hãy thử bấm lại.") }
          return@postDelayed
        }

        val bitmap: Bitmap = img.use { image ->
          val plane = image.planes[0]
          val buffer = plane.buffer
          val pixelStride = plane.pixelStride
          val rowStride = plane.rowStride
          val rowPadding = rowStride - pixelStride * screenWidth
          val fullBitmap = Bitmap.createBitmap(
            screenWidth + rowPadding / pixelStride,
            screenHeight,
            Bitmap.Config.ARGB_8888,
          )
          fullBitmap.copyPixelsFromBuffer(buffer)
          if (rowPadding == 0) {
            fullBitmap
          } else {
            Bitmap.createBitmap(fullBitmap, 0, 0, screenWidth, screenHeight).also {
              fullBitmap.recycle()
            }
          }
        }

        val scaled = scaleDownIfNeeded(bitmap)
        if (scaled !== bitmap) bitmap.recycle()

        val out = ByteArrayOutputStream()
        scaled.compress(Bitmap.CompressFormat.JPEG, JPEG_QUALITY, out)
        scaled.recycle()

        val jpegBytes = out.toByteArray()
        val b64 = Base64.encodeToString(jpegBytes, Base64.NO_WRAP)
        val dataUrl = "data:image/jpeg;base64,$b64"
        mainHandler.post { onCaptured(dataUrl, jpegBytes) }
      } catch (t: Throwable) {
        mainHandler.post { onError("Lỗi chụp màn hình: ${t.message ?: "unknown"}") }
      }
    }, delayMs)
  }

  private fun scaleDownIfNeeded(src: Bitmap): Bitmap {
    val w = src.width
    val h = src.height
    val maxSide = max(w, h)
    if (maxSide <= MAX_DIMENSION) return src
    val ratio = min(1f, MAX_DIMENSION.toFloat() / maxSide.toFloat())
    val nw = max(1, (w * ratio).roundToInt())
    val nh = max(1, (h * ratio).roundToInt())
    return Bitmap.createScaledBitmap(src, nw, nh, true)
  }

  private fun computeMetrics() {
    val wm = context.getSystemService(WindowManager::class.java)
    densityDpi = context.resources.configuration.densityDpi.coerceAtLeast(160)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && wm != null) {
      val b = wm.maximumWindowMetrics.bounds
      screenWidth = b.width().coerceAtLeast(360)
      screenHeight = b.height().coerceAtLeast(640)
    } else {
      val dm = context.resources.displayMetrics
      screenWidth = dm.widthPixels.coerceAtLeast(360)
      screenHeight = dm.heightPixels.coerceAtLeast(640)
    }
  }

  fun stop() {
    try { virtualDisplay?.release() } catch (_: Throwable) {}
    virtualDisplay = null
    try { imageReader?.close() } catch (_: Throwable) {}
    imageReader = null
    try { mediaProjection?.stop() } catch (_: Throwable) {}
    mediaProjection = null
    try { captureThread?.quitSafely() } catch (_: Throwable) {}
    captureThread = null
    captureHandler = null
  }
}

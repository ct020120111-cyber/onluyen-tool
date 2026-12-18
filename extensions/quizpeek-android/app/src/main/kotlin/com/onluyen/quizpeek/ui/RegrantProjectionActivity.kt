package com.onluyen.quizpeek.ui

import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.onluyen.quizpeek.service.QuizPeekOverlayService

class RegrantProjectionActivity : ComponentActivity() {
  private val projLauncher = registerForActivityResult(
    ActivityResultContracts.StartActivityForResult(),
  ) { result ->
    if (result.resultCode == Activity.RESULT_OK && result.data != null) {
      val svcIntent = Intent(this, QuizPeekOverlayService::class.java).apply {
        action = QuizPeekOverlayService.ACTION_UPDATE_PROJECTION
        putExtra(QuizPeekOverlayService.EXTRA_RESULT_CODE, result.resultCode)
        putExtra(QuizPeekOverlayService.EXTRA_RESULT_DATA, result.data)
      }
      ContextCompat.startForegroundService(this, svcIntent)
    }
    finish()
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    val mgr = getSystemService(MediaProjectionManager::class.java)
    if (mgr != null) {
      projLauncher.launch(mgr.createScreenCaptureIntent())
    } else {
      finish()
    }
  }
}

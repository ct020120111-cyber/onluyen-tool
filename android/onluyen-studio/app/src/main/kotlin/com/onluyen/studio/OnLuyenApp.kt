package com.onluyen.studio

import android.app.Application
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

class OnLuyenApp : Application() {
  override fun onCreate() {
    super.onCreate()
    try {
      if (!Python.isStarted()) {
        Python.start(AndroidPlatform(this))
      }
    } catch (t: Throwable) {
      Log.e("OnLuyenApp", "Deferred Python startup failed in Application.onCreate", t)
    }
  }
}

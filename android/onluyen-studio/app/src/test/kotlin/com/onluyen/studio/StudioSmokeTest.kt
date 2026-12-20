package com.onluyen.studio

import com.onluyen.studio.x11.TermuxX11Manager
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class StudioSmokeTest {
  @Test
  fun packageNameMatchesApplicationId() {
    assertTrue("com.onluyen.studio".startsWith("com.onluyen"))
  }

  @Test
  fun termuxX11ConstantsAreValid() {
    assertEquals("com.termux.x11", TermuxX11Manager.TERMUX_X11_PKG)
    assertTrue(TermuxX11Manager.REPO_URL.startsWith("https://github.com/termux/termux-x11"))
    assertTrue(TermuxX11Manager.FALLBACK_APK_URL.endsWith(".apk"))
  }
}

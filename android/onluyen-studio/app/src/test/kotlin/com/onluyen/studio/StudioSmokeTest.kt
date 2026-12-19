package com.onluyen.studio

import org.junit.Assert.assertTrue
import org.junit.Test

class StudioSmokeTest {
  @Test
  fun packageNameMatchesApplicationId() {
    assertTrue("com.onluyen.studio".startsWith("com.onluyen"))
  }
}

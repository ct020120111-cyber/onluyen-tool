package com.onluyen.quizpeek

import com.onluyen.quizpeek.data.AnswerFormatters
import com.onluyen.quizpeek.data.SolveResult
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class QuizParserTest {
  @Test
  fun parseTrueFalseGridItems() {
    val parsed = AnswerFormatters.parseTrueFalseItems("a) Đ b) S c) Đ d) S")
    assertNotNull(parsed)
    assertEquals(4, parsed?.size)
    assertEquals("a", parsed?.get(0)?.key)
    assertEquals("Đ", parsed?.get(0)?.value)
    assertEquals("d", parsed?.get(3)?.key)
    assertEquals("S", parsed?.get(3)?.value)
  }

  @Test
  fun ignoresSingleChoiceMcq() {
    assertNull(AnswerFormatters.parseTrueFalseItems("C"))
  }

  @Test
  fun decodesSolveResultJson() {
    val res = SolveResult.fromJson(
      """{"ok":true,"answer":"a) Đ b) S c) Đ d) S","questionType":"tf","questionLabel":"Câu 4","autoCopy":false}"""
    )
    assertTrue(res.ok)
    assertEquals("tf", res.questionType)
    assertEquals("Câu 4", res.questionLabel)
  }
}

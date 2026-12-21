package com.onluyen.studio.x11

import android.graphics.Bitmap
import android.net.LocalSocket
import android.net.LocalSocketAddress
import android.util.Log
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.max
import kotlin.math.min

/**
 * Pure-Kotlin X11 wire-protocol client that displays live Android WebView frames inside
 * Termux:X11 (`DISPLAY=:0`, socket `.X11-unix/X0`) and forwards touch taps back to the WebView.
 *
 * Requires NO Termux app, NO native X11 browser binary, and NO root.
 */
object X11FrameMirror {
  private const val TAG = "X11FrameMirror"
  private const val EVENT_BUTTON_PRESS = 4

  private val running = AtomicBoolean(false)
  private val writeLock = Any()

  @Volatile private var workerThread: Thread? = null
  @Volatile private var socket: LocalSocket? = null
  @Volatile private var outStream: BufferedOutputStream? = null
  @Volatile private var screenW: Int = 1280
  @Volatile private var screenH: Int = 800
  @Volatile private var rootDepth: Int = 24
  @Volatile private var maxReqBytes: Int = 65535 * 4
  @Volatile private var wid: Int = 0
  @Volatile private var gcid: Int = 0
  @Volatile private var lastDstX: Int = 0
  @Volatile private var lastDstY: Int = 0
  @Volatile private var lastScaledW: Int = 1
  @Volatile private var lastScaledH: Int = 1
  @Volatile private var lastSrcW: Int = 1280
  @Volatile private var lastSrcH: Int = 800
  @Volatile private var lastError: String = ""
  @Volatile private var connected: Boolean = false
  @Volatile private var framesSent: Int = 0

  fun isConnected(): Boolean = connected
  fun getLastError(): String = lastError
  fun getFramesSent(): Int = framesSent

  fun start(
    socketFile: File,
    frameProvider: () -> Bitmap?,
    onTap: (x: Float, y: Float) -> Unit,
  ) {
    if (running.get() && connected) return
    stop()
    running.set(true)
    workerThread = Thread({
      var backoffMs = 400L
      while (running.get()) {
        if (!socketFile.exists()) {
          connected = false
          lastError = "Waiting for X0 socket"
          try { Thread.sleep(400L) } catch (_: InterruptedException) { break }
          continue
        }
        try {
          runSession(socketFile, frameProvider, onTap)
          backoffMs = 400L
        } catch (t: Throwable) {
          connected = false
          lastError = "${t.javaClass.simpleName}: ${t.message ?: ""}"
          Log.w(TAG, "X11 mirror session ended: $lastError")
          closeSocket()
          if (running.get()) {
            try { Thread.sleep(backoffMs) } catch (_: InterruptedException) { break }
            backoffMs = min(3000L, backoffMs * 2)
          }
        }
      }
      connected = false
      closeSocket()
    }, "x11-frame-mirror").apply {
      isDaemon = true
      start()
    }
  }

  fun stop() {
    running.set(false)
    connected = false
    closeSocket()
    workerThread?.interrupt()
    workerThread = null
  }

  private fun closeSocket() {
    try { outStream?.close() } catch (_: Throwable) {}
    try { socket?.close() } catch (_: Throwable) {}
    outStream = null
    socket = null
  }

  private fun readExact(input: BufferedInputStream, buf: ByteArray, offset: Int = 0, len: Int = buf.size) {
    var pos = 0
    while (pos < len) {
      val n = input.read(buf, offset + pos, len - pos)
      if (n < 0) throw IllegalStateException("X11 socket EOF")
      pos += n
    }
  }

  private fun pad4(n: Int): Int = (n + 3) and -4

  private fun runSession(
    socketFile: File,
    frameProvider: () -> Bitmap?,
    onTap: (x: Float, y: Float) -> Unit,
  ) {
    val sock = LocalSocket()
    sock.connect(LocalSocketAddress(socketFile.absolutePath, LocalSocketAddress.Namespace.FILESYSTEM))
    sock.soTimeout = 0
    socket = sock
    val input = BufferedInputStream(sock.getInputStream(), 16 * 1024)
    val output = BufferedOutputStream(sock.getOutputStream(), 128 * 1024)
    outStream = output

    // 1. X11 Connection Setup (little-endian, v11.0, no auth)
    val setupReq = ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN)
    setupReq.put('l'.code.toByte())
    setupReq.put(0.toByte())
    setupReq.putShort(11.toShort())
    setupReq.putShort(0.toShort())
    setupReq.putShort(0.toShort())
    setupReq.putShort(0.toShort())
    setupReq.putShort(0.toShort())
    output.write(setupReq.array())
    output.flush()

    val hdr = ByteArray(8)
    readExact(input, hdr)
    val status = hdr[0].toInt() and 0xFF
    val hdrBuf = ByteBuffer.wrap(hdr).order(ByteOrder.LITTLE_ENDIAN)
    val extraWords = hdrBuf.getShort(6).toInt() and 0xFFFF
    val body = ByteArray(extraWords * 4)
    if (body.isNotEmpty()) readExact(input, body)
    if (status != 1) {
      throw IllegalStateException("X11 setup rejected (status=$status)")
    }

    val bb = ByteBuffer.wrap(body).order(ByteOrder.LITTLE_ENDIAN)
    val resIdBase = bb.getInt(4)
    val vendorLen = bb.getShort(16).toInt() and 0xFFFF
    val maxReqLen = bb.getShort(18).toInt() and 0xFFFF
    val numFormats = bb.get(21).toInt() and 0xFF
    maxReqBytes = min(maxReqLen * 4, 262_140).coerceAtLeast(4096)

    var off = 32 + pad4(vendorLen) + numFormats * 8
    val rootWin = bb.getInt(off)
    screenW = (bb.getShort(off + 20).toInt() and 0xFFFF).coerceIn(320, 2560)
    screenH = (bb.getShort(off + 22).toInt() and 0xFFFF).coerceIn(320, 2560)
    val rootVisual = bb.getInt(off + 32)
    rootDepth = bb.get(off + 38).toInt() and 0xFF

    wid = resIdBase or 1
    gcid = resIdBase or 2

    // 2. CreateWindow (fullscreen on root, dark background, listen for ButtonPress)
    val createWin = ByteBuffer.allocate(40).order(ByteOrder.LITTLE_ENDIAN)
    createWin.put(1.toByte()) // opcode: CreateWindow
    createWin.put(rootDepth.toByte()) // depth
    createWin.putShort(10.toShort()) // length = 40 / 4
    createWin.putInt(wid)
    createWin.putInt(rootWin)
    createWin.putShort(0.toShort())
    createWin.putShort(0.toShort())
    createWin.putShort(screenW.toShort())
    createWin.putShort(screenH.toShort())
    createWin.putShort(0.toShort())
    createWin.putShort(1.toShort()) // InputOutput
    createWin.putInt(rootVisual)
    createWin.putInt(0x00000002 or 0x00000800) // CWBackPixel | CWEventMask
    createWin.putInt(0x00090D13) // Dark studio background
    createWin.putInt(0x00000004 or 0x00008000) // ButtonPress | Exposure

    // 3. CreateGC
    val createGc = ByteBuffer.allocate(16).order(ByteOrder.LITTLE_ENDIAN)
    createGc.put(55.toByte())
    createGc.put(0.toByte())
    createGc.putShort(4.toShort())
    createGc.putInt(gcid)
    createGc.putInt(wid)
    createGc.putInt(0)

    // 4. MapWindow
    val mapWin = ByteBuffer.allocate(8).order(ByteOrder.LITTLE_ENDIAN)
    mapWin.put(8.toByte())
    mapWin.put(0.toByte())
    mapWin.putShort(2.toShort())
    mapWin.putInt(wid)

    synchronized(writeLock) {
      output.write(createWin.array())
      output.write(createGc.array())
      output.write(mapWin.array())
      output.flush()
    }

    connected = true
    lastError = ""
    framesSent = 0
    Log.i(TAG, "Connected to Termux:X11 ${screenW}x${screenH} depth=$rootDepth maxReq=$maxReqBytes")

    // Reader thread: forward X11 ButtonPress taps back to the WebView
    val reader = Thread({
      val ev = ByteArray(32)
      while (running.get() && connected) {
        try {
          readExact(input, ev)
          val code = ev[0].toInt() and 0x7F
          if (code == EVENT_BUTTON_PRESS) {
            val evBuf = ByteBuffer.wrap(ev).order(ByteOrder.LITTLE_ENDIAN)
            val ex = evBuf.getShort(24).toInt()
            val ey = evBuf.getShort(26).toInt()
            val relX = (ex - lastDstX).toFloat() / max(1, lastScaledW).toFloat()
            val relY = (ey - lastDstY).toFloat() / max(1, lastScaledH).toFloat()
            if (relX in 0f..1f && relY in 0f..1f) {
              onTap(relX * lastSrcW, relY * lastSrcH)
            }
          }
        } catch (_: Throwable) {
          break
        }
      }
    }, "x11-event-reader").apply {
      isDaemon = true
      start()
    }

    try {
      while (running.get() && connected) {
        val rawBmp = frameProvider()
        if (rawBmp != null && !rawBmp.isRecycled && rawBmp.width > 0 && rawBmp.height > 0) {
          try {
            pushBitmap(output, rawBmp)
            framesSent++
          } finally {
            rawBmp.recycle()
          }
        }
        Thread.sleep(650L)
      }
    } finally {
      connected = false
      reader.interrupt()
    }
  }

  private fun pushBitmap(output: BufferedOutputStream, src: Bitmap) {
    lastSrcW = src.width
    lastSrcH = src.height
    val scale = min(
      screenW.toFloat() / src.width.toFloat(),
      screenH.toFloat() / src.height.toFloat(),
    ).coerceAtLeast(0.05f)
    val dstW = max(1, (src.width * scale).toInt()).coerceAtMost(screenW)
    val dstH = max(1, (src.height * scale).toInt()).coerceAtMost(screenH)
    val dstX = ((screenW - dstW) / 2).coerceAtLeast(0)
    val dstY = ((screenH - dstH) / 2).coerceAtLeast(0)
    lastDstX = dstX
    lastDstY = dstY
    lastScaledW = dstW
    lastScaledH = dstH

    val scaled = if (dstW == src.width && dstH == src.height) {
      src
    } else {
      Bitmap.createScaledBitmap(src, dstW, dstH, true)
    }
    try {
      val pixels = IntArray(dstW * dstH)
      scaled.getPixels(pixels, 0, dstW, 0, 0, dstW, dstH)
      val rowBytes = dstW * 4
      val maxDataBytes = (maxReqBytes - 24).coerceAtLeast(rowBytes)
      val stripMaxH = max(1, maxDataBytes / rowBytes)
      val header = ByteBuffer.allocate(24).order(ByteOrder.LITTLE_ENDIAN)

      var y = 0
      synchronized(writeLock) {
        while (y < dstH) {
          val h = min(stripMaxH, dstH - y)
          val dataBytes = h * rowBytes
          val stripBuf = ByteBuffer.allocate(dataBytes).order(ByteOrder.LITTLE_ENDIAN)
          stripBuf.asIntBuffer().put(pixels, y * dstW, dstW * h)

          header.clear()
          header.put(72.toByte()) // PutImage
          header.put(2.toByte()) // ZPixmap
          header.putShort(((24 + dataBytes) / 4).toShort())
          header.putInt(wid)
          header.putInt(gcid)
          header.putShort(dstW.toShort())
          header.putShort(h.toShort())
          header.putShort(dstX.toShort())
          header.putShort((dstY + y).toShort())
          header.put(0.toByte()) // leftPad
          header.put(rootDepth.toByte())
          header.putShort(0.toShort())

          output.write(header.array())
          output.write(stripBuf.array())
          y += h
        }
        output.flush()
      }
    } finally {
      if (scaled !== src && !scaled.isRecycled) {
        scaled.recycle()
      }
    }
  }
}

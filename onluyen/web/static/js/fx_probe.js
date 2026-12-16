/* Synchronous Adaptive GPU & Performance Probe (<head>, runs before first paint) */
(function () {
  window._uxTransitionUntil = 0;
  window.markUiTransition = function (ms) {
    var dur = typeof ms === 'number' ? ms : 420;
    window._uxTransitionUntil = Math.max(window._uxTransitionUntil || 0, performance.now() + dur);
  };

  function readFxPref() {
    try {
      var v = localStorage.getItem('onluyen.dashboard.fx_mode');
      return v === 'auto' || v === 'full' || v === 'lite' || v === 'off' ? v : 'auto';
    } catch (_) {
      return 'auto';
    }
  }

  var gpuInfo = { software: false, renderer: 'unknown' };
  function detectSoftwareGpu() {
    if (window._swGpuCached !== undefined) return window._swGpuCached;
    var sw = false;
    var renderer = '';
    try {
      var c = document.createElement('canvas');
      var gl = c.getContext('webgl') || c.getContext('experimental-webgl');
      if (!gl) {
        sw = true;
        renderer = 'none';
      } else {
        var dbg = gl.getExtension('WEBGL_debug_renderer_info');
        renderer = String(dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER) || '');
        if (/swiftshader|microsoft basic render|llvmpipe|software|warp|subzero|virgl/i.test(renderer)) {
          sw = true;
        }
      }
    } catch (_) {
      sw = true;
      renderer = 'error';
    }
    try {
      var cores = Number(navigator.hardwareConcurrency || 0);
      var mem = Number(navigator.deviceMemory || 0);
      if ((cores && cores <= 2) || (mem && mem <= 2)) sw = true;
    } catch (_) {}
    gpuInfo = { software: sw, renderer: renderer };
    window._swGpuCached = sw;
    return sw;
  }

  window._fxLastFps = null;
  window._fpsProbeLite = false;
  window._fx30 = false;

  window.applyFxMode = function (pref) {
    var mode = pref === 'auto' || pref === 'full' || pref === 'lite' || pref === 'off' ? pref : readFxPref();
    var root = document.documentElement;
    var rm = Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    var lite = false;
    var off = false;
    var fx30 = false;
    if (mode === 'off') {
      lite = true;
      off = true;
    } else if (mode === 'lite') {
      lite = true;
    } else if (mode === 'auto') {
      if (rm) {
        lite = true;
        off = true;
      } else if (detectSoftwareGpu() || window._fpsProbeLite) {
        lite = true;
      }
      if (window._fx30) {
        lite = true;
        fx30 = true;
      }
    }
    root.classList.toggle('lite-fx', lite);
    root.classList.toggle('no-fx', off);
    root.classList.toggle('fx-30', fx30);
    var sel = document.getElementById('fxModeSelect');
    if (sel && sel.value !== mode) sel.value = mode;
    return { mode: mode, lite: lite, off: off, fx30: fx30 };
  };

  window.__fxDebug = function () {
    return {
      mode: readFxPref(),
      lite: document.documentElement.classList.contains('lite-fx'),
      noFx: document.documentElement.classList.contains('no-fx'),
      fx30: document.documentElement.classList.contains('fx-30'),
      softwareGpu: detectSoftwareGpu(),
      renderer: gpuInfo.renderer,
      lastFps: window._fxLastFps,
      concurrency: Number(navigator.hardwareConcurrency || 0),
      reducedMotion: Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches)
    };
  };

  // Run immediately before first paint
  window.applyFxMode();

  // Micro-benchmark + 5s runtime monitor for slow WARP / VM environments
  window.addEventListener('DOMContentLoaded', function () {
    if (readFxPref() !== 'auto') return;
    setTimeout(function () {
      var frames = 0;
      var t0 = 0;
      function sample(now) {
        if (!t0) t0 = now;
        frames += 1;
        var elapsed = now - t0;
        if (elapsed < 650) {
          requestAnimationFrame(sample);
          return;
        }
        var fps = (frames * 1000) / Math.max(1, elapsed);
        window._fxLastFps = Math.round(fps);
        if (fps < 42 && readFxPref() === 'auto') {
          window._fpsProbeLite = true;
          if (fps < 30) window._fx30 = true;
          window.applyFxMode('auto');
        }
      }
      requestAnimationFrame(sample);
    }, 150);

    setTimeout(function () {
      if (readFxPref() !== 'auto') return;
      var frames = 0;
      var t0 = 0;
      function monitor(now) {
        if (!t0) t0 = now;
        frames += 1;
        var elapsed = now - t0;
        if (elapsed < 1200) {
          requestAnimationFrame(monitor);
          return;
        }
        var fps = (frames * 1000) / Math.max(1, elapsed);
        window._fxLastFps = Math.round(fps);
        if (fps < 30 && readFxPref() === 'auto') {
          window._fpsProbeLite = true;
          window._fx30 = true;
          window.applyFxMode('auto');
        }
      }
      requestAnimationFrame(monitor);
    }, 5000);
  });
})();

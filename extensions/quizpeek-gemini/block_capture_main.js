(() => {
  const GUARD_SYM = Symbol.for("__qp_anti_capture_installed");
  if (window[GUARD_SYM]) return;
  try {
    Object.defineProperty(window, GUARD_SYM, { value: true, configurable: false, writable: false });
  } catch {
    window[GUARD_SYM] = true;
  }

  function reportBlocked(apiName) {
    try {
      document.dispatchEvent(
        new CustomEvent("__qp_media_blocked", {
          detail: { api: String(apiName || "unknown"), url: location.href },
        })
      );
    } catch {}
  }

  function deniedError(msg) {
    return new DOMException(msg || "Permission denied by privacy guard", "NotAllowedError");
  }

  function securityError(msg) {
    return new DOMException(msg || "Capture blocked by privacy guard", "SecurityError");
  }

  function lockProp(obj, prop, descriptor) {
    if (!obj) return;
    try {
      Object.defineProperty(obj, prop, descriptor);
    } catch {
      try {
        if ("value" in descriptor) obj[prop] = descriptor.value;
      } catch {}
    }
  }

  // 1. Block navigator.mediaDevices (getDisplayMedia, getUserMedia, enumerateDevices)
  try {
    const blockedGetDisplayMedia = function getDisplayMedia() {
      reportBlocked("getDisplayMedia");
      return Promise.reject(deniedError("Screen sharing and recording are disabled."));
    };
    const blockedGetUserMedia = function getUserMedia() {
      reportBlocked("getUserMedia");
      return Promise.reject(deniedError("Camera and microphone capture are disabled."));
    };
    const blockedEnumerateDevices = function enumerateDevices() {
      reportBlocked("enumerateDevices");
      return Promise.resolve([]);
    };

    if (typeof navigator.mediaDevices === "object" && navigator.mediaDevices !== null) {
      lockProp(navigator.mediaDevices, "getDisplayMedia", {
        value: blockedGetDisplayMedia,
        writable: false,
        configurable: false,
      });
      lockProp(navigator.mediaDevices, "getUserMedia", {
        value: blockedGetUserMedia,
        writable: false,
        configurable: false,
      });
      lockProp(navigator.mediaDevices, "enumerateDevices", {
        value: blockedEnumerateDevices,
        writable: false,
        configurable: false,
      });
    } else {
      const fakeDevices = Object.freeze({
        getDisplayMedia: blockedGetDisplayMedia,
        getUserMedia: blockedGetUserMedia,
        enumerateDevices: blockedEnumerateDevices,
        getSupportedConstraints: () => ({}),
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      });
      lockProp(navigator, "mediaDevices", {
        get: () => fakeDevices,
        configurable: false,
      });
    }

    if (typeof window.MediaDevices === "function" && window.MediaDevices.prototype) {
      lockProp(window.MediaDevices.prototype, "getDisplayMedia", {
        value: blockedGetDisplayMedia,
        writable: false,
        configurable: false,
      });
      lockProp(window.MediaDevices.prototype, "getUserMedia", {
        value: blockedGetUserMedia,
        writable: false,
        configurable: false,
      });
      lockProp(window.MediaDevices.prototype, "enumerateDevices", {
        value: blockedEnumerateDevices,
        writable: false,
        configurable: false,
      });
    }
  } catch {}

  // 2. Block legacy navigator.*GetUserMedia / getDisplayMedia callbacks
  for (const legacyFn of [
    "getUserMedia",
    "webkitGetUserMedia",
    "mozGetUserMedia",
    "msGetUserMedia",
    "getDisplayMedia",
  ]) {
    try {
      lockProp(navigator, legacyFn, {
        value: function (_constraints, _success, onErr) {
          reportBlocked("navigator." + legacyFn);
          if (typeof onErr === "function") {
            try {
              onErr(deniedError("Media capture is disabled."));
            } catch {}
          }
          return Promise.reject(deniedError("Media capture is disabled."));
        },
        writable: false,
        configurable: false,
      });
    } catch {}
  }

  // 3. Report camera / microphone / display-capture as denied via Permissions API
  try {
    if (navigator.permissions && typeof navigator.permissions.query === "function") {
      const origQuery = navigator.permissions.query.bind(navigator.permissions);
      const blockedNames = new Set(["camera", "microphone", "display-capture", "speaker-selection"]);
      lockProp(navigator.permissions, "query", {
        value: function query(desc) {
          const name = String(desc?.name || "").toLowerCase();
          if (blockedNames.has(name)) {
            reportBlocked("permissions.query:" + name);
            return Promise.resolve({
              name,
              state: "denied",
              status: "denied",
              onchange: null,
              addEventListener: () => {},
              removeEventListener: () => {},
              dispatchEvent: () => false,
            });
          }
          return origQuery(desc);
        },
        writable: false,
        configurable: false,
      });
    }
  } catch {}

  // 4. Block MediaRecorder constructor & format probing
  try {
    const BlockedMediaRecorder = function MediaRecorder() {
      reportBlocked("MediaRecorder");
      throw deniedError("MediaRecorder is blocked.");
    };
    BlockedMediaRecorder.isTypeSupported = function isTypeSupported() {
      return false;
    };
    lockProp(window, "MediaRecorder", {
      value: BlockedMediaRecorder,
      writable: false,
      configurable: false,
    });
  } catch {}

  // 5. Block ImageCapture
  try {
    const BlockedImageCapture = function ImageCapture() {
      reportBlocked("ImageCapture");
      throw deniedError("ImageCapture is blocked.");
    };
    lockProp(window, "ImageCapture", {
      value: BlockedImageCapture,
      writable: false,
      configurable: false,
    });
  } catch {}

  // 6. Block Canvas & HTMLMediaElement captureStream()
  try {
    const blockedCanvasCapture = function captureStream() {
      reportBlocked("Canvas.captureStream");
      throw securityError("Canvas captureStream is disabled.");
    };
    if (typeof window.HTMLCanvasElement === "function") {
      lockProp(window.HTMLCanvasElement.prototype, "captureStream", {
        value: blockedCanvasCapture,
        writable: false,
        configurable: false,
      });
      if ("mozCaptureStream" in window.HTMLCanvasElement.prototype) {
        lockProp(window.HTMLCanvasElement.prototype, "mozCaptureStream", {
          value: blockedCanvasCapture,
          writable: false,
          configurable: false,
        });
      }
    }
    const blockedMediaCapture = function captureStream() {
      reportBlocked("MediaElement.captureStream");
      throw securityError("MediaElement captureStream is disabled.");
    };
    if (typeof window.HTMLMediaElement === "function") {
      lockProp(window.HTMLMediaElement.prototype, "captureStream", {
        value: blockedMediaCapture,
        writable: false,
        configurable: false,
      });
      if ("mozCaptureStream" in window.HTMLMediaElement.prototype) {
        lockProp(window.HTMLMediaElement.prototype, "mozCaptureStream", {
          value: blockedMediaCapture,
          writable: false,
          configurable: false,
        });
      }
    }
  } catch {}

  // 7. Block WebRTC PeerConnection & ICE gathering (blocks live video/screen proctoring)
  for (const rtcName of ["RTCPeerConnection", "webkitRTCPeerConnection", "mozRTCPeerConnection"]) {
    try {
      const BlockedRTC = function RTCPeerConnection() {
        reportBlocked(rtcName);
        throw deniedError("WebRTC is disabled.");
      };
      BlockedRTC.generateCertificate = function generateCertificate() {
        reportBlocked(rtcName + ".generateCertificate");
        return Promise.reject(deniedError("WebRTC is disabled."));
      };
      lockProp(window, rtcName, {
        value: BlockedRTC,
        writable: false,
        configurable: false,
      });
    } catch {}
  }

  for (const iceName of ["RTCIceGatherer", "webkitRTCIceGatherer"]) {
    if (iceName in window) {
      try {
        lockProp(window, iceName, {
          value: function () {
            reportBlocked(iceName);
            throw deniedError("WebRTC is disabled.");
          },
          writable: false,
          configurable: false,
        });
      } catch {}
    }
  }
})();

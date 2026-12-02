/* Frame-sequence player used for the mock camera feed.
   It exposes the same small surface the real player will need: show(frame),
   preload(), and the current source. */

(function (global) {
  "use strict";

  function pad(n) {
    return ("000" + n).slice(-3);
  }

  function create(options) {
    var img = options.img;
    var frameCount = options.frameCount || 120;
    var basePath = options.basePath || "frames/";
    var cache = [];
    var loaded = 0;
    var failed = 0;

    function url(index) {
      return basePath + "f" + pad(index) + ".webp";
    }

    function preload() {
      for (var i = 0; i < frameCount; i++) {
        (function (index) {
          var image = new Image();
          image.onload = function () { loaded += 1; };
          image.onerror = function () { failed += 1; };
          image.src = url(index);
          cache.push(image);
        })(i);
      }
    }

    function show(index) {
      var safe = Math.max(0, Math.min(frameCount - 1, Math.round(index)));
      img.src = url(safe);
      return safe;
    }

    return {
      show: show,
      preload: preload,
      url: url,
      loaded: function () { return loaded; },
      failed: function () { return failed; }
    };
  }

  global.TrackingPlayer = { create: create };
})(window);

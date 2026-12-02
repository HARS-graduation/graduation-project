/* Canvas overlay for the tracking boxes and IDs.
   Coordinates in the payload are pixels in the source frame (960x540). */

(function (global) {
  "use strict";

  var CLASS_COLOR = {
    person: "#4da3ff",
    vehicle: "#f5a524",
    other: "#a78bfa"
  };

  function fit(frameW, frameH, cssW, cssH) {
    var scale = Math.min(cssW / frameW, cssH / frameH);
    var w = frameW * scale;
    var h = frameH * scale;
    return { x: (cssW - w) / 2, y: (cssH - h) / 2, w: w, h: h, scale: scale };
  }

  /* Rendered geometry. The v0.2 overlay scales x and y with the width ratio
     and ignores the letterbox, which is wrong whenever the panel is not 16:9. */
  function geometry(frameW, cssW, cssH) {
    return { scale: cssW / frameW, offsetX: 0, offsetY: 0, cssW: cssW, cssH: cssH };
  }

  function boxRect(box, geo) {
    return {
      x: box[0] * geo.scale + geo.offsetX,
      y: box[1] * geo.scale + geo.offsetY,
      w: box[2] * geo.scale,
      h: box[3] * geo.scale
    };
  }

  function rounded(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function labelText(object) {
    if (object.state === "occluded") return object.id + "  OCCLUDED";
    var conf = object.conf == null ? "--" : Math.round(object.conf * 100) + "%";
    return object.id + "  " + conf;
  }

  function render(ctx, options) {
    var objects = options.objects || [];
    var frameW = options.frameW || 960;
    var cssW = options.cssW;
    var cssH = options.cssH;
    var geo = geometry(frameW, cssW, cssH);
    var boxes = [];
    var labels = [];

    ctx.clearRect(0, 0, cssW, cssH);
    ctx.lineJoin = "round";
    ctx.font = "600 11px 'Segoe UI', system-ui, Arial, sans-serif";
    ctx.textBaseline = "middle";

    objects.forEach(function (object) {
      if (!object || !Array.isArray(object.box)) return;
      var rect = boxRect(object.box, geo);
      var color = CLASS_COLOR[object.cls] || CLASS_COLOR.other;
      var selected = object.id === options.selectedId;

      /* a box completely outside the canvas is still a data problem, keep it
         in the list but do not paint it */
      if (rect.x + rect.w < 0 || rect.y + rect.h < 0 || rect.x > cssW || rect.y > cssH) return;

      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = selected ? 2.6 : 1.5;
      ctx.setLineDash(object.state === "occluded" ? [5, 4] : []);
      if (selected) {
        ctx.shadowColor = color;
        ctx.shadowBlur = 10;
      }
      ctx.strokeRect(rect.x, rect.y, rect.w, rect.h);
      ctx.shadowBlur = 0;

      var text = labelText(object);
      var textW = ctx.measureText(text).width;
      var lw = textW + 10;
      var lh = 17;
      var lx = rect.x;
      var ly = rect.y > 20 ? rect.y - lh - 3 : rect.y + 3;

      ctx.fillStyle = "rgba(6, 10, 14, 0.82)";
      rounded(ctx, lx, ly, lw, lh, 3);
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.setLineDash([]);
      ctx.stroke();

      ctx.fillStyle = color;
      ctx.fillText(text, lx + 5, ly + lh / 2 + 0.5);

      if (object.state === "occluded") {
        ctx.fillStyle = "rgba(245, 165, 36, 0.9)";
        ctx.fillRect(rect.x, rect.y + rect.h + 2, Math.min(rect.w, 34), 2);
      }

      ctx.restore();
      boxes.push({
        id: object.id, gid: object.gid, cls: object.cls, state: object.state,
        conf: object.conf, x: rect.x, y: rect.y, w: rect.w, h: rect.h
      });
      labels.push({ id: object.id, x: lx, y: ly, w: lw, h: lh, text: text });
    });

    return { boxes: boxes, labels: labels, geometry: geo };
  }

  global.TrackingOverlay = {
    render: render,
    fit: fit,
    geometry: geometry,
    boxRect: boxRect,
    classColor: CLASS_COLOR
  };
})(window);

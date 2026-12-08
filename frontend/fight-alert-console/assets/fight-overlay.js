/* Canvas overlay for fight highlights.
   Boxes are [x1, y1, x2, y2] in source pixels, the same shape the backend
   tracking contract uses. Involved track_ids are painted red and connected;
   every other person stays visible but muted. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.FightOverlay = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var COLORS = {
    involved: "#d92d20",
    involvedSoft: "rgba(217, 45, 32, 0.12)",
    other: "rgba(148, 163, 184, 0.62)",
    ink: "#111827",
    paper: "#ffffff"
  };

  function fit(frameW, frameH, cssW, cssH) {
    if (!frameW || !frameH || !cssW || !cssH) {
      return { x: 0, y: 0, w: 0, h: 0, scale: 0 };
    }
    var scale = Math.min(cssW / frameW, cssH / frameH);
    var w = frameW * scale;
    var h = frameH * scale;
    return { x: (cssW - w) / 2, y: (cssH - h) / 2, w: w, h: h, scale: scale };
  }

  function rectFromBbox(bbox, geometry) {
    if (!Array.isArray(bbox) || bbox.length !== 4) return null;
    var x1 = Number(bbox[0]);
    var y1 = Number(bbox[1]);
    var x2 = Number(bbox[2]);
    var y2 = Number(bbox[3]);
    if (![x1, y1, x2, y2].every(function (value) { return isFinite(value); })) {
      return null;
    }
    if (x2 <= x1 || y2 <= y1) return null;
    return {
      x: geometry.x + x1 * geometry.scale,
      y: geometry.y + y1 * geometry.scale,
      w: (x2 - x1) * geometry.scale,
      h: (y2 - y1) * geometry.scale
    };
  }

  function plan(options) {
    options = options || {};
    var tracks = options.tracks || [];
    var involved = Object.create(null);
    (options.involvedIds || []).forEach(function (id) {
      involved[String(id)] = true;
    });
    var geometry = fit(
      options.frameW,
      options.frameH,
      options.cssW,
      options.cssH
    );
    var boxes = [];
    var invalid = 0;
    tracks.forEach(function (track) {
      if (!track || track.track_id == null) {
        invalid += 1;
        return;
      }
      var rect = rectFromBbox(track.bbox, geometry);
      if (!rect) {
        invalid += 1;
        return;
      }
      var id = String(track.track_id);
      var isInvolved = !!involved[id];
      boxes.push({
        track_id: id,
        global_id: track.global_id || null,
        kind: isInvolved ? "involved" : "other",
        rect: rect,
        confidence: typeof track.confidence === "number" ? track.confidence : null,
        label:
          (isInvolved ? "INVOLVED  " : "") +
          id +
          (typeof track.confidence === "number"
            ? "  " + Math.round(track.confidence * 100) + "%"
            : "")
      });
    });
    boxes.sort(function (a, b) {
      return a.kind === b.kind ? 0 : a.kind === "involved" ? 1 : -1;
    });
    var involvedBoxes = boxes.filter(function (box) {
      return box.kind === "involved";
    });
    var link = null;
    if (involvedBoxes.length >= 2) {
      var a = involvedBoxes[0].rect;
      var b = involvedBoxes[1].rect;
      link = {
        x1: a.x + a.w / 2,
        y1: a.y + a.h / 2,
        x2: b.x + b.w / 2,
        y2: b.y + b.h / 2
      };
    }
    return {
      geometry: geometry,
      boxes: boxes,
      involvedCount: involvedBoxes.length,
      invalidCount: invalid,
      link: link
    };
  }

  function rounded(ctx, x, y, w, h, r) {
    var radius = Math.min(r, Math.max(0, h / 2), Math.max(0, w / 2));
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, y + h - radius);
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
    ctx.lineTo(x + radius, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
    ctx.closePath();
  }

  function drawLabel(ctx, box, cssW) {
    var involved = box.kind === "involved";
    var font = involved
      ? "600 11px 'Segoe UI', system-ui, Arial, sans-serif"
      : "500 10px 'Segoe UI', system-ui, Arial, sans-serif";
    ctx.font = font;
    ctx.textBaseline = "middle";
    var textW = ctx.measureText(box.label).width;
    var width = Math.min(textW + 12, cssW - 8);
    var height = involved ? 18 : 15;
    var x = Math.max(4, Math.min(box.rect.x, cssW - width - 4));
    var y = box.rect.y > height + 4 ? box.rect.y - height - 4 : box.rect.y + 3;

    ctx.fillStyle = involved ? COLORS.involved : "rgba(15, 23, 42, 0.72)";
    rounded(ctx, x, y, width, height, 3);
    ctx.fill();
    if (involved) {
      ctx.strokeStyle = "rgba(255, 255, 255, 0.55)";
      ctx.lineWidth = 1;
      ctx.stroke();
    }
    ctx.fillStyle = COLORS.paper;
    ctx.fillText(box.label, x + 6, y + height / 2 + 0.5, width - 10);
  }

  function draw(ctx, p, options) {
    options = options || {};
    var pulse = options.pulse == null ? 0.5 : options.pulse;
    var cssW = options.cssW || 0;
    var cssH = options.cssH || 0;
    ctx.clearRect(0, 0, cssW, cssH);
    if (!p || !p.boxes) return p;

    // Connector between the involved persons, drawn under the boxes.
    if (p.link) {
      ctx.save();
      ctx.strokeStyle = "rgba(217, 45, 32, 0.55)";
      ctx.lineWidth = 1.5;
      ctx.setLineDash([6, 5]);
      ctx.beginPath();
      ctx.moveTo(p.link.x1, p.link.y1);
      ctx.lineTo(p.link.x2, p.link.y2);
      ctx.stroke();
      ctx.restore();
    }

    p.boxes.forEach(function (box) {
      var involved = box.kind === "involved";
      var rect = box.rect;
      ctx.save();
      if (involved) {
        var glow = 8 + 8 * pulse;
        ctx.fillStyle = COLORS.involvedSoft;
        ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
        ctx.shadowColor = "rgba(217, 45, 32, 0.65)";
        ctx.shadowBlur = glow;
        ctx.strokeStyle = COLORS.involved;
        ctx.lineWidth = 2.8;
      } else {
        ctx.strokeStyle = COLORS.other;
        ctx.lineWidth = 1.1;
      }
      ctx.strokeRect(rect.x, rect.y, rect.w, rect.h);
      ctx.shadowBlur = 0;

      if (involved) {
        var inset = 4;
        ctx.setLineDash([4, 4]);
        ctx.strokeStyle = "rgba(217, 45, 32, 0.65)";
        ctx.lineWidth = 1;
        ctx.strokeRect(
          rect.x - inset,
          rect.y - inset,
          rect.w + inset * 2,
          rect.h + inset * 2
        );
        ctx.setLineDash([]);
      }

      drawLabel(ctx, box, cssW);
      ctx.restore();
    });
    return p;
  }

  function hitTest(p, x, y) {
    if (!p || !p.boxes) return null;
    for (var index = p.boxes.length - 1; index >= 0; index -= 1) {
      var box = p.boxes[index];
      var r = box.rect;
      if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) {
        return box;
      }
    }
    return null;
  }

  return {
    COLORS: COLORS,
    fit: fit,
    plan: plan,
    draw: draw,
    hitTest: hitTest,
    rectFromBbox: rectFromBbox
  };
});

// Ko'p yuzli video kuzatuvi va kuchaytirilgan anti-spoofing (rasm / telefon bloklash) moduli
(function (global) {
  "use strict";

  function dist(a, b) {
    return Math.hypot(a.x - b.x, a.y - b.y);
  }

  function descDist(a, b) {
    let s = 0;
    for (let i = 0; i < a.length; i++) {
      const d = a[i] - b[i];
      s += d * d;
    }
    return Math.sqrt(s);
  }

  function avgPoint(pts) {
    let x = 0, y = 0;
    for (let i = 0; i < pts.length; i++) {
      x += pts[i].x;
      y += pts[i].y;
    }
    return { x: x / pts.length, y: y / pts.length };
  }

  function eyeEAR(p0, p1, p2, p3, p4, p5) {
    const v1 = dist(p1, p5);
    const v2 = dist(p2, p4);
    const h = Math.max(dist(p0, p3), 1e-3);
    return (v1 + v2) / (2 * h);
  }

  function extractFeatures(det) {
    const pts = det.landmarks.positions;
    const box = det.detection.box;

    const leftEar = eyeEAR(pts[36], pts[37], pts[38], pts[39], pts[40], pts[41]);
    const rightEar = eyeEAR(pts[42], pts[43], pts[44], pts[45], pts[46], pts[47]);
    const ear = (leftEar + rightEar) / 2;

    const mouthW = Math.max(dist(pts[48], pts[54]), 1e-3);
    const mar = dist(pts[51], pts[57]) / mouthW;

    const leftEye = avgPoint(pts.slice(36, 42));
    const rightEye = avgPoint(pts.slice(42, 48));
    const eyeMid = { x: (leftEye.x + rightEye.x) / 2, y: (leftEye.y + rightEye.y) / 2 };
    const eyeDist = Math.max(dist(leftEye, rightEye), 5);
    const nose = pts[30];
    const chin = pts[8];

    const yaw = (nose.x - eyeMid.x) / eyeDist;
    const pitch = (nose.y - eyeMid.y) / Math.max(dist(eyeMid, chin), 5);

    const keyIndices = [36, 39, 42, 45, 30, 48, 54, 57];
    const shape = [];
    for (let i = 0; i < keyIndices.length; i++) {
      const p = pts[keyIndices[i]];
      shape.push((p.x - nose.x) / eyeDist, (p.y - nose.y) / eyeDist);
    }

    return { ear, mar, yaw, pitch, shape, box, eyeDist };
  }

  function computeShapeDiff(a, b) {
    let sum = 0;
    const n = a.length / 2;
    for (let i = 0; i < a.length; i += 2) {
      sum += Math.hypot(a[i] - b[i], a[i + 1] - b[i + 1]);
    }
    return sum / n;
  }

  function samplePatchDiff(videoEl, box, prevPatch, scratchCtx) {
    if (!videoEl || !scratchCtx || !videoEl.videoWidth) return { patch: null, diff: 10 };
    const size = 16;
    const sx = Math.max(0, Math.round(box.x));
    const sy = Math.max(0, Math.round(box.y));
    const sw = Math.max(8, Math.min(Math.round(box.width), videoEl.videoWidth - sx));
    const sh = Math.max(8, Math.min(Math.round(box.height), videoEl.videoHeight - sy));
    if (sw <= 0 || sh <= 0) return { patch: null, diff: 10 };

    scratchCtx.drawImage(videoEl, sx, sy, sw, sh, 0, 0, size, size);
    const data = scratchCtx.getImageData(0, 0, size, size).data;
    const gray = new Uint8Array(size * size);
    for (let i = 0, j = 0; i < gray.length; i++, j += 4) {
      gray[i] = (data[j] * 77 + data[j + 1] * 150 + data[j + 2] * 29) >> 8;
    }

    if (!prevPatch) return { patch: gray, diff: 10 };
    let total = 0;
    for (let i = 0; i < gray.length; i++) {
      total += Math.abs(gray[i] - prevPatch[i]);
    }
    return { patch: gray, diff: total / gray.length };
  }

  // To'liq kadrda yuzni o'rab turgan telefon ramkasini aniqlash
  function detectPhoneScreen(videoEl, box, fullCtx) {
    if (!videoEl || !fullCtx || !videoEl.videoWidth || !videoEl.videoHeight) return false;
    const W = 120;
    const H = 90;
    fullCtx.drawImage(videoEl, 0, 0, W, H);
    const data = fullCtx.getImageData(0, 0, W, H).data;
    const g = new Uint8Array(W * H);
    for (let i = 0, j = 0; i < g.length; i++, j += 4) {
      g[i] = (data[j] * 77 + data[j + 1] * 150 + data[j + 2] * 29) >> 8;
    }

    const vw = videoEl.videoWidth;
    const vh = videoEl.videoHeight;
    const fx1 = Math.max(2, Math.floor((box.x / vw) * W));
    const fx2 = Math.min(W - 3, Math.ceil(((box.x + box.width) / vw) * W));
    const fy1 = Math.max(2, Math.floor((box.y / vh) * H));
    const fy2 = Math.min(H - 3, Math.ceil(((box.y + box.height) / vh) * H));

    const rMin = Math.max(2, fy1 - Math.round(H * 0.22));
    const rMax = Math.min(H - 3, fy2 + Math.round(H * 0.40));
    const vLen = Math.max(12, rMax - rMin + 1);

    const cMin = Math.max(2, fx1 - Math.round(W * 0.18));
    const cMax = Math.min(W - 3, fx2 + Math.round(W * 0.18));
    const hLen = Math.max(12, cMax - cMin + 1);

    const EDGE_THRESH = 22;
    const FRAC = 0.45;

    function findVertEdge(colStart, colEnd, faceStart, faceEnd, faceSize, fromLeft) {
      let best = -1;
      let bestScore = 0;
      for (let c = colStart; c <= colEnd; c++) {
        const distance = fromLeft ? faceStart - c : c - faceEnd;
        if (distance < faceSize * 0.25 || distance > faceSize * 1.5) continue;
        let hits = 0;
        for (let r = rMin; r <= rMax; r++) {
          if (Math.abs(g[r * W + (c + 1)] - g[r * W + (c - 1)]) >= EDGE_THRESH) hits++;
        }
        const score = hits / vLen;
        if (score >= FRAC && score > bestScore) {
          best = c;
          bestScore = score;
        }
      }
      return best;
    }

    function findHorizEdge(rowStart, rowEnd, faceStart, faceEnd, faceSize, fromTop) {
      let best = -1;
      let bestScore = 0;
      for (let r = rowStart; r <= rowEnd; r++) {
        const distance = fromTop ? faceStart - r : r - faceEnd;
        if (distance < faceSize * 0.25 || distance > faceSize * 1.5) continue;
        let hits = 0;
        for (let c = cMin; c <= cMax; c++) {
          if (Math.abs(g[(r + 1) * W + c] - g[(r - 1) * W + c]) >= EDGE_THRESH) hits++;
        }
        const score = hits / hLen;
        if (score >= FRAC && score > bestScore) {
          best = r;
          bestScore = score;
        }
      }
      return best;
    }

    const faceWidth = Math.max(1, fx2 - fx1);
    const faceHeight = Math.max(1, fy2 - fy1);
    const leftC = findVertEdge(2, fx1 - 2, fx1, fx2, faceWidth, true);
    const rightC = findVertEdge(fx2 + 2, W - 3, fx1, fx2, faceWidth, false);
    const topR = findHorizEdge(2, fy1 - 2, fy1, fy2, faceHeight, true);
    const botR = findHorizEdge(fy2 + 2, H - 3, fy1, fy2, faceHeight, false);

    const edges = [leftC, rightC, topR, botR].filter((v) => v >= 0).length;
    if (edges < 3) return false;

    if (leftC >= 0 && rightC >= 0) {
      const frameWidth = rightC - leftC;
      const widthRatio = frameWidth / faceWidth;
      if (widthRatio < 1.15 || widthRatio > 5.0) return false;
    }
    if (topR >= 0 && botR >= 0) {
      const frameHeight = botR - topR;
      const heightRatio = frameHeight / faceHeight;
      if (heightRatio < 1.15 || heightRatio > 5.0) return false;
    }

    return true;
  }

  function secondMax(arr) {
    if (arr.length === 0) return 0;
    if (arr.length === 1) return arr[0];
    const s = [...arr].sort((a, b) => a - b);
    return s[s.length - 2];
  }

  // Tabiiy ko'z yumib-ochish: kishining o'z ochiq ko'z bazasiga nisbatan >=20% yopilish (yaqin va uzoq masofada ham)
  function detectRealBlink(ears) {
    const n = ears.length;
    if (n < 5) return false;
    for (let i = 2; i <= n - 2; i++) {
      const valley = ears[i];
      const beforeOpen = secondMax(ears.slice(0, i));
      const afterSlice = ears.slice(i + 1);
      const afterOpen = afterSlice.length >= 2 ? secondMax(afterSlice) : afterSlice[0];
      const base = Math.min(beforeOpen, afterOpen);
      if (base >= 0.14 && valley <= base * 0.80 && base - valley >= 0.036) {
        return true;
      }
    }
    return false;
  }

  function evaluateTrackLiveness(track, strict) {
    const n = track.ears.length;
    if (!strict) {
      if (n < 2) {
        return { passed: false, spoof: false, reason: "", payload: null };
      }
      return {
        passed: true,
        spoof: false,
        reason: "",
        payload: {
          frames: n,
          static_photo: false,
          screen_detected: false,
          strict: false,
        },
      };
    }

    if (track.screenHits >= 3) {
      return {
        passed: false,
        spoof: true,
        reason: "Telefon ekrani yoki rasm ramkasi aniqlandi!",
        payload: {
          frames: n,
          screen_detected: true,
          static_photo: false,
          strict: true,
        },
      };
    }

    if (n < 5) {
      return { passed: false, spoof: false, reason: "", payload: null };
    }

    const earDelta = Math.max(...track.ears) - Math.min(...track.ears);
    const marDelta = Math.max(...track.mars) - Math.min(...track.mars);
    const yawDelta = Math.max(...track.yaws) - Math.min(...track.yaws);
    const pitchDelta = Math.max(...track.pitches) - Math.min(...track.pitches);

    const blink = detectRealBlink(track.ears);

    const avgPixelDiff = track.pixelDiffs.length
      ? track.pixelDiffs.reduce((a, b) => a + b, 0) / track.pixelDiffs.length
      : 5;
    const staticPixel = track.pixelDiffs.length >= 6 && avgPixelDiff < 0.20;
    const staticGeometry = earDelta < 0.015 && marDelta < 0.015 && yawDelta < 0.025 && pitchDelta < 0.025;
    const staticPhoto = staticPixel || (n >= 10 && staticGeometry && !blink);

    const passed = !staticPhoto && blink;

    const payload = {
      frames: n,
      ear_delta: Number(earDelta.toFixed(4)),
      mar_delta: Number(marDelta.toFixed(4)),
      yaw_delta: Number(yawDelta.toFixed(4)),
      pitch_delta: Number(pitchDelta.toFixed(4)),
      non_rigid: Number(track.nonRigidMax.toFixed(4)),
      blink,
      static_photo: staticPhoto,
      screen_detected: false,
      strict: true,
    };

    return {
      passed,
      spoof: !passed && (staticPhoto || n >= 16),
      reason: staticPhoto
        ? "Rasm aniqlandi! Ko'zingizni pirpirating"
        : "Ko'zingizni pirpirating!",
      payload,
    };
  }

  class FaceTracker {
    constructor(options) {
      const opts = options || {};
      this.strict = !!opts.strict;
      this.ttlMs = opts.ttlMs || 4500;
      this.cooldownMs = opts.cooldownMs || 90 * 60 * 1000; // dars tugash vaqti kelmasa, 90 daqiqa
      this.retryMs = opts.retryMs || 2000;
      this.pendingTimeoutMs = opts.pendingTimeoutMs || 8000;
      this.nextId = 1;
      this.tracks = [];
      this.cameraKey = opts.cameraKey || "";
      this.cameraRole = opts.cameraRole === "corridor" ? "corridor" : "classroom";
      this.sightingCooldownMs = opts.sightingCooldownMs || 15 * 1000;
      this.sightingQueue = [];
      this.recentStudents = opts.sharedRecentStudents || new Map(); // studentId -> { expiresAt, name, label, descriptor, seenCameras }

      const scratch = document.createElement("canvas");
      scratch.width = 16;
      scratch.height = 16;
      this.scratchCtx = scratch.getContext("2d", { willReadFrequently: true });

      const fullCanvas = document.createElement("canvas");
      fullCanvas.width = 120;
      fullCanvas.height = 90;
      this.fullCtx = fullCanvas.getContext("2d", { willReadFrequently: true });
    }

    setStrict(strict) {
      const next = !!strict;
      if (this.strict === next) return;
      this.strict = next;
      for (const tr of this.tracks) {
        if (tr.state === "spoof") {
          tr.state = "collecting";
          tr.screenHits = 0;
          tr.label = this._collectingLabel();
        }
      }
    }

    _collectingLabel() {
      if (this.cameraRole === "corridor") return "Koridor · kuzatilmoqda";
      return this.strict ? "Ko'zingizni pirpirating" : "Aniqlanmoqda...";
    }

    setCameraKey(cameraKey) {
      this.cameraKey = cameraKey || "";
    }

    setCameraRole(cameraRole) {
      this.cameraRole = cameraRole === "corridor" ? "corridor" : "classroom";
    }

    _queueSightingIfDue(tr, rec, now) {
      if (!this.cameraKey || !rec) return;
      if (!rec.seenCameras) rec.seenCameras = new Map();
      const lastCamAt = rec.seenCameras.get(this.cameraKey) || 0;
      if (now - lastCamAt >= this.sightingCooldownMs) {
        rec.seenCameras.set(this.cameraKey, now);
        this.sightingQueue.push({
          track_id: tr.id,
          descriptor: tr.avgDesc.slice(),
          sight_only: true,
          camera_role: this.cameraRole,
        });
      }
    }

    reset(clearRecent) {
      this.tracks = [];
      this.sightingQueue = [];
      if (clearRecent) this.recentStudents.clear();
    }

    _matchTrack(det, usedIds) {
      const box = det.detection.box;
      const cx = box.x + box.width / 2;
      const cy = box.y + box.height / 2;
      let best = null;
      let bestScore = Infinity;

      for (const tr of this.tracks) {
        if (usedIds.has(tr.id)) continue;
        const dDesc = descDist(det.descriptor, tr.avgDesc);
        const tcx = tr.box.x + tr.box.width / 2;
        const tcy = tr.box.y + tr.box.height / 2;
        const dCenter = Math.hypot(cx - tcx, cy - tcy);
        const maxDist = Math.max(box.width, tr.box.width) * 0.9;

        if (dDesc < 0.56 || dCenter < maxDist) {
          const score = dDesc + (dCenter / Math.max(box.width, 40)) * 0.25;
          if (score < bestScore) {
            bestScore = score;
            best = tr;
          }
        }
      }
      return best;
    }

    update(detections, videoEl) {
      const now = Date.now();
      this.tracks = this.tracks.filter((t) => now - t.lastSeen <= this.ttlMs);
      for (const [sid, rec] of this.recentStudents.entries()) {
        if (now >= rec.expiresAt) this.recentStudents.delete(sid);
      }

      const usedIds = new Set();
      for (const det of detections) {
        const feat = extractFeatures(det);
        const patchRes = this.strict
          ? samplePatchDiff(videoEl, feat.box, null, this.scratchCtx)
          : { patch: null, diff: 10 };
        const hasScreen = this.strict
          ? detectPhoneScreen(videoEl, feat.box, this.fullCtx)
          : false;
        let tr = this._matchTrack(det, usedIds);

        if (!tr) {
          tr = {
            id: this.nextId++,
            box: feat.box,
            prevWidth: feat.box.width,
            avgEyeDist: feat.eyeDist,
            prevCx: feat.box.x + feat.box.width / 2,
            prevCy: feat.box.y + feat.box.height / 2,
            avgDesc: Array.from(det.descriptor),
            descsCount: 1,
            ears: [feat.ear],
            mars: [feat.mar],
            yaws: [feat.yaw],
            pitches: [feat.pitch],
            baseShape: feat.shape,
            nonRigidMax: 0,
            prevPatch: patchRes.patch,
            pixelDiffs: [],
            screenHits: hasScreen ? 1 : 0,
            state: "collecting",
            label: this._collectingLabel(),
            studentId: null,
            lastSeen: now,
            lastAttemptAt: 0,
            livenessPayload: null,
          };
          this.tracks.push(tr);
        } else {
          if (this.strict) {
            if (hasScreen) {
              tr.screenHits = Math.min(tr.screenHits + 1, 5);
            } else if (tr.screenHits > 0) {
              tr.screenHits--;
            }

            const pCheck = samplePatchDiff(videoEl, feat.box, tr.prevPatch, this.scratchCtx);
            if (pCheck.patch) {
              tr.prevPatch = pCheck.patch;
              tr.pixelDiffs.push(pCheck.diff);
              if (tr.pixelDiffs.length > 15) tr.pixelDiffs.shift();
            }
          } else {
            tr.screenHits = 0;
          }

          // Rasm/telefon kameraga juda keskin yaqinlashtirilganda yoki siljitilganda tiklanish
          const cx = feat.box.x + feat.box.width / 2;
          const cy = feat.box.y + feat.box.height / 2;
          const widthRatio = Math.abs(feat.box.width - tr.prevWidth) / Math.max(tr.prevWidth, 1);
          const moveRatio = Math.hypot(cx - tr.prevCx, cy - tr.prevCy) / Math.max(feat.box.width, 1);
          const unstable = this.strict && (widthRatio > 0.25 || moveRatio > 0.35);

          tr.prevWidth = feat.box.width;
          tr.avgEyeDist = tr.avgEyeDist * 0.7 + feat.eyeDist * 0.3;
          tr.prevCx = cx;
          tr.prevCy = cy;
          tr.box = feat.box;
          tr.lastSeen = now;
          tr.descsCount = Math.min(tr.descsCount + 1, 10);
          tr.frameWidth = videoEl.videoWidth;
          tr.frameHeight = videoEl.videoHeight;
          const w = 1 / tr.descsCount;
          for (let i = 0; i < 128; i++) {
            tr.avgDesc[i] = tr.avgDesc[i] * (1 - w) + det.descriptor[i] * w;
          }

          if (unstable) {
            tr.ears = [feat.ear];
            tr.mars = [feat.mar];
            tr.yaws = [feat.yaw];
            tr.pitches = [feat.pitch];
            tr.baseShape = feat.shape;
            tr.nonRigidMax = 0;
          } else {
            tr.ears.push(feat.ear);
            tr.mars.push(feat.mar);
            tr.yaws.push(feat.yaw);
            tr.pitches.push(feat.pitch);
            const nonRigid = computeShapeDiff(feat.shape, tr.baseShape);
            if (nonRigid > tr.nonRigidMax) tr.nonRigidMax = nonRigid;

            if (tr.ears.length > 30) {
              tr.ears.shift();
              tr.mars.shift();
              tr.yaws.shift();
              tr.pitches.shift();
            }
          }
        }
        usedIds.add(tr.id);

        if (tr.state === "marked" && tr.studentId) {
          const rec = this.recentStudents.get(tr.studentId);
          if (rec && now < rec.expiresAt) {
            this._queueSightingIfDue(tr, rec, now);
            continue;
          }
          tr.state = "collecting";
          tr.label = this._collectingLabel();
        }

        // Shu darsda allaqachon o'tgan talaba kadrdan chiqib qayta kirsa ham qayta so'rov yubormaymiz
        if (tr.state === "collecting" && tr.descsCount >= 2 && this.recentStudents.size > 0) {
          let knownSid = null;
          let knownRec = null;
          let bestD = 0.38;
          for (const [sid, rec] of this.recentStudents.entries()) {
            if (rec.descriptor && now < rec.expiresAt) {
              const d = descDist(tr.avgDesc, rec.descriptor);
              if (d < bestD) {
                bestD = d;
                knownSid = sid;
                knownRec = rec;
              }
            }
          }
          if (knownRec) {
            tr.state = "marked";
            tr.studentId = knownSid;
            tr.label = `${knownRec.name} ✓ O'tgan`;
            this._queueSightingIfDue(tr, knownRec, now);
            continue;
          }
        }

        if (tr.state === "pending") {
          if (now - tr.lastAttemptAt < this.pendingTimeoutMs) continue;
          tr.state = "collecting";
        }

        if (tr.state === "error" && now - tr.lastAttemptAt < this.retryMs) {
          continue;
        }
        if (tr.state === "wrong_room" && now - tr.lastAttemptAt < 15000) {
          continue;
        }

        if (tr.state === "schedule_closed") {
          if (now - tr.lastAttemptAt < this.retryMs) continue;
          tr.state = "collecting";
        }

        if (this.cameraRole === "corridor") {
          if (tr.descsCount >= 2) {
            tr.state = "ready";
            tr.livenessPayload = {
              frames: tr.descsCount,
              screen_detected: false,
              static_photo: false,
            };
            tr.label = "Koridor · aniqlanmoqda...";
          } else {
            tr.state = "collecting";
            tr.label = "Koridor · kuzatilmoqda";
          }
          continue;
        }

        const evalRes = evaluateTrackLiveness(tr, this.strict);
        if (evalRes.passed) {
          tr.state = "ready";
          tr.livenessPayload = evalRes.payload;
          tr.label = this.strict ? "Jonli ✓ Yuborilmoqda" : "Yuborilmoqda...";
        } else if (evalRes.spoof) {
          tr.state = "spoof";
          tr.label = evalRes.reason || "Ko'zingizni yumib-oching!";
        } else {
          tr.state = "collecting";
          tr.label = this._collectingLabel();
        }
      }

      return this.tracks;
    }

    getPendingBatch(maxItems) {
      const limit = maxItems || 30;
      const ready = this.tracks.filter((t) => t.state === "ready").slice(0, limit);
      const now = Date.now();
      return ready.map((t) => {
        t.state = "pending";
        t.lastAttemptAt = now;
        const item = {
          track_id: t.id,
          descriptor: t.avgDesc,
          liveness: t.livenessPayload,
          camera_role: this.cameraRole,
        };
        const frameWidth = t.frameWidth || 0;
        const frameHeight = t.frameHeight || 0;
        const faceRatio = frameWidth && frameHeight
          ? Math.max(t.box.width / frameWidth, t.box.height / frameHeight)
          : 0;
        item.distance_hint = faceRatio > 0 && faceRatio < 0.18;
        if (this.cameraRole === "corridor") {
          item.sight_only = true;
        }
        return item;
      });
    }

    consumeSightings(maxItems) {
      return this.sightingQueue.splice(0, maxItems || 15);
    }

    applyResults(results) {
      const now = Date.now();
      for (const r of results || []) {
        const tr = this.tracks.find((t) => t.id === r.track_id);
        if (!tr) continue;

        if (r.ok && r.teacher) {
          tr.state = "marked";
          tr.label = `${r.name} (Ustoz)`;
        } else if (r.ok && r.sight_only) {
          tr.state = "marked";
          tr.studentId = r.student_id || tr.studentId || null;
          tr.label = `${r.name} ✓ O'tgan`;
          const rec = tr.studentId ? this.recentStudents.get(tr.studentId) : null;
          if (rec && this.cameraKey) {
            if (!rec.seenCameras) rec.seenCameras = new Map();
            rec.seenCameras.set(this.cameraKey, now);
          }
        } else if (r.ok) {
          tr.state = "marked";
          tr.studentId = r.student_id || null;
          tr.label = `${r.name} ✓ ${r.already ? "O'tgan" : "Keldi"}`;
          if (tr.studentId) {
            const untilMs =
              r.lesson_end_ts && r.lesson_end_ts > now
                ? r.lesson_end_ts
                : now + this.cooldownMs;
            const prev = this.recentStudents.get(tr.studentId);
            const seenCameras = (prev && prev.seenCameras) || new Map();
            if (this.cameraKey) seenCameras.set(this.cameraKey, now);
            this.recentStudents.set(tr.studentId, {
              expiresAt: untilMs,
              name: r.name,
              descriptor: tr.avgDesc ? tr.avgDesc.slice() : null,
              seenCameras,
            });
          }
        } else if (r.wrong_room) {
          tr.state = "wrong_room";
          tr.label = `${r.name}: ${r.expected_room} yo'q → ${r.seen_room}`;
        } else if (r.spoof) {
          tr.state = "spoof";
          tr.label = r.error || "Rasm aniqlandi!";
        } else if (r.schedule_closed) {
          tr.state = "schedule_closed";
          tr.label = "";
          tr.lastAttemptAt = now;
        } else {
          tr.state = "error";
          tr.label = r.error || "Tanilmadi";
        }
      }
    }

    drawOverlay(canvas, videoEl, mirror) {
      if (!canvas || !videoEl || !videoEl.videoWidth) return;
      if (canvas.width !== videoEl.videoWidth || canvas.height !== videoEl.videoHeight) {
        canvas.width = videoEl.videoWidth;
        canvas.height = videoEl.videoHeight;
      }
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      const now = Date.now();
      for (const tr of this.tracks) {
        if (now - tr.lastSeen > 700) continue;
        const { x, y, width, height } = tr.box;
        const drawX = mirror ? canvas.width - x - width : x;

        let color = "#38bdf8";
        if (tr.state === "marked") color = "#22c55e";
        else if (tr.state === "spoof" || tr.state === "wrong_room") color = "#f59e0b";
        else if (tr.state === "error") color = "#ef4444";

        ctx.lineWidth = 3;
        ctx.strokeStyle = color;
        ctx.strokeRect(drawX, y, width, height);

        const text = tr.label || "";
        if (!text) continue;
        ctx.font = "600 14px system-ui, -apple-system, sans-serif";
        const textW = ctx.measureText(text).width;
        const padX = 8;
        const boxH = 24;
        const labelY = Math.max(boxH, y);

        ctx.fillStyle = color;
        ctx.fillRect(drawX, labelY - boxH, textW + padX * 2, boxH);
        ctx.fillStyle = "#0f172a";
        ctx.fillText(text, drawX + padX, labelY - 7);
      }
    }
  }

  let _backendPromise = null;
  function getBackend() {
    const tf = global.faceapi && global.faceapi.tf;
    return tf && tf.getBackend ? tf.getBackend() : "";
  }

  async function initBackend() {
    if (_backendPromise) return _backendPromise;
    _backendPromise = (async () => {
      const tf = global.faceapi && global.faceapi.tf;
      if (!tf || !tf.setBackend) return null;
      if (tf.version_core) {
        const wasmUrl = `https://cdn.jsdelivr.net/npm/@tensorflow/tfjs-backend-wasm@${tf.version_core}/dist/`;
        try {
          if (tf.wasm && tf.wasm.setWasmPaths) tf.wasm.setWasmPaths(wasmUrl);
          else if (tf.setWasmPaths) tf.setWasmPaths(wasmUrl);
        } catch (e) {}
      }
      for (const name of ["webgl", "wasm", "cpu"]) {
        try {
          if (await tf.setBackend(name)) {
            await tf.ready();
            return name;
          }
        } catch (e) {}
      }
      try { await tf.ready(); } catch (e) {}
      return getBackend() || null;
    })();
    return _backendPromise;
  }

  async function loadModels(modelUrl) {
    const backend = await initBackend();
    if (backend === "cpu" && global.faceapi.nets.tinyFaceDetector) {
      await global.faceapi.nets.tinyFaceDetector.loadFromUri(modelUrl);
    } else {
      await global.faceapi.nets.ssdMobilenetv1.loadFromUri(modelUrl);
    }
    await global.faceapi.nets.faceLandmark68Net.loadFromUri(modelUrl);
    await global.faceapi.nets.faceRecognitionNet.loadFromUri(modelUrl);
    return backend;
  }

  function getCsrfToken() {
    const cookie = document.cookie
      .split(";")
      .map((part) => part.trim())
      .find((part) => part.startsWith("csrftoken="));
    if (cookie) {
      try {
        return decodeURIComponent(cookie.slice("csrftoken=".length));
      } catch (e) {}
    }
    const input = document.querySelector("[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  function _detectorOpts(opts) {
    const cfg = opts || {};
    const faceapi = global.faceapi;
    if (getBackend() === "cpu" && faceapi.nets.tinyFaceDetector && faceapi.nets.tinyFaceDetector.isLoaded) {
      return new faceapi.TinyFaceDetectorOptions({
        inputSize: cfg.inputSize || 320,
        scoreThreshold: cfg.minConfidence || 0.42,
      });
    }
    return new faceapi.SsdMobilenetv1Options({
      minConfidence: cfg.minConfidence || 0.35,
      maxResults: cfg.maxResults || 60,
    });
  }

  function detectFaces(inputEl, opts) {
    return global.faceapi
      .detectAllFaces(inputEl, _detectorOpts(opts))
      .withFaceLandmarks()
      .withFaceDescriptors();
  }

  function detectSingleFace(inputEl, opts) {
    return global.faceapi
      .detectSingleFace(inputEl, _detectorOpts(opts))
      .withFaceLandmarks()
      .withFaceDescriptor();
  }

  const VIRTUAL_CAM_RE = /virtual|manycam|\bobs\b|snap\s*camera|xsplit|youcam|droidcam|iriun/i;
  function isVirtualCamera(label) {
    return VIRTUAL_CAM_RE.test(label || "");
  }

  function pickRealCamera(cams) {
    if (!cams || !cams.length) return null;
    return cams.find((c) => !isVirtualCamera(c.label)) || cams[0];
  }

  global.DavomatLiveness = {
    FaceTracker,
    extractFeatures,
    evaluateTrackLiveness,
    descDist,
    getBackend,
    initBackend,
    loadModels,
    getCsrfToken,
    detectFaces,
    detectSingleFace,
    isVirtualCamera,
    pickRealCamera,
  };
})(window);

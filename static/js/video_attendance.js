// Ustoz/admin uchun video davomat (bir nechta jonli kamera + video fayl tahlili)
(async () => {
  const MODEL_URL = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api@1.7.12/model/";
  const PROCESS_URL = document.getElementById("vcfg").dataset.processUrl;
  const csrf = window.DavomatLiveness.getCsrfToken();

  const groupSelect = document.getElementById("groupSelect");
  const modeCamBtn = document.getElementById("modeCamBtn");
  const modeFileBtn = document.getElementById("modeFileBtn");
  const strictWrap = document.getElementById("strictWrap");
  const strictCheck = document.getElementById("strictCheck");

  const camPanel = document.getElementById("camPanel");
  const startCamBtn = document.getElementById("startCamBtn");
  const addCamBtn = document.getElementById("addCamBtn");
  const stopCamBtn = document.getElementById("stopCamBtn");
  const camStatus = document.getElementById("camStatus");
  const vCamGrid = document.getElementById("vCamGrid");

  const filePanel = document.getElementById("filePanel");
  const videoFileInput = document.getElementById("videoFileInput");
  const fileRoomInput = document.getElementById("fileRoomInput");
  const scanVideoBtn = document.getElementById("scanVideoBtn");
  const fileStatus = document.getElementById("fileStatus");
  const fileVideo = document.getElementById("fileVideo");
  const fileOverlay = document.getElementById("fileOverlay");

  const statNewEl = document.getElementById("vStatNew");
  const statSpoofEl = document.getElementById("vStatSpoof");
  const resultsBody = document.getElementById("vResultsBody");

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let statNew = 0, statSpoof = 0;
  let camRunning = false;
  let modelsLoaded = false;
  let fileObjectUrl = null;
  let slotSeq = 0;
  const recordedStudents = new Set();
  const sharedRecentStudents = new Map();
  const slots = [];

  function esc(t) {
    const d = document.createElement("div");
    d.textContent = t == null ? "" : t;
    return d.innerHTML;
  }

  function appendResultRow(r, camLabel) {
    if (r.schedule_closed) return;
    const tr = document.createElement("tr");
    if (r.ok) {
      const dedupKey = r.student_id
        ? `${r.student_id}:${r.lesson_id || r.lesson_start || "daily"}`
        : null;
      if (dedupKey && recordedStudents.has(dedupKey)) return;
      if (dedupKey) recordedStudents.add(dedupKey);
      if (!r.already) {
        statNew++;
        statNewEl.textContent = statNew;
      }
      const groupInfo = camLabel ? `${r.group || "-"} (${camLabel})` : (r.group || "-");
      const statusHtml = r.already
        ? `<span class="muted">Avval belgilangan</span>`
        : `<span class="ok">Keldi</span>`;
      tr.innerHTML =
        `<td>${esc(r.name)}</td>` +
        `<td>${esc(groupInfo)}</td>` +
        `<td>${esc(r.time || "-")}</td>` +
        `<td>${statusHtml}</td>`;
    } else if (r.wrong_room) {
      const wrKey = `wr:${r.student_id}:${r.lesson_id || "0"}:${r.seen_room}`;
      if (recordedStudents.has(wrKey)) return;
      recordedStudents.add(wrKey);
      const groupInfo = camLabel ? `${r.group || "-"} (${camLabel})` : (r.group || "-");
      tr.innerHTML =
        `<td>${esc(r.name)}</td>` +
        `<td>${esc(groupInfo)}</td>` +
        `<td>${esc(r.time || "-")}</td>` +
        `<td><strong class="txt-excused">Darsi ${esc(r.expected_room)} da → ${esc(r.seen_room)} xonada!</strong></td>`;
    } else if (r.spoof) {
      statSpoof++;
      statSpoofEl.textContent = statSpoof;
      const label = camLabel ? `${camLabel}: ${r.error || "Soxta rasm"}` : (r.error || "Soxta rasm aniqlandi");
      tr.innerHTML =
        `<td colspan="3" class="txt-excused">${esc(label)}</td>` +
        `<td><strong class="txt-excused">Rad etildi</strong></td>`;
    } else if (r.error && r.error !== "Tanilmadi") {
      tr.innerHTML =
        `<td colspan="3" class="txt-absent">${esc(r.error)}</td>` +
        `<td><span class="txt-absent">Xato</span></td>`;
    } else {
      return;
    }
    if (resultsBody.querySelector("td[colspan]")) {
      resultsBody.innerHTML = "";
    }
    resultsBody.prepend(tr);
  }

  async function ensureModels(statusEl) {
    if (modelsLoaded) return;
    statusEl.textContent = "Yuz tanish modellari yuklanmoqda...";
    await window.DavomatLiveness.loadModels(MODEL_URL);
    modelsLoaded = true;
  }

  async function postBatch(payload) {
    const res = await fetch(PROCESS_URL, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify(payload),
    });
    if (res.redirected) {
      return { ok: false, error: "Sessiya tugagan, sahifani yangilab qayta kiring." };
    }
    const text = await res.text();
    try {
      return JSON.parse(text);
    } catch (e) {
      return { ok: false, error: "Server xatosi (" + res.status + ")" };
    }
  }

  modeCamBtn.addEventListener("click", () => {
    camPanel.hidden = false;
    filePanel.hidden = true;
    strictWrap.hidden = false;
    modeCamBtn.classList.add("primary");
    modeFileBtn.classList.remove("primary");
  });

  modeFileBtn.addEventListener("click", () => {
    stopAllCameras();
    camPanel.hidden = true;
    filePanel.hidden = false;
    strictWrap.hidden = true;
    modeFileBtn.classList.add("primary");
    modeCamBtn.classList.remove("primary");
  });

  strictCheck.addEventListener("change", () => {
    slots.forEach((s) => s.tracker.setStrict(strictCheck.checked));
  });

  async function listCameras() {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      return devices.filter((d) => d.kind === "videoinput");
    } catch (e) {
      return [];
    }
  }

  function populateSelect(slot, cams) {
    const activeTrack = slot.video.srcObject && slot.video.srcObject.getVideoTracks()[0];
    const activeId = activeTrack && activeTrack.getSettings ? activeTrack.getSettings().deviceId : "";
    slot.select.innerHTML = "";
    if (!cams.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "Kamera topilmadi";
      slot.select.appendChild(opt);
      return;
    }
    cams.forEach((c, i) => {
      const opt = document.createElement("option");
      opt.value = c.deviceId;
      opt.textContent = c.label || `Kamera ${i + 1}`;
      if (activeId && c.deviceId === activeId) opt.selected = true;
      slot.select.appendChild(opt);
    });
  }

  async function startSlotStream(slot, deviceId) {
    if (slot.video.srcObject) {
      slot.video.srcObject.getTracks().forEach((t) => t.stop());
      slot.video.srcObject = null;
    }
    const isGpu = window.DavomatLiveness.getBackend() === "webgl";
    const videoCfg = isGpu
      ? { width: { ideal: 1280 }, height: { ideal: 720 } }
      : { width: { ideal: 640 }, height: { ideal: 480 } };
    if (deviceId) videoCfg.deviceId = { exact: deviceId };
    else videoCfg.facingMode = "environment";

    slot.video.srcObject = await navigator.mediaDevices.getUserMedia({ video: videoCfg });
    try { await slot.video.play(); } catch (e) {}
    for (let i = 0; i < 50 && !(slot.video.videoWidth > 0 && slot.video.readyState >= 2); i++) {
      await sleep(100);
    }
  }

  function updateButtons() {
    startCamBtn.disabled = camRunning;
    stopCamBtn.disabled = !camRunning;
    slots.forEach((s) => {
      s.removeBtn.hidden = slots.length <= 1;
    });
  }

  function stopAllCameras() {
    camRunning = false;
    while (slots.length) {
      const s = slots.pop();
      s.active = false;
      if (s.video.srcObject) s.video.srcObject.getTracks().forEach((t) => t.stop());
      s.card.remove();
    }
    updateButtons();
    camStatus.textContent = "To'xtatildi";
  }

  async function addCameraSlot(deviceId) {
    await ensureModels(camStatus);
    slotSeq++;
    const title = `Kamera ${slotSeq}`;
    const card = document.createElement("div");
    card.className = "v-cam-card";
    card.innerHTML =
      `<div class="v-cam-head">` +
        `<strong>${esc(title)}</strong>` +
        `<select aria-label="${esc(title)}"></select>` +
        `<input type="text" class="v-cam-room" list="roomOptions" placeholder="Xona" maxlength="50" autocomplete="off" spellcheck="false" aria-label="${esc(title)} xonasi">` +
        `<label><input type="checkbox" checked> Oynali</label>` +
        `<button type="button" class="btn danger btn-sm" hidden>×</button>` +
      `</div>` +
      `<div class="v-stage">` +
        `<video autoplay muted playsinline class="v-video mirrored"></video>` +
        `<canvas class="v-overlay"></canvas>` +
      `</div>` +
      `<div class="muted v-cam-msg">Ulanmoqda...</div>`;
    vCamGrid.appendChild(card);

    const slot = {
      id: slotSeq,
      title,
      card,
      select: card.querySelector("select"),
      roomInput: card.querySelector(".v-cam-room"),
      mirrorCheck: card.querySelector("input[type=checkbox]"),
      removeBtn: card.querySelector("button"),
      video: card.querySelector("video"),
      overlay: card.querySelector("canvas"),
      miniMsg: card.querySelector(".v-cam-msg"),
      sending: false,
      active: true,
      lastMsg: "",
      tracker: new window.DavomatLiveness.FaceTracker({
        strict: strictCheck.checked,
        retryMs: 2000,
        sharedRecentStudents,
        cameraKey: title,
      }),
    };

    slot.mirrorCheck.addEventListener("change", () => {
      slot.video.classList.toggle("mirrored", slot.mirrorCheck.checked);
    });

    slot.select.addEventListener("change", async () => {
      try {
        await startSlotStream(slot, slot.select.value);
        slot.tracker.reset(false);
      } catch (e) {
        slot.miniMsg.textContent = "Kamera almashmadi: " + e.message;
      }
    });

    slot.removeBtn.addEventListener("click", () => {
      slot.active = false;
      if (slot.video.srcObject) slot.video.srcObject.getTracks().forEach((t) => t.stop());
      const idx = slots.indexOf(slot);
      if (idx >= 0) slots.splice(idx, 1);
      card.remove();
      if (!slots.length) camRunning = false;
      updateButtons();
    });

    slots.push(slot);
    updateButtons();

    try {
      await startSlotStream(slot, deviceId || null);
      const cams = await listCameras();
      const activeTrack = slot.video.srcObject && slot.video.srcObject.getVideoTracks()[0];
      if (!deviceId && activeTrack && window.DavomatLiveness.isVirtualCamera(activeTrack.label)) {
        const realCam = window.DavomatLiveness.pickRealCamera(cams);
        if (realCam && realCam.deviceId && realCam.deviceId !== activeTrack.getSettings().deviceId) {
          await startSlotStream(slot, realCam.deviceId);
        }
      }
      populateSelect(slot, cams);
      slot.miniMsg.textContent = "Kuzatilmoqda...";
    } catch (e) {
      slot.miniMsg.textContent = "Xato: " + e.message;
    }

    if (!camRunning) {
      camRunning = true;
      updateButtons();
      camStatus.textContent = "Kamera ishlamoqda — talabalar avtomatik belgilanmoqda...";
      runCameraLoop();
    }
  }

  async function scanSlot(slot) {
    if (!slot.active || slot.video.readyState < 2 || slot.video.videoWidth <= 0) return 0;
    const mirror = slot.mirrorCheck.checked;
    const t0 = performance.now();
    const dets = await window.DavomatLiveness.detectFaces(slot.video, {
      minConfidence: 0.35,
      maxResults: 60,
      inputSize: 320,
    });
    const elapsed = performance.now() - t0;

    slot.tracker.update(dets, slot.video);
    slot.tracker.drawOverlay(slot.overlay, slot.video, mirror);
    slot.miniMsg.textContent = dets.length
      ? `Kadrda ${dets.length} ta yuz` + (slot.lastMsg ? ` · ${slot.lastMsg}` : "")
      : "Yuzlar kutilmoqda..." + (slot.lastMsg ? ` · ${slot.lastMsg}` : "");

    if (slot.sending) return elapsed;
    const camRoom = slot.roomInput.value.trim();
    slot.tracker.setCameraKey(`${slot.title}|${camRoom}`);
    const batch = slot.tracker.getPendingBatch(35);
    const sightings = slot.tracker.consumeSightings(15);
    const allItems = batch.concat(sightings);
    if (!allItems.length) return elapsed;

    slot.sending = true;
    postBatch({
      source: "camera",
      group_id: groupSelect.value,
      camera_room: camRoom,
      camera_name: slot.title,
      strict: strictCheck.checked,
      items: allItems,
    })
      .then((resp) => {
        if (!slot.active) return;
        if (!resp || !resp.ok) {
          const errMsg = (resp && resp.error) || "Server xatosi";
          slot.lastMsg = errMsg;
          if (batch.length) {
            slot.tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: errMsg })));
          }
          slot.tracker.drawOverlay(slot.overlay, slot.video, mirror);
          return;
        }
        const results = resp.results || [];
        slot.tracker.applyResults(results);
        slot.tracker.drawOverlay(slot.overlay, slot.video, mirror);
        results.forEach((r) => appendResultRow(r, slot.title));
        const liveResults = results.filter((r) => !r.sight_only);
        if (liveResults.length) {
          const first = liveResults[0];
          slot.lastMsg = first.schedule_closed
            ? ""
            : first.ok
              ? `${first.name} (${first.already ? "avval o'tgan" : "keldi"})`
              : (first.error || "Tanilmadi");
        }
      })
      .catch(() => {
        if (!slot.active) return;
        slot.lastMsg = "Tarmoq xatosi";
        slot.tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: "Tarmoq xatosi" })));
        slot.tracker.drawOverlay(slot.overlay, slot.video, mirror);
      })
      .finally(() => {
        slot.sending = false;
      });
    return elapsed;
  }

  async function runCameraLoop() {
    while (camRunning) {
      const snapshot = slots.slice();
      for (const slot of snapshot) {
        if (!camRunning) break;
        try {
          await scanSlot(slot);
        } catch (e) {
          console.error(e);
        }
      }
      await sleep(50);
    }
  }

  startCamBtn.addEventListener("click", () => {
    if (!camRunning) addCameraSlot(null);
  });

  addCamBtn.addEventListener("click", async () => {
    const cams = await listCameras();
    const usedIds = new Set(slots.map((s) => s.select.value).filter(Boolean));
    const nextCam = cams.find((c) => !usedIds.has(c.deviceId));
    await addCameraSlot(nextCam ? nextCam.deviceId : null);
  });

  stopCamBtn.addEventListener("click", stopAllCameras);

  // --- VIDEO FAYL YUKLASH REJIMI ---
  videoFileInput.addEventListener("change", () => {
    const file = videoFileInput.files && videoFileInput.files[0];
    if (!file) {
      scanVideoBtn.disabled = true;
      return;
    }
    if (fileObjectUrl) URL.revokeObjectURL(fileObjectUrl);
    fileObjectUrl = URL.createObjectURL(file);
    fileVideo.src = fileObjectUrl;
    scanVideoBtn.disabled = false;
    fileStatus.textContent = "Video tayyor. «Videoni tahlil qilish» tugmasini bosing.";
  });

  function seekTo(videoEl, t) {
    return new Promise((resolve) => {
      const onSeeked = () => {
        videoEl.removeEventListener("seeked", onSeeked);
        resolve();
      };
      videoEl.addEventListener("seeked", onSeeked);
      videoEl.currentTime = t;
    });
  }

  function drawFileBoxes(dets) {
    if (!fileVideo.videoWidth) return;
    if (fileOverlay.width !== fileVideo.videoWidth || fileOverlay.height !== fileVideo.videoHeight) {
      fileOverlay.width = fileVideo.videoWidth;
      fileOverlay.height = fileVideo.videoHeight;
    }
    const ctx = fileOverlay.getContext("2d");
    ctx.clearRect(0, 0, fileOverlay.width, fileOverlay.height);
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#38bdf8";
    for (const d of dets) {
      const b = d.detection.box;
      ctx.strokeRect(b.x, b.y, b.width, b.height);
    }
  }

  scanVideoBtn.addEventListener("click", async () => {
    if (!fileVideo.src) return;
    scanVideoBtn.disabled = true;
    videoFileInput.disabled = true;
    try {
      await ensureModels(fileStatus);
      if (fileVideo.readyState < 1) {
        await new Promise((res) => fileVideo.addEventListener("loadedmetadata", res, { once: true }));
      }
      const duration = fileVideo.duration || 0;
      if (!duration || !isFinite(duration)) {
        fileStatus.textContent = "Video davomiyligini aniqlab bo'lmadi.";
        return;
      }

      const stepSec = Math.max(0.4, Math.min(1.0, duration / 45));
      const clusters = [];
      let trackSeq = 1;

      for (let t = 0; t <= duration; t += stepSec) {
        const pct = Math.min(100, Math.round((t / duration) * 100));
        fileStatus.textContent = `Tahlil qilinmoqda: ${pct}% (${clusters.length} ta noyob yuz topildi)`;
        await seekTo(fileVideo, Math.min(t, Math.max(0, duration - 0.05)));

        const dets = await window.DavomatLiveness.detectFaces(fileVideo, { minConfidence: 0.35, maxResults: 60 });
        drawFileBoxes(dets);

        for (const det of dets) {
          let matched = null;
          let bestD = 0.52;
          for (const c of clusters) {
            const d = window.DavomatLiveness.descDist(det.descriptor, c.avgDesc);
            if (d < bestD) {
              bestD = d;
              matched = c;
            }
          }
          if (matched) {
            matched.count++;
            const w = 1 / matched.count;
            for (let i = 0; i < 128; i++) {
              matched.avgDesc[i] = matched.avgDesc[i] * (1 - w) + det.descriptor[i] * w;
            }
          } else {
            clusters.push({
              id: trackSeq++,
              avgDesc: Array.from(det.descriptor),
              count: 1,
            });
          }
        }
      }

      const validClusters = clusters.filter((c) => c.count >= 2);
      if (!validClusters.length) {
        fileStatus.textContent = "Videoda kamida 2 kadrda ko'ringan aniq yuzlar topilmadi.";
        return;
      }

      fileStatus.textContent = `${validClusters.length} ta yuz serverda tekshirilmoqda...`;
      const items = validClusters.map((c) => ({
        track_id: c.id,
        descriptor: c.avgDesc,
        liveness: { frames: c.count },
      }));

      const totals = { marked_new: 0, already: 0, wrong_room: 0, unknown: 0, failed: 0 };
      for (let i = 0; i < items.length; i += 100) {
        const chunk = items.slice(i, i + 100);
        const resp = await postBatch({
          source: "video_file",
          group_id: groupSelect.value,
          camera_name: "Video fayl",
          camera_room: fileRoomInput ? fileRoomInput.value.trim() : "",
          items: chunk,
        });
        if (!resp || !resp.ok) {
          fileStatus.textContent = (resp && resp.error) || "Server xatosi";
          return;
        }
        (resp.results || []).forEach((r) => appendResultRow(r, "Video fayl"));
        if (resp.summary) {
          totals.marked_new += resp.summary.marked_new || 0;
          totals.already += resp.summary.already || 0;
          totals.wrong_room += resp.summary.wrong_room || 0;
          totals.unknown += resp.summary.unknown || 0;
          totals.failed += resp.summary.failed || 0;
        }
      }
      const parts = [`${validClusters.length} ta noyob yuz tekshirildi`];
      if (totals.marked_new) parts.push(`${totals.marked_new} ta keldi`);
      if (totals.already) parts.push(`${totals.already} ta avval belgilangan`);
      if (totals.wrong_room) parts.push(`${totals.wrong_room} ta boshqa xonada`);
      if (totals.unknown) parts.push(`${totals.unknown} ta bazadan tanilmadi`);
      if (totals.failed) parts.push(`${totals.failed} ta dars/xona xatosi`);
      fileStatus.textContent = `Tahlil tugadi: ${parts.join(" · ")}.`;
    } catch (e) {
      fileStatus.textContent = "Xato: " + e.message;
    } finally {
      scanVideoBtn.disabled = false;
      videoFileInput.disabled = false;
    }
  });
})();

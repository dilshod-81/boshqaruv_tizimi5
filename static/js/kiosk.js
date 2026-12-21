// Ko'p yuzli va ko'p kamerali davomat kioski
(async () => {
  const MODEL_URL = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api@1.7.12/model/";
  const cfg = document.getElementById("cfg").dataset;
  const PROFILE_URL = cfg.profileUrl;
  const CHECKIN_URL = cfg.checkinUrl;
  const PRESENCE_URL = cfg.presenceUrl || "";
  const CONFIG_URL = cfg.configUrl || "";
  const ACTIVE_ROOM = cfg.activeRoom || "";
  const IS_ADMIN = cfg.isAdmin === "1";

  const camGrid = document.getElementById("camGrid");
  const addCamBtn = document.getElementById("addCamBtn");
  const strictToggle = document.getElementById("strictToggle");
  const msg = document.getElementById("msg");
  const feedEl = document.getElementById("feed");
  const statNew = document.getElementById("statNew");
  const statSpoof = document.getElementById("statSpoof");
  const csrf = window.DavomatLiveness.getCsrfToken();

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const isStrictEnabled = () => Boolean(strictToggle && strictToggle.checked);
  const isMirrored = (slot) => (slot.mirrorCheck ? slot.mirrorCheck.checked : true);
  let pinBusy = false;
  let countNew = 0, countSpoof = 0;
  let slotSeq = 0;
  const seenFeedKeys = new Set();
  const sharedRecentStudents = new Map();
  const slots = [];

  const clock = document.getElementById("clock");
  const tick = () => {
    clock.textContent = new Date().toLocaleTimeString("uz", { hour: "2-digit", minute: "2-digit" });
  };
  tick();
  setInterval(tick, 1000);

  function esc(t) {
    const d = document.createElement("div");
    d.textContent = t == null ? "" : t;
    return d.innerHTML;
  }

  function showMsg(html) {
    msg.innerHTML = html;
  }

  function addFeedItem(kind, title, meta, badgeText) {
    const empty = feedEl.querySelector(".empty");
    if (empty) empty.remove();
    const li = document.createElement("li");
    li.innerHTML =
      `<div><div class="fname">${esc(title)}</div><div class="fmeta">${esc(meta)}</div></div>` +
      `<span class="tag ${kind}">${esc(badgeText)}</span>`;
    feedEl.prepend(li);
    while (feedEl.children.length > 50) {
      feedEl.lastElementChild.remove();
    }
  }

  function clearFeed() {
    feedEl.innerHTML = '<li class="empty">Dars vaqti emas</li>';
  }

  function formatDuration(sec) {
    if (!sec || sec < 60) return `${sec || 0} sek`;
    return `${Math.round(sec / 60)} daq`;
  }

  function pushMovementFeed(mv) {
    if (!mv || (mv.event !== "left" && mv.event !== "returned")) return;
    const key = mv.id ? `mv:${mv.id}` : `mv:${mv.student_id}:${mv.event}:${mv.time}:${mv.away_seconds || mv.duration_seconds || 0}`;
    if (seenFeedKeys.has(key)) return;
    seenFeedKeys.add(key);

    if (mv.event === "left") {
      const srcLabel = mv.source === "timeout" ? "Sinfda ko'rinmadi" : "Koridor kamerasi";
      addFeedItem("warn", mv.name, `${mv.room || "Sinf"} · ${srcLabel} · ${mv.time}`, "Chiqdi");
      if (!pinBusy) {
        showMsg(`<div class="name">${esc(mv.name)} — Chiqdi</div><div class="sub">${esc(mv.room || "Sinf")} · ${esc(srcLabel)} · ${esc(mv.time)}</div>`);
      }
      return;
    }

    const away = mv.away_seconds || mv.duration_seconds || 0;
    const awayTxt = away ? ` · ${formatDuration(away)} tashqarida` : "";
    addFeedItem("info", mv.name, `${mv.room || "Sinf"} · ${mv.time}${awayTxt}`, "Qaytdi");
    if (!pinBusy) {
      showMsg(`<div class="name">${esc(mv.name)} — Qaytdi</div><div class="sub">${esc(mv.room || "Sinf")}${esc(awayTxt)}</div>`);
    }
  }

  function renderSlotBadge(slot) {
    if (!IS_ADMIN || !slot.presenceBadge) return;
    if (!slot.roleSelect || !slot.roleSelect.value || !slot.roomInput || !slot.roomInput.value.trim()) {
      slot.presenceBadge.innerHTML =
        `<span>Turi va xona tanlanmagan</span><span>Kamera kutmoqda</span>`;
      return;
    }
    const vis = slot.lastVisibleCount || 0;
    if (slot.roleSelect && slot.roleSelect.value === "corridor") {
      slot.presenceBadge.innerHTML =
        `<span>Koridor rejimi</span><span>Kadrda: <strong>${vis}</strong></span>`;
      return;
    }
    const st = slot.lastStats || { in_room: 0, out: 0, group_total: 0 };
    const totalTxt = st.group_total ? ` / ${st.group_total}` : "";
    const outTxt = st.out > 0 ? ` · <span class="out-cnt">Tashqarida: ${st.out}</span>` : "";
    slot.presenceBadge.innerHTML =
      `<span>Kadrda: <strong>${vis}</strong></span>` +
      `<span>Sinfda: <strong>${st.in_room}${esc(totalTxt)}</strong>${outTxt}</span>`;
  }

  async function postJson(payload) {
    const res = await fetch(CHECKIN_URL, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify(payload),
    });
    const text = await res.text();
    try {
      return JSON.parse(text);
    } catch (e) {
      return { ok: false, error: "Server xatosi (" + res.status + ")" };
    }
  }

  async function saveAdminKioskConfig(room, camName) {
    if (!IS_ADMIN || !CONFIG_URL) return;
    try {
      await fetch(CONFIG_URL, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ active_room: room || "", camera_name: camName || "" }),
      });
    } catch (e) {}
  }

  function selectedSlotCamLabel(slot) {
    if (slot.select && slot.select.selectedOptions && slot.select.selectedOptions[0]) {
      const txt = slot.select.selectedOptions[0].textContent || "";
      if (txt && txt !== "Kamera topilmadi") return txt;
    }
    return slot.title;
  }

  // PIN bilan kirish
  const pinInput = document.getElementById("pin");
  async function submitPin() {
    const pin = pinInput.value.trim();
    if (!pin || pinBusy) return;
    pinInput.value = "";
    pinBusy = true;
    try {
      const data = await postJson({ pin });
      if (!data.ok) {
        showMsg(`<div class="name">${esc(data.error || "Xato")}</div>`);
      } else {
        const lesson = data.lesson_start ? ` · dars ${data.lesson_start}–${data.lesson_end}` : "";
        showMsg(`<div class="name">${esc(data.name)}</div><div class="sub">${data.already ? "Avval belgilangan" : "Davomat belgilandi"} · ${esc(data.time)}${esc(lesson)}</div>`);
        const dedupKey = data.student_id
          ? `${data.student_id}:${data.lesson_id || data.lesson_start || "daily"}`
          : null;
        if (!data.already && (!dedupKey || !seenFeedKeys.has(dedupKey))) {
          if (dedupKey) seenFeedKeys.add(dedupKey);
          countNew++;
          statNew.textContent = countNew;
          addFeedItem("ok", data.name, `${data.group || "-"} · ${data.time}`, "Keldi (PIN)");
        }
      }
    } catch (e) {
      showMsg(`<div class="name">Tarmoq xatosi</div>`);
    }
    await sleep(3000);
    pinBusy = false;
  }
  document.getElementById("pinBtn").addEventListener("click", submitPin);
  pinInput.addEventListener("keydown", (e) => { if (e.key === "Enter") submitPin(); });

  function updateRemoveButtons() {
    const showRemove = IS_ADMIN && slots.length > 1;
    slots.forEach((s) => {
      if (s.removeBtn) s.removeBtn.hidden = !showRemove;
    });
  }

  async function listCameras() {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      return devices.filter((d) => d.kind === "videoinput");
    } catch (e) {
      return [];
    }
  }

  async function populateSelect(slot, cams) {
    if (!slot.select) return;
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
    cams.forEach((c, idx) => {
      const opt = document.createElement("option");
      opt.value = c.deviceId;
      opt.textContent = c.label || `Kamera ${idx + 1}`;
      if (activeId && c.deviceId === activeId) opt.selected = true;
      slot.select.appendChild(opt);
    });
  }

  async function startSlotStream(slot, deviceId) {
    if (slot.video.srcObject) {
      slot.video.srcObject.getTracks().forEach((t) => t.stop());
      slot.video.srcObject = null;
      await sleep(150);
    }
    slot.frozenBlackTicks = 0;
    slot.prevProbe = null;
    slot.stage.className = "cam-stage";
    if (slot.setupOverlay) slot.setupOverlay.hidden = true;
    slot.miniMsg.textContent = "Kamera ulanmoqda...";

    const isGpu = window.DavomatLiveness.getBackend() === "webgl";
    const videoConstraints = isGpu
      ? { width: { ideal: 1280 }, height: { ideal: 720 } }
      : { width: { ideal: 640 }, height: { ideal: 480 } };
    if (deviceId) videoConstraints.deviceId = { exact: deviceId };
    else videoConstraints.facingMode = "user";

    slot.video.srcObject = await navigator.mediaDevices.getUserMedia({ video: videoConstraints });
    try { await slot.video.play(); } catch (e) {}
    for (let i = 0; i < 50 && !(slot.video.videoWidth > 0 && slot.video.readyState >= 2); i++) {
      await sleep(100);
    }
    slot.started = true;
    slot.miniMsg.textContent = "Kuzatilmoqda...";
  }

  function stopSlotStream(slot) {
    slot.started = false;
    slot.starting = false;
    if (slot.video.srcObject) {
      slot.video.srcObject.getTracks().forEach((t) => t.stop());
      slot.video.srcObject = null;
    }
    slot.tracker.reset(false);
    if (IS_ADMIN) {
      slot.stage.className = "cam-stage setup";
      if (slot.setupOverlay) slot.setupOverlay.hidden = false;
      slot.miniMsg.textContent = "Kamera turi va xonani tanlang";
    } else {
      slot.stage.className = "cam-stage";
      slot.miniMsg.textContent = "Kamera to'xtatildi";
    }
  }

  function isSlotConfigured(slot) {
    if (!IS_ADMIN) return true;
    const role = slot.roleSelect ? slot.roleSelect.value.trim() : "";
    const room = slot.roomInput ? slot.roomInput.value.trim() : "";
    return Boolean(role && room);
  }

  function highlightMissingFields(slot) {
    if (!IS_ADMIN || !slot.roleSelect || !slot.roomInput) return;
    const missingRole = !slot.roleSelect.value.trim();
    const missingRoom = !slot.roomInput.value.trim();
    slot.roleSelect.classList.toggle("cam-field-missing", missingRole);
    slot.roomInput.classList.toggle("cam-field-missing", missingRoom);
    if (missingRole && missingRoom) {
      slot.miniMsg.textContent = "Avval kamera turi va xonani tanlang";
    } else if (missingRole) {
      slot.miniMsg.textContent = "Avval kamera turini tanlang (Sinf xonasi yoki Koridor)";
      slot.roleSelect.focus();
    } else if (missingRoom) {
      slot.miniMsg.textContent = "Avval xonani kiriting yoki tanlang (mas. G-5)";
      slot.roomInput.focus();
    }
  }

  function isKnownRoomOption(val) {
    const target = val.trim().toLowerCase();
    if (!target) return false;
    const dl = document.getElementById("roomOptions");
    if (!dl) return false;
    for (const opt of dl.options) {
      if ((opt.value || "").trim().toLowerCase() === target) return true;
    }
    return false;
  }

  function isSlotCameraBlocked(slot) {
    const v = slot.video;
    if (!v.videoWidth || v.readyState < 2) return false;
    slot.probeCtx.drawImage(v, 0, 0, 24, 24);
    const data = slot.probeCtx.getImageData(0, 0, 24, 24).data;
    let darkCount = 0;
    let diffSum = 0;
    const curr = new Uint8Array(24 * 24);
    for (let i = 0, j = 0; i < curr.length; i++, j += 4) {
      const lum = (data[j] * 77 + data[j + 1] * 150 + data[j + 2] * 29) >> 8;
      curr[i] = lum;
      if (lum < 15) darkCount++;
      if (slot.prevProbe) diffSum += Math.abs(lum - slot.prevProbe[i]);
    }
    const avgDiff = slot.prevProbe ? diffSum / curr.length : 10;
    slot.prevProbe = curr;
    if (darkCount / curr.length > 0.72 && avgDiff < 1.2) {
      slot.frozenBlackTicks++;
    } else {
      slot.frozenBlackTicks = 0;
    }
    return slot.frozenBlackTicks >= 5;
  }

  async function addCameraSlot(preferredDeviceId) {
    if (!IS_ADMIN && slots.length >= 1) return slots[0];
    slotSeq++;
    const title = IS_ADMIN ? `Kamera ${slotSeq}` : "Kamera";
    const card = document.createElement("div");
    card.className = "cam-card";
    if (IS_ADMIN) {
      card.innerHTML =
        `<div class="cam-card-head">` +
          `<span class="cam-card-title">${esc(title)}</span>` +
          `<select aria-label="${esc(title)} tanlash"></select>` +
          `<select class="cam-role" aria-label="${esc(title)} turi">` +
            `<option value="">Turi...</option>` +
            `<option value="classroom">Sinf xonasi</option>` +
            `<option value="corridor">Koridor</option>` +
          `</select>` +
          `<input type="search" name="camera_room" class="cam-room" list="roomOptions" placeholder="Xona" maxlength="50" autocomplete="off" spellcheck="false" aria-label="${esc(title)} xonasi">` +
          `<label class="cam-mirror-lbl"><input type="checkbox" checked> Oynali</label>` +
          `<button type="button" class="btn-sm cam-retry">Qayta</button>` +
          `<button type="button" class="btn-sm btn-close cam-remove" title="Yopish" hidden>×</button>` +
        `</div>` +
        `<div class="cam-presence-badge"></div>` +
        `<div class="cam-stage setup">` +
          `<video class="mirrored" autoplay muted playsinline></video>` +
          `<canvas></canvas>` +
          `<div class="cam-setup-overlay">` +
            `<div class="cam-setup-text">Kamerani ochish uchun turi (Sinf xonasi / Koridor) va xonani tanlang</div>` +
            `<button type="button" class="btn-sm cam-open-btn">Kamerani ochish</button>` +
          `</div>` +
        `</div>` +
        `<div class="cam-mini-msg">Kamera turi va xonani tanlang</div>`;
    } else {
      card.innerHTML =
        `<div class="cam-card-head cam-single">` +
          `<span class="cam-card-title">${esc(title)}</span>` +
          `<button type="button" class="btn-sm cam-retry">Qayta</button>` +
        `</div>` +
        `<div class="cam-stage">` +
          `<video class="mirrored" autoplay muted playsinline></video>` +
          `<canvas></canvas>` +
        `</div>` +
        `<div class="cam-mini-msg">Kamera ulanmoqda...</div>`;
    }
    camGrid.appendChild(card);

    const probeCanvas = document.createElement("canvas");
    probeCanvas.width = 24;
    probeCanvas.height = 24;

    const urlRoom = IS_ADMIN ? (new URLSearchParams(window.location.search).get("room") || "") : "";
    const roomInput = card.querySelector(".cam-room");
    if (IS_ADMIN && slotSeq === 1 && (urlRoom || ACTIVE_ROOM) && roomInput) {
      roomInput.value = urlRoom || ACTIVE_ROOM;
    }

    const slot = {
      id: slotSeq,
      title,
      card,
      stage: card.querySelector(".cam-stage"),
      setupOverlay: card.querySelector(".cam-setup-overlay"),
      openBtn: card.querySelector(".cam-open-btn"),
      video: card.querySelector("video"),
      canvas: card.querySelector("canvas"),
      select: card.querySelector("select"),
      roleSelect: card.querySelector(".cam-role"),
      presenceBadge: card.querySelector(".cam-presence-badge"),
      roomInput,
      mirrorCheck: card.querySelector(".cam-mirror-lbl input"),
      retryBtn: card.querySelector(".cam-retry"),
      removeBtn: card.querySelector(".cam-remove"),
      miniMsg: card.querySelector(".cam-mini-msg"),
      probeCtx: probeCanvas.getContext("2d", { willReadFrequently: true }),
      prevProbe: null,
      frozenBlackTicks: 0,
      lastVisibleCount: 0,
      lastStats: null,
      lastPingAt: 0,
      pinging: false,
      sending: false,
      started: false,
      starting: false,
      preferredDeviceId: preferredDeviceId || null,
      active: true,
      tracker: new window.DavomatLiveness.FaceTracker({
        strict: isStrictEnabled(),
        retryMs: 2000,
        sharedRecentStudents,
        cameraKey: title,
      }),
    };
    renderSlotBadge(slot);

    async function ensureSlotStarted(deviceIdOverride) {
      if (!slot.active) return;
      if (!isSlotConfigured(slot)) {
        highlightMissingFields(slot);
        return;
      }
      if (slot.starting) return;
      if (slot.roleSelect) slot.roleSelect.classList.remove("cam-field-missing");
      if (slot.roomInput) slot.roomInput.classList.remove("cam-field-missing");
      slot.starting = true;
      try {
        const chosenId = deviceIdOverride !== undefined
          ? deviceIdOverride
          : ((slot.select && slot.select.value) || slot.preferredDeviceId || null);
        await startSlotStream(slot, chosenId);
        const cams = await listCameras();
        const activeTrack = slot.video.srcObject && slot.video.srcObject.getVideoTracks()[0];
        if (!chosenId && activeTrack && window.DavomatLiveness.isVirtualCamera(activeTrack.label)) {
          const realCam = window.DavomatLiveness.pickRealCamera(cams);
          if (realCam && realCam.deviceId && realCam.deviceId !== activeTrack.getSettings().deviceId) {
            await startSlotStream(slot, realCam.deviceId);
          }
        }
        if (slot.select) await populateSelect(slot, cams);
        const role = slot.roleSelect ? slot.roleSelect.value : "classroom";
        slot.tracker.setCameraRole(role);
        slot.tracker.reset(false);
        renderSlotBadge(slot);
        if (IS_ADMIN && role === "classroom" && slot.roomInput) {
          saveAdminKioskConfig(slot.roomInput.value.trim(), selectedSlotCamLabel(slot));
        }
        if (!pinBusy) {
          showMsg(
            IS_ADMIN
              ? `<div class="sub">Kamera tayyor. Bir nechta talaba va kameralar parallel kuzatilmoqda...</div>`
              : `<div class="sub">Kamera tayyor. Yuzingizni kameraga ko'rsating...</div>`
          );
        }
      } catch (e) {
        slot.started = false;
        slot.stage.className = "cam-stage err";
        if (slot.setupOverlay) slot.setupOverlay.hidden = false;
        const inUse = e && (e.name === "NotReadableError" || /in use/i.test(e.message || ""));
        const errText = inUse
          ? "Kamera boshqa oyna yoki dasturda band — uni yopib «Qayta» ni bosing"
          : `Kamera ishlamadi: ${e.message}`;
        slot.miniMsg.textContent = errText;
        if (!pinBusy && (inUse || !IS_ADMIN)) {
          showMsg(`<div class="name">Kamera ishlamadi</div><div class="sub">${esc(errText)}</div>`);
        }
      } finally {
        slot.starting = false;
      }
    }

    if (slot.roleSelect) {
      slot.roleSelect.addEventListener("change", async () => {
        slot.roleSelect.classList.remove("cam-field-missing");
        if (!isSlotConfigured(slot)) {
          if (slot.started) stopSlotStream(slot);
          renderSlotBadge(slot);
          return;
        }
        slot.tracker.setCameraRole(slot.roleSelect.value);
        slot.tracker.reset(false);
        renderSlotBadge(slot);
        if (!slot.started) await ensureSlotStarted();
      });
    }

    if (slot.roomInput) {
      slot.roomInput.addEventListener("input", async () => {
        slot.roomInput.classList.remove("cam-field-missing");
        if (!slot.roomInput.value.trim()) {
          if (slot.started) stopSlotStream(slot);
          renderSlotBadge(slot);
          return;
        }
        if (!slot.started && isSlotConfigured(slot) && isKnownRoomOption(slot.roomInput.value)) {
          await ensureSlotStarted();
        }
      });

      slot.roomInput.addEventListener("change", async () => {
        const val = slot.roomInput.value.trim();
        if (IS_ADMIN && (!slot.roleSelect || slot.roleSelect.value !== "corridor")) {
          saveAdminKioskConfig(val, selectedSlotCamLabel(slot));
        }
        if (!isSlotConfigured(slot)) {
          if (slot.started) stopSlotStream(slot);
          return;
        }
        if (!slot.started) await ensureSlotStarted();
      });

      slot.roomInput.addEventListener("keydown", async (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          await ensureSlotStarted();
        }
      });
    }

    if (slot.openBtn) {
      slot.openBtn.addEventListener("click", async () => {
        await ensureSlotStarted();
      });
    }

    if (slot.mirrorCheck) {
      slot.mirrorCheck.addEventListener("change", () => {
        slot.video.classList.toggle("mirrored", slot.mirrorCheck.checked);
      });
    }

    if (slot.select) {
      slot.select.addEventListener("change", async () => {
        slot.preferredDeviceId = slot.select.value || null;
        if (!slot.started) {
          if (isSlotConfigured(slot)) await ensureSlotStarted(slot.preferredDeviceId);
          return;
        }
        try {
          await startSlotStream(slot, slot.select.value);
          slot.tracker.reset(false);
          if (IS_ADMIN && slot.roleSelect && slot.roleSelect.value === "classroom" && slot.roomInput) {
            saveAdminKioskConfig(slot.roomInput.value.trim(), selectedSlotCamLabel(slot));
          }
        } catch (e) {
          slot.stage.className = "cam-stage err";
          slot.miniMsg.textContent = "Kamerani almashtirib bo'lmadi";
        }
      });
    }

    slot.retryBtn.addEventListener("click", async () => {
      if (!isSlotConfigured(slot)) {
        highlightMissingFields(slot);
        return;
      }
      await ensureSlotStarted(slot.select ? (slot.select.value || null) : null);
    });

    if (slot.removeBtn) {
      slot.removeBtn.addEventListener("click", () => {
        slot.active = false;
        if (slot.video.srcObject) slot.video.srcObject.getTracks().forEach((t) => t.stop());
        const idx = slots.indexOf(slot);
        if (idx >= 0) slots.splice(idx, 1);
        card.remove();
        updateRemoveButtons();
      });
    }

    slots.push(slot);
    updateRemoveButtons();

    if (IS_ADMIN) {
      const cams = await listCameras();
      await populateSelect(slot, cams);
      if (preferredDeviceId && slot.select && slot.select.querySelector(`option[value="${CSS.escape(preferredDeviceId)}"]`)) {
        slot.select.value = preferredDeviceId;
      }
    } else {
      await ensureSlotStarted(null);
    }
    return slot;
  }

  // Modellarni yuklash va kamera kartasini tayyorlash
  try {
    await window.DavomatLiveness.loadModels(MODEL_URL);
    await addCameraSlot(null);
  } catch (e) {
    showMsg(`<div class="name">Kamera yoki modellar ishlamadi</div><div class="sub">${esc(e.message)}. PIN bilan kiring.</div>`);
    return;
  }

  if (strictToggle) {
    strictToggle.addEventListener("change", () => {
      slots.forEach((s) => s.tracker.setStrict(strictToggle.checked));
    });
  }

  if (IS_ADMIN && addCamBtn) {
    addCamBtn.addEventListener("click", async () => {
      const cams = await listCameras();
      const usedIds = new Set(slots.map((s) => s.select && s.select.value).filter(Boolean));
      const nextCam = cams.find((c) => !usedIds.has(c.deviceId));
      await addCameraSlot(nextCam ? nextCam.deviceId : null);
    });
    showMsg(`<div class="sub">Kamera ochilishi uchun turi (Sinf xonasi / Koridor) va xonani tanlang.</div>`);
  }

  function stopAllCameras() {
    slots.forEach((s) => {
      s.active = false;
      if (s.video.srcObject) s.video.srcObject.getTracks().forEach((t) => t.stop());
    });
  }

  async function scanSlot(slot) {
    if (!slot.active || !slot.started || !isSlotConfigured(slot) || slot.video.readyState < 2 || slot.video.videoWidth <= 0) return 0;

    const t0 = performance.now();
    const dets = await window.DavomatLiveness.detectFaces(slot.video, {
      minConfidence: 0.35,
      maxResults: 40,
      inputSize: 320,
    });
    const elapsed = performance.now() - t0;

    const tracks = slot.tracker.update(dets, slot.video);
    slot.tracker.drawOverlay(slot.canvas, slot.video, isMirrored(slot));
    slot.lastVisibleCount = dets.length;
    renderSlotBadge(slot);

    const camRoom = (IS_ADMIN && slot.roomInput) ? slot.roomInput.value.trim() : "";
    const camRole = (IS_ADMIN && slot.roleSelect) ? slot.roleSelect.value : "classroom";
    slot.tracker.setCameraRole(camRole);
    slot.tracker.setCameraKey(`${slot.title}|${camRole}|${camRoom}`);

    const spoofs = tracks.filter((t) => t.state === "spoof" && Date.now() - t.lastSeen < 600);
    if (dets.length === 0 && isSlotCameraBlocked(slot)) {
      slot.stage.className = "cam-stage warn";
      slot.miniMsg.textContent = "Kamera yopiq/qora ko'rinmoqda (parda yoki ruxsatni tekshiring)";
    } else if (dets.length === 0) {
      slot.stage.className = "cam-stage";
      slot.miniMsg.textContent = camRole === "corridor" ? "Koridor bo'sh..." : "Kamerada yuz yo'q...";
    } else if (spoofs.length > 0) {
      slot.stage.className = "cam-stage warn";
      slot.miniMsg.textContent = "Soxta / harakatsiz rasm aniqlandi!";
    } else {
      slot.stage.className = "cam-stage";
      slot.miniMsg.textContent = isStrictEnabled()
        ? `${dets.length} ta yuz · jonlilik tekshirilmoqda...`
        : `${dets.length} ta yuz · aniqlanmoqda...`;
    }

    if (IS_ADMIN && camRole === "classroom" && camRoom && PRESENCE_URL && !slot.pinging && Date.now() - slot.lastPingAt >= 10000) {
      slot.pinging = true;
      slot.lastPingAt = Date.now();
      const qs = new URLSearchParams({ room: camRoom, camera_name: slot.title, ping: "1" });
      fetch(`${PRESENCE_URL}?${qs.toString()}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((st) => {
          if (!slot.active || !st || !st.ok) return;
          slot.lastStats = st;
          renderSlotBadge(slot);
          if (st.schedule_closed) {
            clearFeed();
            return;
          }
          for (const ev of st.timeout_events || []) pushMovementFeed(ev);
          for (const ev of (st.recent_events || []).slice().reverse()) pushMovementFeed(ev);
        })
        .catch(() => {})
        .finally(() => { slot.pinging = false; });
    }

    if (slot.sending) return elapsed;
    const batch = slot.tracker.getPendingBatch(30);
    const sightings = slot.tracker.consumeSightings(15);
    const allItems = batch.concat(sightings);
    if (!allItems.length) return elapsed;

    slot.sending = true;
    postJson({
      items: allItems,
      strict: isStrictEnabled(),
      camera_room: camRoom,
      camera_name: slot.title,
      camera_role: camRole,
    })
      .then((resp) => {
        if (!slot.active) return;
        if (!resp || !resp.ok) {
          const errMsg = (resp && resp.error) || "Server xatosi";
          if (batch.length) {
            slot.tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: errMsg })));
          }
          slot.tracker.drawOverlay(slot.canvas, slot.video, isMirrored(slot));
          return;
        }
        if (resp.room_stats && camRole === "classroom") {
          slot.lastStats = resp.room_stats;
          renderSlotBadge(slot);
        }
        const results = resp.results || [];
        slot.tracker.applyResults(results);
        slot.tracker.drawOverlay(slot.canvas, slot.video, isMirrored(slot));

        for (const r of results) {
          if (r.ok && r.teacher && r.redirect) {
            showMsg(`<div class="name">Xush kelibsiz, ${esc(r.name)}!</div><div class="sub">Profil ochilmoqda...</div>`);
            stopAllCameras();
            window.location.href = r.redirect || PROFILE_URL;
            return;
          }
          if (r.movement && (r.movement.event === "left" || r.movement.event === "returned")) {
            pushMovementFeed(r.movement);
          }
          if (r.ok && r.teacher) {
            addFeedItem("info", r.name, `${slot.title} · Ustoz`, "Ustoz");
          } else if (r.ok && r.sight_only) {
            // Chiqish/qaytish hodisalarini pushMovementFeed ko'rsatadi
          } else if (r.ok) {
            const lesson = r.lesson_start ? ` · ${r.lesson_start}–${r.lesson_end}` : "";
            const dedupKey = r.student_id
              ? `${r.student_id}:${r.lesson_id || r.lesson_start || "daily"}`
              : null;
            if (!r.already && (!dedupKey || !seenFeedKeys.has(dedupKey))) {
              if (dedupKey) seenFeedKeys.add(dedupKey);
              countNew++;
              statNew.textContent = countNew;
              slot.stage.className = "cam-stage ok";
              addFeedItem("ok", r.name, `${slot.title} · ${r.group || "-"} · ${r.time}${lesson}`, "Keldi");
              if (!pinBusy) {
                showMsg(`<div class="name">${esc(r.name)} — Keldi</div><div class="sub">${esc(slot.title)} · ${esc(r.group || "")} · ${esc(r.time)}</div>`);
              }
            }
          } else if (r.wrong_room) {
            slot.stage.className = "cam-stage warn";
            const wrKey = `wr:${r.student_id}:${r.lesson_id || "0"}:${r.seen_room}`;
            if (!seenFeedKeys.has(wrKey)) {
              seenFeedKeys.add(wrKey);
              addFeedItem(
                "warn",
                r.name,
                `${slot.title} · Darsi ${r.expected_room} da · ${r.time || ""}`,
                `${r.seen_room} xonada`
              );
            }
            if (!pinBusy) {
              showMsg(`<div class="name">${esc(r.name)} — darsda yo'q (${esc(r.expected_room)})</div><div class="sub">${esc(r.seen_room)} xonadagi kamerada aniqlandi!</div>`);
            }
          } else if (r.spoof) {
            countSpoof++;
            statSpoof.textContent = countSpoof;
            addFeedItem("warn", "Soxta rasm urinishi", `${slot.title} · ${r.error || "Harakatsiz rasm"}`, "Rad etildi");
          } else if (r.error && !pinBusy) {
            showMsg(`<div class="name">${esc(r.error)}</div>` +
              (r.debug ? `<div class="sub">${esc(r.debug)}</div>` : ""));
          }
        }
      })
      .catch(() => {
        if (!slot.active) return;
        slot.tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: "Tarmoq xatosi" })));
        slot.tracker.drawOverlay(slot.canvas, slot.video, isMirrored(slot));
      })
      .finally(() => {
        slot.sending = false;
      });
    return elapsed;
  }

  // Barcha faol kameralarni navbatma-navbat uzluksiz skanerlash
  while (true) {
    if (document.activeElement !== pinInput) {
      const snapshot = slots.slice();
      for (const slot of snapshot) {
        try {
          await scanSlot(slot);
        } catch (e) {
          console.error(`${slot.title} skaner xatosi:`, e);
        }
      }
    }
    await sleep(50);
  }
})();

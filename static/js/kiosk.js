// Ko'p yuzli davomat kioski: bir vaqtda ko'plab talabalarni ajratish va soxta rasmdan himoya
(async () => {
  const MODEL_URL = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api@1.7.12/model/";
  const cfg = document.getElementById("cfg").dataset;
  const PROFILE_URL = cfg.profileUrl;
  const CHECKIN_URL = cfg.checkinUrl;

  const video = document.getElementById("video");
  const overlay = document.getElementById("overlay");
  const stage = video.closest(".cam-stage");
  const msg = document.getElementById("msg");
  const camSelect = document.getElementById("camSelect");
  const camRetryBtn = document.getElementById("camRetryBtn");
  const strictToggle = document.getElementById("strictToggle");
  const mirrorToggle = document.getElementById("mirrorToggle");
  const feedEl = document.getElementById("feed");
  const statNew = document.getElementById("statNew");
  const statSpoof = document.getElementById("statSpoof");
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let pinBusy = false;
  let sendingBatch = false;
  let countNew = 0, countSpoof = 0;
  const seenFeedKeys = new Set();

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

  function showMsg(kind, html) {
    stage.className = "cam-stage" + (kind ? " " + kind : "");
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
    while (feedEl.children.length > 40) {
      feedEl.lastElementChild.remove();
    }
  }

  async function postJson(payload) {
    const res = await fetch(CHECKIN_URL, {
      method: "POST",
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

  // PIN bilan kirish (yuz modeliga bog'liq emas)
  const pinInput = document.getElementById("pin");
  async function submitPin() {
    const pin = pinInput.value.trim();
    if (!pin || pinBusy) return;
    pinInput.value = "";
    pinBusy = true;
    try {
      const data = await postJson({ pin });
      if (!data.ok) {
        showMsg("err", `<div class="name">${esc(data.error || "Xato")}</div>`);
      } else {
        const lesson = data.lesson_start ? ` · dars ${data.lesson_start}–${data.lesson_end}` : "";
        showMsg("ok", `<div class="name">${esc(data.name)}</div><div class="sub">${data.already ? "Avval belgilangan" : "Davomat belgilandi"} · ${esc(data.time)}${esc(lesson)}</div>`);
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
      showMsg("err", `<div class="name">Tarmoq xatosi</div>`);
    }
    await sleep(3000);
    pinBusy = false;
  }
  document.getElementById("pinBtn").addEventListener("click", submitPin);
  pinInput.addEventListener("keydown", (e) => { if (e.key === "Enter") submitPin(); });

  // Kamera boshqaruvi
  async function startCamera(deviceId) {
    if (video.srcObject) {
      video.srcObject.getTracks().forEach((t) => t.stop());
    }
    const videoConstraints = {
      width: { ideal: 1280 },
      height: { ideal: 720 },
    };
    if (deviceId) {
      videoConstraints.deviceId = { exact: deviceId };
    } else {
      videoConstraints.facingMode = "user";
    }
    video.srcObject = await navigator.mediaDevices.getUserMedia({ video: videoConstraints });
    try { await video.play(); } catch (e) {}
    for (let i = 0; i < 50 && !(video.videoWidth > 0 && video.readyState >= 2); i++) await sleep(100);
  }

  async function populateCameras() {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const cams = devices.filter((d) => d.kind === "videoinput");
      const activeTrack = video.srcObject && video.srcObject.getVideoTracks()[0];
      const activeId = activeTrack && activeTrack.getSettings ? activeTrack.getSettings().deviceId : "";
      camSelect.innerHTML = "";
      if (!cams.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "Kamera topilmadi";
        camSelect.appendChild(opt);
        return;
      }
      cams.forEach((c, idx) => {
        const opt = document.createElement("option");
        opt.value = c.deviceId;
        opt.textContent = c.label || `Kamera ${idx + 1}`;
        if (activeId && c.deviceId === activeId) opt.selected = true;
        camSelect.appendChild(opt);
      });
    } catch (e) {}
  }

  // Kamera yopilgan (shutter / Fn tugmasi / antivirus bloki) bo'lsa ogohlantirish
  const probeCanvas = document.createElement("canvas");
  probeCanvas.width = 24;
  probeCanvas.height = 24;
  const probeCtx = probeCanvas.getContext("2d", { willReadFrequently: true });
  let prevProbe = null;
  let frozenBlackTicks = 0;

  function isCameraBlockedOrFrozen() {
    if (!video.videoWidth || video.readyState < 2) return false;
    probeCtx.drawImage(video, 0, 0, 24, 24);
    const data = probeCtx.getImageData(0, 0, 24, 24).data;
    let darkCount = 0;
    let diffSum = 0;
    const curr = new Uint8Array(24 * 24);
    for (let i = 0, j = 0; i < curr.length; i++, j += 4) {
      const lum = (data[j] * 77 + data[j + 1] * 150 + data[j + 2] * 29) >> 8;
      curr[i] = lum;
      if (lum < 15) darkCount++;
      if (prevProbe) diffSum += Math.abs(lum - prevProbe[i]);
    }
    const avgDiff = prevProbe ? diffSum / curr.length : 10;
    prevProbe = curr;
    if (darkCount / curr.length > 0.72 && avgDiff < 1.2) {
      frozenBlackTicks++;
    } else {
      frozenBlackTicks = 0;
    }
    return frozenBlackTicks >= 5;
  }

  mirrorToggle.addEventListener("change", () => {
    video.classList.toggle("mirrored", mirrorToggle.checked);
  });

  // Modellarni yuklash
  try {
    await faceapi.nets.ssdMobilenetv1.loadFromUri(MODEL_URL);
    await faceapi.nets.faceLandmark68Net.loadFromUri(MODEL_URL);
    await faceapi.nets.faceRecognitionNet.loadFromUri(MODEL_URL);
    await startCamera();
    await populateCameras();
  } catch (e) {
    showMsg("err", `<div class="name">Kamera yoki modellar ishlamadi</div><div class="sub">${esc(e.message)}. PIN bilan kiring.</div>`);
    return;
  }

  const tracker = new window.DavomatLiveness.FaceTracker({
    strict: strictToggle.checked,
    retryMs: 3000,
  });

  strictToggle.addEventListener("change", () => {
    tracker.setStrict(strictToggle.checked);
  });

  camSelect.addEventListener("change", async () => {
    try {
      frozenBlackTicks = 0;
      prevProbe = null;
      await startCamera(camSelect.value);
      tracker.reset();
    } catch (e) {
      showMsg("err", `<div class="name">Kamerani almashtirib bo'lmadi</div>`);
    }
  });

  if (camRetryBtn) {
    camRetryBtn.addEventListener("click", async () => {
      try {
        frozenBlackTicks = 0;
        prevProbe = null;
        await startCamera(camSelect.value || null);
        await populateCameras();
        tracker.reset();
      } catch (e) {
        showMsg("err", `<div class="name">Kamerani qayta ulab bo'lmadi</div>`);
      }
    });
  }

  showMsg("", `<div class="sub">Kamera tayyor. Talabalar oqimi kuzatilmoqda...</div>`);

  const detOpts = new faceapi.SsdMobilenetv1Options({ minConfidence: 0.35, maxResults: 60 });

  // Uzluksiz ko'p yuzli skaner (to'xtab qolmaydi)
  while (true) {
    if (document.activeElement !== pinInput && video.readyState >= 2 && video.videoWidth > 0) {
      try {
        const dets = await faceapi
          .detectAllFaces(video, detOpts)
          .withFaceLandmarks()
          .withFaceDescriptors();

        const tracks = tracker.update(dets, video);
        tracker.drawOverlay(overlay, video, mirrorToggle.checked);

        if (!pinBusy) {
          const spoofs = tracks.filter((t) => t.state === "spoof" && Date.now() - t.lastSeen < 600);
          if (dets.length === 0 && isCameraBlockedOrFrozen()) {
            showMsg(
              "warn",
              `<div class="name">Kamera tasviri yopiq ko'rinmoqda</div>` +
              `<div class="sub">Noutbukdagi kamera pardasi (shutter), Fn kamera tugmasi, Windows kamera maxfiyligi yoki antivirus (Kaspersky/ESET) blokini tekshiring, yoki yuqoridan boshqa kamerani tanlang.</div>`
            );
          } else if (dets.length === 0) {
            showMsg("", `<div class="sub">Kamerada yuz yo'q. Talabalar kamera qarshisidan o'tishi mumkin...</div>`);
          } else if (spoofs.length > 0) {
            showMsg("warn", `<div class="name">Soxta / harakatsiz rasm aniqlandi!</div><div class="sub">Iltimos, jonli yuz ko'rsating (ko'zingizni pirpirating).</div>`);
          } else {
            showMsg("", `<div class="sub">Kadrda ${dets.length} ta yuz aniqlandi · avtomatik tekshirilmoqda...</div>`);
          }
        }

        if (!sendingBatch) {
          const batch = tracker.getPendingBatch(30);
          if (batch.length > 0) {
            sendingBatch = true;
            postJson({ items: batch, strict: strictToggle.checked })
              .then((resp) => {
                if (!resp || !resp.ok) {
                  tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: (resp && resp.error) || "Server xatosi" })));
                  tracker.drawOverlay(overlay, video, mirrorToggle.checked);
                  return;
                }
                const results = resp.results || [];
                tracker.applyResults(results);
                tracker.drawOverlay(overlay, video, mirrorToggle.checked);

                for (const r of results) {
                  if (r.ok && r.teacher && r.redirect) {
                    showMsg("ok", `<div class="name">Xush kelibsiz, ${esc(r.name)}!</div><div class="sub">Profil ochilmoqda...</div>`);
                    if (video.srcObject) video.srcObject.getTracks().forEach((t) => t.stop());
                    window.location.href = r.redirect || PROFILE_URL;
                    return;
                  }
                  if (r.ok && r.teacher) {
                    addFeedItem("info", r.name, "Ustoz", "Ustoz");
                  } else if (r.ok) {
                    const lesson = r.lesson_start ? ` · ${r.lesson_start}–${r.lesson_end}` : "";
                    const dedupKey = r.student_id
                      ? `${r.student_id}:${r.lesson_id || r.lesson_start || "daily"}`
                      : null;
                    if (!r.already && (!dedupKey || !seenFeedKeys.has(dedupKey))) {
                      if (dedupKey) seenFeedKeys.add(dedupKey);
                      countNew++;
                      statNew.textContent = countNew;
                      addFeedItem("ok", r.name, `${r.group || "-"} · ${r.time}${lesson}`, "Keldi");
                      showMsg("ok", `<div class="name">${esc(r.name)} — Keldi</div><div class="sub">${esc(r.group || "")} · ${esc(r.time)}</div>`);
                    }
                  } else if (r.spoof) {
                    countSpoof++;
                    statSpoof.textContent = countSpoof;
                    addFeedItem("warn", "Soxta rasm urinishi", r.error || "Harakatsiz rasm", "Rad etildi");
                  } else if (r.error) {
                    showMsg("err", `<div class="name">${esc(r.error)}</div>` +
                      (r.debug ? `<div class="sub">${esc(r.debug)}</div>` : ""));
                  }
                }
              })
              .catch(() => {
                tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: "Tarmoq xatosi" })));
                tracker.drawOverlay(overlay, video, mirrorToggle.checked);
              })
              .finally(() => {
                sendingBatch = false;
              });
          }
        }
      } catch (e) {
        console.error("Video skaner xatosi:", e);
      }
    }
    await sleep(60);
  }
})();

// Ustoz/admin uchun video davomat (jonli ko'p yuzli kamera + video fayl tahlili)
(async () => {
  const MODEL_URL = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api@1.7.12/model/";
  const PROCESS_URL = document.getElementById("vcfg").dataset.processUrl;
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;

  const groupSelect = document.getElementById("groupSelect");
  const modeCamBtn = document.getElementById("modeCamBtn");
  const modeFileBtn = document.getElementById("modeFileBtn");
  const strictWrap = document.getElementById("strictWrap");
  const strictCheck = document.getElementById("strictCheck");

  const camPanel = document.getElementById("camPanel");
  const startCamBtn = document.getElementById("startCamBtn");
  const stopCamBtn = document.getElementById("stopCamBtn");
  const camDeviceSelect = document.getElementById("camDeviceSelect");
  const camMirrorCheck = document.getElementById("camMirrorCheck");
  const camStatus = document.getElementById("camStatus");
  const camVideo = document.getElementById("camVideo");
  const camOverlay = document.getElementById("camOverlay");

  const filePanel = document.getElementById("filePanel");
  const videoFileInput = document.getElementById("videoFileInput");
  const scanVideoBtn = document.getElementById("scanVideoBtn");
  const fileStatus = document.getElementById("fileStatus");
  const fileVideo = document.getElementById("fileVideo");
  const fileOverlay = document.getElementById("fileOverlay");

  const statNewEl = document.getElementById("vStatNew");
  const statAlreadyEl = document.getElementById("vStatAlready");
  const statSpoofEl = document.getElementById("vStatSpoof");
  const resultsBody = document.getElementById("vResultsBody");

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let statNew = 0, statAlready = 0, statSpoof = 0;
  let camRunning = false;
  let sendingCam = false;
  let modelsLoaded = false;
  let fileObjectUrl = null;
  const recordedStudents = new Set();

  function esc(t) {
    const d = document.createElement("div");
    d.textContent = t == null ? "" : t;
    return d.innerHTML;
  }

  function appendResultRow(r) {
    if (resultsBody.querySelector("td[colspan]")) {
      resultsBody.innerHTML = "";
    }
    const tr = document.createElement("tr");
    let badge = "";
    if (r.ok) {
      if (r.student_id && recordedStudents.has(r.student_id)) return;
      if (r.student_id) recordedStudents.add(r.student_id);
      if (r.already) {
        statAlready++;
        statAlreadyEl.textContent = statAlready;
        badge = `<span class="muted">Avval o'tgan</span>`;
      } else {
        statNew++;
        statNewEl.textContent = statNew;
        badge = `<span class="ok">Keldi</span>`;
      }
      tr.innerHTML =
        `<td>${esc(r.name)}</td>` +
        `<td>${esc(r.group || "-")}</td>` +
        `<td>${esc(r.time || "-")}</td>` +
        `<td>${badge}</td>`;
    } else if (r.spoof) {
      statSpoof++;
      statSpoofEl.textContent = statSpoof;
      tr.innerHTML =
        `<td colspan="3" class="txt-excused">${esc(r.error || "Soxta rasm aniqlandi")}</td>` +
        `<td><strong class="txt-excused">Rad etildi</strong></td>`;
    } else if (r.error && r.error !== "Tanilmadi") {
      tr.innerHTML =
        `<td colspan="3" class="txt-absent">${esc(r.error)}</td>` +
        `<td><span class="txt-absent">Xato</span></td>`;
    } else {
      return;
    }
    resultsBody.prepend(tr);
  }

  async function ensureModels(statusEl) {
    if (modelsLoaded) return;
    statusEl.textContent = "Yuz tanish modellari yuklanmoqda...";
    await faceapi.nets.ssdMobilenetv1.loadFromUri(MODEL_URL);
    await faceapi.nets.faceLandmark68Net.loadFromUri(MODEL_URL);
    await faceapi.nets.faceRecognitionNet.loadFromUri(MODEL_URL);
    modelsLoaded = true;
  }

  async function postBatch(payload) {
    const res = await fetch(PROCESS_URL, {
      method: "POST",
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

  // Rejim almashtirish
  modeCamBtn.addEventListener("click", () => {
    camPanel.hidden = false;
    filePanel.hidden = true;
    strictWrap.hidden = false;
    modeCamBtn.classList.add("primary");
    modeFileBtn.classList.remove("primary");
  });

  modeFileBtn.addEventListener("click", () => {
    stopCamera();
    camPanel.hidden = true;
    filePanel.hidden = false;
    strictWrap.hidden = true;
    modeFileBtn.classList.add("primary");
    modeCamBtn.classList.remove("primary");
  });

  // --- JONLI KAMERA REJIMI ---
  const tracker = new window.DavomatLiveness.FaceTracker({
    strict: strictCheck.checked,
    cooldownMs: 45000,
    retryMs: 3000,
  });
  strictCheck.addEventListener("change", () => tracker.setStrict(strictCheck.checked));

  function stopCamera() {
    camRunning = false;
    startCamBtn.disabled = false;
    stopCamBtn.disabled = true;
    if (camVideo.srcObject) {
      camVideo.srcObject.getTracks().forEach((t) => t.stop());
      camVideo.srcObject = null;
    }
    const ctx = camOverlay.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, camOverlay.width, camOverlay.height);
    camStatus.textContent = "To'xtatildi";
  }

  async function startCamera(deviceId) {
    stopCamera();
    try {
      await ensureModels(camStatus);
      const videoCfg = { width: { ideal: 1280 }, height: { ideal: 720 } };
      if (deviceId) videoCfg.deviceId = { exact: deviceId };
      else videoCfg.facingMode = "environment";

      camVideo.srcObject = await navigator.mediaDevices.getUserMedia({ video: videoCfg });
      try { await camVideo.play(); } catch (e) {}
      for (let i = 0; i < 50 && !(camVideo.videoWidth > 0 && camVideo.readyState >= 2); i++) await sleep(100);

      const devices = await navigator.mediaDevices.enumerateDevices();
      const cams = devices.filter((d) => d.kind === "videoinput");
      if (cams.length > 1) {
        camDeviceSelect.hidden = false;
        const prev = camDeviceSelect.value;
        camDeviceSelect.innerHTML = "";
        cams.forEach((c, i) => {
          const opt = document.createElement("option");
          opt.value = c.deviceId;
          opt.textContent = c.label || `Kamera ${i + 1}`;
          camDeviceSelect.appendChild(opt);
        });
        if (prev) camDeviceSelect.value = prev;
      }

      camRunning = true;
      startCamBtn.disabled = true;
      stopCamBtn.disabled = false;
      tracker.reset();
      camStatus.textContent = "Kamera ishlamoqda — talabalar avtomatik belgilanmoqda...";
      runCameraLoop();
    } catch (e) {
      camStatus.textContent = "Xato: " + e.message;
    }
  }

  if (camMirrorCheck) {
    camMirrorCheck.addEventListener("change", () => {
      camVideo.classList.toggle("mirrored", camMirrorCheck.checked);
    });
  }

  async function runCameraLoop() {
    const detOpts = new faceapi.SsdMobilenetv1Options({ minConfidence: 0.35, maxResults: 60 });
    let lastServerMsg = "";
    while (camRunning) {
      const mirror = camMirrorCheck ? camMirrorCheck.checked : false;
      if (camVideo.readyState >= 2 && camVideo.videoWidth > 0) {
        try {
          const dets = await faceapi
            .detectAllFaces(camVideo, detOpts)
            .withFaceLandmarks()
            .withFaceDescriptors();

          tracker.update(dets, camVideo);
          tracker.drawOverlay(camOverlay, camVideo, mirror);
          camStatus.textContent = dets.length
            ? `Kadrda ${dets.length} ta yuz` + (lastServerMsg ? ` · ${lastServerMsg}` : "")
            : "Yuzlar kutilmoqda..." + (lastServerMsg ? ` · ${lastServerMsg}` : "");

          if (!sendingCam) {
            const batch = tracker.getPendingBatch(35);
            if (batch.length > 0) {
              sendingCam = true;
              postBatch({
                source: "camera",
                group_id: groupSelect.value,
                strict: strictCheck.checked,
                items: batch,
              })
                .then((resp) => {
                  if (!resp || !resp.ok) {
                    const errMsg = (resp && resp.error) || "Server xatosi";
                    lastServerMsg = errMsg;
                    tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: errMsg })));
                    tracker.drawOverlay(camOverlay, camVideo, mirror);
                    return;
                  }
                  const results = resp.results || [];
                  tracker.applyResults(results);
                  tracker.drawOverlay(camOverlay, camVideo, mirror);
                  results.forEach(appendResultRow);
                  if (results.length) {
                    const first = results[0];
                    if (first.ok) {
                      lastServerMsg = `${first.name} (${first.already ? "avval o'tgan" : "keldi"})`;
                    } else {
                      lastServerMsg = first.error || "Tanilmadi";
                    }
                  }
                })
                .catch(() => {
                  lastServerMsg = "Tarmoq xatosi";
                  tracker.applyResults(batch.map((b) => ({ track_id: b.track_id, ok: false, error: "Tarmoq xatosi" })));
                  tracker.drawOverlay(camOverlay, camVideo, mirror);
                })
                .finally(() => {
                  sendingCam = false;
                });
            }
          }
        } catch (e) {
          console.error(e);
        }
      }
      await sleep(60);
    }
  }

  startCamBtn.addEventListener("click", () => startCamera(camDeviceSelect.value || null));
  stopCamBtn.addEventListener("click", stopCamera);
  camDeviceSelect.addEventListener("change", () => {
    if (camRunning) startCamera(camDeviceSelect.value);
  });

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
      const clusters = []; // { id, avgDesc, count }
      const detOpts = new faceapi.SsdMobilenetv1Options({ minConfidence: 0.45, maxResults: 40 });
      let trackSeq = 1;

      for (let t = 0; t <= duration; t += stepSec) {
        const pct = Math.min(100, Math.round((t / duration) * 100));
        fileStatus.textContent = `Tahlil qilinmoqda: ${pct}% (${clusters.length} ta noyob yuz topildi)`;
        await seekTo(fileVideo, Math.min(t, Math.max(0, duration - 0.05)));

        const dets = await faceapi
          .detectAllFaces(fileVideo, detOpts)
          .withFaceLandmarks()
          .withFaceDescriptors();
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

      // 150 tadan bo'laklab yuborish (100+ talaba uchun)
      for (let i = 0; i < items.length; i += 100) {
        const chunk = items.slice(i, i + 100);
        const resp = await postBatch({
          source: "video_file",
          group_id: groupSelect.value,
          items: chunk,
        });
        if (resp && resp.ok) {
          (resp.results || []).forEach(appendResultRow);
        }
      }
      fileStatus.textContent = `Tahlil tugadi: ${validClusters.length} ta noyob yuz tekshirildi.`;
    } catch (e) {
      fileStatus.textContent = "Xato: " + e.message;
    } finally {
      scanVideoBtn.disabled = false;
      videoFileInput.disabled = false;
    }
  });
})();

// Ustoz: yuz va jonlilik tekshiruvi orqali kirish
(async () => {
  const MODEL_URL = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api@1.7.12/model/";
  const cfg = document.getElementById("cfg").dataset;
  const CHECKIN_URL = cfg.checkinUrl;
  const video = document.getElementById("video");
  const statusEl = document.getElementById("status");
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  try {
    await faceapi.nets.ssdMobilenetv1.loadFromUri(MODEL_URL);
    await faceapi.nets.faceLandmark68Net.loadFromUri(MODEL_URL);
    await faceapi.nets.faceRecognitionNet.loadFromUri(MODEL_URL);
    video.srcObject = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } });
    try { await video.play(); } catch (e) {}
  } catch (e) {
    statusEl.textContent = "Kamera yoki modellarni yuklab bo'lmadi: " + e.message;
    return;
  }

  const tracker = new window.DavomatLiveness.FaceTracker({ strict: false, retryMs: 2500 });
  statusEl.textContent = "Kameraga qarang va ko'zingizni pirpirating...";

  while (true) {
    try {
      const det = await faceapi
        .detectSingleFace(video, new faceapi.SsdMobilenetv1Options({ minConfidence: 0.40 }))
        .withFaceLandmarks()
        .withFaceDescriptor();

      if (det) {
        const tracks = tracker.update([det], video);
        const batch = tracker.getPendingBatch(1);
        if (batch.length > 0) {
          const item = batch[0];
          const res = await fetch(CHECKIN_URL, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
            body: JSON.stringify({
              descriptor: item.descriptor,
              liveness: item.liveness,
              teacher_only: true,
            }),
          });
          const data = await res.json();
          tracker.applyResults([{ track_id: item.track_id, ...data }]);

          if (data.ok && data.teacher) {
            statusEl.style.color = "#12805c";
            statusEl.textContent = "Xush kelibsiz, " + data.name + "!";
            video.srcObject.getTracks().forEach((t) => t.stop());
            window.location.href = data.redirect;
            return;
          }
          statusEl.style.color = data.spoof ? "#b45309" : "";
          statusEl.textContent = data.error || "Tanilmadi";
        } else if (tracks[0]) {
          statusEl.style.color = tracks[0].state === "spoof" ? "#b45309" : "";
          statusEl.textContent = tracks[0].label;
        }
      } else {
        statusEl.style.color = "";
        statusEl.textContent = "Yuz topilmadi, kameraga qarang...";
      }
    } catch (e) {
      statusEl.textContent = "Xato: " + e.message;
    }
    await sleep(70);
  }
})();

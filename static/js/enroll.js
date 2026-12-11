// Yuz kiritish (o'quvchi va ustoz): data-* qiymatlari #cfg elementidan o'qiladi
// Ikki yo'l: kamera orqali yoki rasm yuklash orqali (enroll_upload.js "enroll:photo" hodisasini yuboradi)
(async () => {
const MODEL_URL = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api@1.7.12/model/";
const cfg = document.getElementById("cfg").dataset;
const SAVE_URL = cfg.saveUrl;
const DONE_URL = cfg.doneUrl;
const IS_STUDENT = cfg.isStudent === "1";
const SAMPLES = 5;

const video = document.getElementById("video");
const msg = document.getElementById("msg");
const btn = document.getElementById("btn");
const photoBtn = document.getElementById("photoBtn");
const upMsg = document.getElementById("upMsg");
const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const say = (t, cls) => { msg.textContent = t; video.className = cls || ""; };
const upSay = (t, isErr) => {
  if (!upMsg) return;
  upMsg.textContent = t;
  upMsg.style.color = isErr ? "#b42318" : "";
};
const cameraOn = () => !!video.srcObject;
let busy = false;

// Modellar bir marta yuklanadi, kamera ham, rasm ham shundan foydalanadi
const modelsReady = (async () => {
  await faceapi.nets.ssdMobilenetv1.loadFromUri(MODEL_URL);
  await faceapi.nets.faceLandmark68Net.loadFromUri(MODEL_URL);
  await faceapi.nets.faceRecognitionNet.loadFromUri(MODEL_URL);
})();
modelsReady.catch(() => {});

function stopCamera() {
  if (video.srcObject) video.srcObject.getTracks().forEach((t) => t.stop());
}

// Serverga saqlash: kamera va rasm uchun umumiy
async function save(descriptor, photoBlob) {
  const fd = new FormData();
  fd.append("descriptor", JSON.stringify(descriptor));
  if (IS_STUDENT && photoBlob) fd.append("photo", photoBlob, "face.jpg");
  try {
    const res = await fetch(SAVE_URL, { method: "POST", headers: { "X-CSRFToken": csrf }, body: fd });
    const data = await res.json();
    if (data.ok) return { ok: true };
    return { ok: false, error: data.error || "Saqlashda xato" };
  } catch (e) {
    return { ok: false, error: "Tarmoq xatosi" };
  }
}

function snapshot() {
  const c = document.createElement("canvas");
  c.width = video.videoWidth;
  c.height = video.videoHeight;
  c.getContext("2d").drawImage(video, 0, 0);
  return new Promise((res) => c.toBlob(res, "image/jpeg", 0.85));
}

// Yuklangan rasmni kichraytirib JPEG qiladi (serverga katta fayl yuborilmasin)
function imageToBlob(img, maxSide) {
  const w = img.naturalWidth, h = img.naturalHeight;
  const k = Math.min(1, maxSide / Math.max(w, h));
  const c = document.createElement("canvas");
  c.width = Math.round(w * k);
  c.height = Math.round(h * k);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return new Promise((res) => c.toBlob(res, "image/jpeg", 0.85));
}

// --- Rasm yuklash yo'li ---
document.addEventListener("enroll:photo", async (e) => {
  if (busy) return;
  busy = true;
  if (photoBtn) photoBtn.disabled = true;
  btn.disabled = true;
  const reenable = () => {
    busy = false;
    if (photoBtn) photoBtn.disabled = false;
    if (cameraOn()) btn.disabled = false;
  };
  try {
    upSay("Rasm tekshirilmoqda...");
    await modelsReady;
    const img = e.detail.image;
    if (!img.complete) await new Promise((r) => img.addEventListener("load", r, { once: true }));

    const dets = await faceapi
      .detectAllFaces(img, new faceapi.SsdMobilenetv1Options({ minConfidence: 0.5 }))
      .withFaceLandmarks()
      .withFaceDescriptors();

    if (dets.length === 0) {
      upSay("Rasmda yuz topilmadi. Yuz aniq va to'g'ri qaragan rasm tanlang.", true);
      return reenable();
    }
    if (dets.length > 1) {
      upSay("Rasmda bir nechta yuz bor. Faqat bitta odam tushgan rasm tanlang.", true);
      return reenable();
    }

    const blob = IS_STUDENT ? await imageToBlob(img, 1024) : null;
    upSay("Saqlanmoqda...");
    const r = await save(Array.from(dets[0].descriptor), blob);
    if (r.ok) {
      upSay("Saqlandi!");
      stopCamera();
      await sleep(1200);
      window.location.href = DONE_URL;
    } else {
      upSay(r.error, true);
      reenable();
    }
  } catch (err) {
    upSay("Xato: " + err.message, true);
    reenable();
  }
});

// --- Kamera yo'li ---
try {
  await modelsReady;
} catch (e) {
  say("Modellarni yuklab bo'lmadi: " + e.message, "err");
  return;
}
try {
  video.srcObject = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } });
} catch (e) {
  say("Kamera ishlamadi: " + e.message + ". Rasm yuklash orqali davom eting.", "err");
}
if (cameraOn()) {
  say("Kameraga to'g'ri qarang va tugmani bosing.");
  btn.disabled = busy;
}

async function detect() {
  return faceapi
    .detectSingleFace(video, new faceapi.SsdMobilenetv1Options({ minConfidence: 0.5 }))
    .withFaceLandmarks()
    .withFaceDescriptor();
}

btn.addEventListener("click", async () => {
  if (busy) return;
  busy = true;
  btn.disabled = true;
  if (photoBtn) photoBtn.disabled = true;
  const reenable = () => {
    busy = false;
    btn.disabled = false;
    if (photoBtn && document.getElementById("photoInput").files.length) photoBtn.disabled = false;
  };
  const descs = [];
  let tries = 0;
  while (descs.length < SAMPLES && tries < 40) {
    tries++;
    say("Suratga olinmoqda... " + descs.length + "/" + SAMPLES);
    try {
      const det = await detect();
      if (det) descs.push(Array.from(det.descriptor));
    } catch (e) {}
    await sleep(400);
  }
  if (descs.length < 3) {
    say("Yuz aniq topilmadi. Yorug'roq joyda, kameraga to'g'ri qarang.", "err");
    return reenable();
  }
  // bir nechta suratning o'rtachasi aniqroq tanishni beradi
  const avg = new Array(128).fill(0);
  for (const d of descs) {
    for (let i = 0; i < 128; i++) avg[i] += d[i] / descs.length;
  }

  const blob = IS_STUDENT ? await snapshot() : null;
  const r = await save(avg, blob);
  if (r.ok) {
    say("Saqlandi!", "ok");
    stopCamera();
    await sleep(1200);
    window.location.href = DONE_URL;
  } else {
    say(r.error, "err");
    reenable();
  }
});
})();
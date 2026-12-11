(function () {
  var input = document.getElementById('photoInput');
  var btn = document.getElementById('photoBtn');
  var img = document.getElementById('preview');
  var wrap = document.getElementById('previewWrap');
  var msg = document.getElementById('upMsg');
  var MAX_MB = 8;
  var currentUrl = null;

  if (!input || !btn) return;

  input.addEventListener('change', function () {
    msg.textContent = '';
    btn.disabled = true;
    var file = input.files && input.files[0];
    if (!file) { wrap.style.display = 'none'; return; }
    if (!file.type.startsWith('image/')) {
      msg.textContent = 'Faqat rasm fayli tanlang.';
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      msg.textContent = 'Rasm juda katta (maks. ' + MAX_MB + ' MB).';
      return;
    }
    if (currentUrl) URL.revokeObjectURL(currentUrl);
    currentUrl = URL.createObjectURL(file);
    img.src = currentUrl;
    wrap.style.display = 'block';
    btn.disabled = false;
  });

  btn.addEventListener('click', function () {
    var file = input.files && input.files[0];
    if (!file) return;
    msg.textContent = 'Rasm tekshirilmoqda...';
    document.dispatchEvent(new CustomEvent('enroll:photo', {
      detail: { file: file, image: img }
    }));
  });
})();
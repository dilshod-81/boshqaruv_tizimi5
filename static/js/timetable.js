(function () {
  var form = document.getElementById("tt-filter-form");
  if (form) {
    var selects = form.querySelectorAll("select");
    selects.forEach(function (sel) {
      sel.addEventListener("change", function () {
        form.submit();
      });
    });
  }

  var printBtn = document.getElementById("tt-print-btn");
  if (printBtn) {
    printBtn.addEventListener("click", function () {
      window.print();
    });
  }

  var sheet = document.getElementById("tt-sheet");
  var zoomOutBtn = document.getElementById("tt-zoom-out");
  var zoomInBtn = document.getElementById("tt-zoom-in");
  var zoomLabel = document.getElementById("tt-zoom-label");
  var levels = [80, 90, 100, 110, 120];
  var idx = 2; // 100%

  function applyZoom() {
    if (!sheet) return;
    levels.forEach(function (lvl) {
      sheet.classList.remove("tt-zoom-" + lvl);
    });
    sheet.classList.add("tt-zoom-" + levels[idx]);
    if (zoomLabel) zoomLabel.textContent = levels[idx] + "%";
    if (zoomOutBtn) zoomOutBtn.disabled = idx === 0;
    if (zoomInBtn) zoomInBtn.disabled = idx === levels.length - 1;
  }

  if (zoomOutBtn) {
    zoomOutBtn.addEventListener("click", function () {
      if (idx > 0) { idx -= 1; applyZoom(); }
    });
  }
  if (zoomInBtn) {
    zoomInBtn.addEventListener("click", function () {
      if (idx < levels.length - 1) { idx += 1; applyZoom(); }
    });
  }
  applyZoom();
})();

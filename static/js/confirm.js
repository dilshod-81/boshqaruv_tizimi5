// Inline onsubmit="return confirm(...)" o'rniga CSP-mos tasdiqlash
document.addEventListener("submit", function (e) {
  var msg = e.target && e.target.getAttribute("data-confirm");
  if (msg && !window.confirm(msg)) {
    e.preventDefault();
  }
});

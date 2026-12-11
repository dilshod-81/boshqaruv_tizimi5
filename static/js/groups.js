(function () {
  var tabs = document.querySelectorAll('#group-tabs .tab');
  var cards = document.querySelectorAll('.group-card');

  function show(id) {
    cards.forEach(function (c) { c.hidden = (c.id !== id); });
    tabs.forEach(function (t) { t.classList.toggle('active', t.dataset.target === id); });
    try { localStorage.setItem('activeGroup', id); } catch (e) {}
  }

  tabs.forEach(function (t) {
    t.addEventListener('click', function () { show(t.dataset.target); });
  });

  var saved = null;
  try { saved = localStorage.getItem('activeGroup'); } catch (e) {}
  if (!saved || !document.getElementById(saved)) {
    saved = tabs.length ? tabs[0].dataset.target : null;
  }
  if (saved) show(saved);
})();
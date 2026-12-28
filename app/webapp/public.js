/* Public cycle page: switch weeks in place without reloading or sudden scroll jumps. */
(function () {
  'use strict';
  var reduceMotion = false;
  try {
    reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch (_) {}

  function panels() {
    return Array.prototype.slice.call(document.querySelectorAll('[data-week-panel]'));
  }

  function scrollToWeek(stage) {
    if (!stage) return;
    var rect = stage.getBoundingClientRect();
    var top = rect.top + (window.pageYOffset || document.documentElement.scrollTop || 0);
    var visible = rect.top >= 0 && rect.top < window.innerHeight * 0.65;
    if (visible) return; /* already in view: keep the viewport steady */
    try {
      window.scrollTo({ top: Math.max(0, top - 10), behavior: reduceMotion ? 'auto' : 'smooth' });
    } catch (_) {
      window.scrollTo(0, Math.max(0, top - 10));
    }
  }

  function showWeek(n, scroll) {
    var list = panels();
    if (!list.length) return false;
    var found = false;
    list.forEach(function (panel) {
      var on = panel.getAttribute('data-week-panel') === String(n);
      if (on) {
        found = true;
        if (panel.hidden) {
          panel.hidden = false;
          if (!reduceMotion) {
            panel.style.animation = 'none';
            void panel.offsetWidth;
            panel.style.animation = '';
          }
        }
      } else {
        panel.hidden = true;
      }
    });
    if (!found) return false;
    document.querySelectorAll('[data-week-link]').forEach(function (link) {
      var on = link.getAttribute('data-week-link') === String(n);
      var isStep = link.classList.contains('week-step');
      if (isStep) return;
      link.classList.toggle('active', on);
      if (on) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    });
    try {
      history.replaceState(null, '', '?w=' + encodeURIComponent(n));
    } catch (_) {}
    if (scroll) scrollToWeek(document.getElementById('week'));
    return true;
  }

  document.addEventListener('click', function (ev) {
    var node = ev.target;
    var link = node && node.closest ? node.closest('[data-week-link]') : null;
    if (!link) return;
    if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button > 0) return;
    var n = link.getAttribute('data-week-link');
    if (!n) return;
    ev.preventDefault();
    showWeek(n, true);
    if (!link.classList.contains('week-step')) return;
    /* Keep keyboard focus on the new panel's heading area for clear position feedback. */
    var active = document.querySelector('[data-week-panel]:not([hidden])');
    if (active) {
      var heading = active.querySelector('h2');
      if (heading && !heading.hasAttribute('tabindex')) heading.setAttribute('tabindex', '-1');
      if (heading) {
        try { heading.focus({ preventScroll: true }); } catch (_) {}
      }
    }
  });

  /* Support browser back/forward when history.replaceState entries differ (no-op safe). */
  window.addEventListener('popstate', function () {
    var n = new URLSearchParams(window.location.search).get('w');
    if (n) showWeek(n, false);
  });
})();

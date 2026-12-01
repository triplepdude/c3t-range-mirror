// The browser console and the browser desktop. A file and not a <script> block: these pages
// are served with a Content-Security-Policy that has no 'unsafe-inline'.
(function () {
  'use strict';

  // Tonight's tasks, kept current. The list is drawn by the server; this only asks again,
  // so a task goes green here a few seconds after `c3t submit` says it was accepted.
  var list = document.getElementById('tasks');
  var lesson = document.getElementById('lesson');
  var asof = document.getElementById('asof');
  function refresh() {
    if (!list || document.hidden) { return; }
    fetch('/console/tasks', { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) {
        if (!data) { return; }
        list.innerHTML = data.tasks;            // escaped on the server, cell by cell
        if (lesson) { lesson.textContent = data.lesson; }
        if (asof) { asof.textContent = 'Checked ' + new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
      })
      .catch(function () { /* the shell is what matters; the list will catch up */ });
  }
  if (list) {
    window.setInterval(refresh, 15000);
    document.addEventListener('visibilitychange', refresh);
  }

  // Console: drag the bar between the shell and the list. The shell is an iframe, which
  // swallows pointer events the moment the pointer crosses into it, so it is switched off
  // for the length of the drag.
  var grip = document.getElementById('grip');
  var term = document.getElementById('term');
  if (grip && term) {
    var dragging = false;
    grip.addEventListener('pointerdown', function (event) {
      dragging = true;
      grip.setPointerCapture(event.pointerId);
      term.style.pointerEvents = 'none';
      event.preventDefault();
    });
    document.addEventListener('pointermove', function (event) {
      if (!dragging) { return; }
      var top = term.getBoundingClientRect().top;
      var height = Math.max(160, Math.min(event.clientY - top, window.innerHeight - 140));
      term.style.flex = '0 0 ' + height + 'px';
    });
    document.addEventListener('pointerup', function () {
      dragging = false;
      term.style.pointerEvents = '';
    });
  }

  // Desktop: the drawer, and fullscreen.
  var drawer = document.getElementById('tonight');
  var toggle = document.getElementById('toggle-tonight');
  function remember(open) {
    try { window.localStorage.setItem('c3t-desktop-tonight', open ? '1' : '0'); } catch (error) { /* private window */ }
  }
  function recalled() {
    try { return window.localStorage.getItem('c3t-desktop-tonight') === '1'; } catch (error) { return false; }
  }
  function show(open) {
    drawer.hidden = !open;
    toggle.setAttribute('aria-pressed', open ? 'true' : 'false');
    if (open) { refresh(); }
  }
  if (drawer && toggle) {
    show(recalled());
    toggle.addEventListener('click', function () {
      var open = drawer.hidden;
      show(open);
      remember(open);
    });
  }

  var desk = document.getElementById('screen');
  var full = document.getElementById('fullscreen');
  if (desk && full) {
    full.addEventListener('click', function () {
      if (document.fullscreenElement) { document.exitFullscreen(); return; }
      var entering = desk.requestFullscreen ? desk.requestFullscreen() : null;
      // In fullscreen a browser will hand Esc, Ctrl+W and the rest to the page if asked,
      // which is the difference between closing a tab in the desktop and closing the desktop.
      if (entering && navigator.keyboard && navigator.keyboard.lock) {
        entering.then(function () { navigator.keyboard.lock().catch(function () {}); }).catch(function () {});
      }
    });
    desk.addEventListener('load', function () { desk.focus(); });
  }
})();

/* Keep the dashboard current without reloading it.
 *
 * The page used to carry a fifteen-second meta refresh, which is a full reload: the screen
 * blanks for a moment, a Section Leader half way down their grid is thrown back to the top,
 * and anything opened is shut again. Four times a minute, for the whole of a practice.
 *
 * This fetches the same address the browser is already on, takes <main> out of the answer
 * and puts it where the old one was. Nothing else on the page is touched, so the scroll
 * position, the window and whatever was unfolded all stay as they were. With scripts off
 * the meta refresh is still there, inside <noscript>.
 *
 * No inline script and no eval: the page's policy is default-src 'self', and a browser
 * enforces that without saying a word.
 */
(function () {
  'use strict';
  var PERIOD = 15000;
  var busy = false;
  var asof = document.getElementById('asof');

  function clock() {
    var now = new Date();
    function two(n) { return (n < 10 ? '0' : '') + n; }
    return two(now.getHours()) + ':' + two(now.getMinutes()) + ':' + two(now.getSeconds());
  }

  function say(text) {
    if (asof) { asof.textContent = text; }
  }

  function unfolded(root) {
    // Which <details> are open, by position, so a refresh does not close a writeup
    // somebody is in the middle of reading.
    var open = [];
    var all = root.querySelectorAll('details');
    for (var i = 0; i < all.length; i += 1) { if (all[i].open) { open.push(i); } }
    return open;
  }

  function refresh() {
    if (busy || document.hidden) { return; }
    busy = true;
    fetch(window.location.href, { credentials: 'same-origin', cache: 'no-store' })
      .then(function (answer) { return answer.text(); })
      .then(function (html) {
        var next = new DOMParser().parseFromString(html, 'text/html');
        var fresh = next.querySelector('main');
        var old = document.querySelector('main');
        if (!fresh || !old) { window.location.reload(); return; }
        var open = unfolded(old);
        var arrived = document.importNode(fresh, true);
        var details = arrived.querySelectorAll('details');
        for (var i = 0; i < open.length; i += 1) {
          if (details[open[i]]) { details[open[i]].open = true; }
        }
        old.parentNode.replaceChild(arrived, old);
        if (next.title) { document.title = next.title; }
        say('Updated ' + clock() + '.');
      })
      .catch(function () {
        // The range is restarting or the network dropped. Say so, keep what is on the
        // screen, and try again on the next tick rather than replacing a full page of
        // records with an error.
        say('Not updated since ' + (refresh.last || 'this page loaded') + '; trying again.');
      })
      .then(function () {
        busy = false;
        if (asof && asof.textContent.indexOf('Updated') === 0) { refresh.last = clock(); }
      });
  }

  say('Updated ' + clock() + '.');
  refresh.last = clock();
  window.setInterval(refresh, PERIOD);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) { refresh(); } });
}());

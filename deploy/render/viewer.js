(function () {
  'use strict';
  var params = new URLSearchParams(location.search);
  var deck = (params.get('deck') || '').replace(/[^A-Za-z0-9._-]/g, '');
  var slideEl = document.getElementById('slide');
  var clip = document.createElement('iframe');
  clip.id = 'clip';
  clip.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
  clip.referrerPolicy = 'no-referrer';
  slideEl.appendChild(clip);
  var bar = document.getElementById('bar');

  if (!deck) { document.getElementById('hint').textContent = 'No deck named.'; return; }
  document.getElementById('dl').href = deck + '.pptx';

  var order = [];      // every frame, flattened: {slide, click, src, video}
  var at = 0;
  var images = {};

  function show(index) {
    index = Math.max(0, Math.min(index, order.length - 1));
    at = index;
    var frame = order[at];
    Object.keys(images).forEach(function (key) { images[key].classList.remove('on'); });
    var img = images[frame.src];
    if (img) { img.classList.add('on'); }
    // The clip belongs to the slide, not the frame, so it stays put across that slide's
    // builds and is torn down the moment the slide changes - otherwise it keeps playing
    // underneath the next one.
    var video = frame.video;
    if (video) {
      var want = video.url;
      if (clip.dataset.url !== want) {
        clip.src = want;
        clip.dataset.url = want;
      }
      clip.style.left = video.left + '%';
      clip.style.top = video.top + '%';
      clip.style.width = video.width + '%';
      clip.style.height = video.height + '%';
      clip.classList.add('on');
    } else if (clip.dataset.url) {
      clip.classList.remove('on');
      clip.removeAttribute('src');
      delete clip.dataset.url;
    }
    document.getElementById('sno').textContent = frame.slide;
    bar.style.width = (100 * (at + 1) / order.length) + '%';
    [1, 2, 3].forEach(function (ahead) {
      var next = order[at + ahead];
      if (next && images[next.src]) { images[next.src].loading = 'eager'; }
    });
  }

  function step(by) { show(at + by); }

  fetch(deck + '.frames/frames.json', { cache: 'no-store' })
    .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); })
    .then(function (data) {
      document.documentElement.style.setProperty('--aspect', data.aspect || 1.7778);
      data.slides.forEach(function (s) {
        s.frames.forEach(function (name, k) {
          order.push({ slide: s.slide, click: k, src: deck + '.frames/' + name, video: s.video });
        });
      });
      if (!order.length) { throw new Error('no frames'); }
      order.forEach(function (frame, i) {
        if (images[frame.src]) { return; }
        var img = new Image();
        img.src = frame.src;
        img.alt = 'Slide ' + frame.slide;
        img.loading = i < 4 ? 'eager' : 'lazy';
        images[frame.src] = img;
        slideEl.insertBefore(img, bar);
      });
      document.getElementById('stotal').textContent = data.slides.length;
      var loading = document.getElementById('loading');
      if (loading) { loading.remove(); }
      show(0);
    })
    .catch(function () {
      var loading = document.getElementById('loading');
      if (loading) {
        loading.innerHTML = 'This deck has no slideshow yet. '
          + '<a href="' + deck + '.pdf">Open the PDF</a> or download the .pptx below.';
      }
      document.getElementById('hint').textContent = 'No slideshow for this deck.';
    });

  document.getElementById('next').addEventListener('click', function () { step(1); });
  document.getElementById('prev').addEventListener('click', function () { step(-1); });
  document.getElementById('full').addEventListener('click', function () {
    if (document.fullscreenElement) { document.exitFullscreen(); }
    else { document.documentElement.requestFullscreen(); }
  });
  // Clicking the slide advances, except on the clip: that click belongs to the video.
  slideEl.addEventListener('click', function (event) {
    if (event.target === clip) { return; }
    step(1);
  });
  document.addEventListener('keydown', function (event) {
    var key = event.key;
    if (key === 'ArrowRight' || key === ' ' || key === 'PageDown' || key === 'Enter') {
      step(1); event.preventDefault();
    } else if (key === 'ArrowLeft' || key === 'PageUp' || key === 'Backspace') {
      step(-1); event.preventDefault();
    } else if (key === 'Home') { show(0); }
    else if (key === 'End') { show(order.length - 1); }
    else if (key === 'f' || key === 'F') { document.getElementById('full').click(); }
  });
})();

// The Gallery page (templates/gallery.html): opens a photo or video large, adds the next page as the end comes near, and loads a video only when
// it comes into view, because the browser must read a part of its file to show a frame.
function openGallery(a) {
  var d = document.getElementById('galleryDialog');
  if (!d.showModal) return true;                        // no <dialog>: just open the file
  var img = document.getElementById('galleryDialogImg'), video = document.getElementById('galleryDialogVideo');
  var tile = a.closest('.gallery-tile'), isVideo = a.hasAttribute('data-video'), activity = tile.querySelector('.gallery-activity');
  var link = document.getElementById('galleryDialogActivity');
  img.hidden = isVideo;
  video.hidden = !isVideo;
  if (isVideo) {
    img.removeAttribute('src');
    video.src = a.href;
    video.setAttribute('aria-label', a.querySelector('video').getAttribute('aria-label'));
  } else {
    img.src = a.href;
    img.alt = a.querySelector('img').alt;
  }
  document.getElementById('galleryDialogCaption').textContent = a.getAttribute('data-caption');
  link.textContent = activity.textContent;
  link.href = activity.href;
  document.getElementById('galleryDialogDate').textContent = tile.querySelector('.gallery-date').textContent;
  d.showModal();
  if (isVideo) video.play().catch(function () {});     // a browser that won't start it unasked: its play button is there
  return false;
}

function moreGallery(a) {                               // the next page, below this one. If it can't be read, the button stays to try again
  if (a.hasAttribute('aria-disabled')) return false;
  a.setAttribute('aria-disabled', 'true');
  a.textContent = 'Loading…';
  fetch(a.href + '&part=1').then(function (r) {
    if (!r.ok || r.redirected) throw new Error(r.status);
    return r.text();
  }).then(function (html) {
    var box = document.getElementById('gallery'), part = document.createElement('div');
    part.innerHTML = html;
    a.parentNode.remove();
    var last = box.querySelector('section:last-of-type'), first = part.querySelector('section');
    if (last && first && last.dataset.month === first.dataset.month) {          // the month goes on
      last.querySelector('.gallery-grid').append.apply(last.querySelector('.gallery-grid'), first.querySelectorAll('.gallery-tile'));
      first.remove();
    }
    while (part.firstChild) box.appendChild(part.firstChild);
    watchGallery();
  }).catch(function () {
    a.removeAttribute('aria-disabled');
    a.textContent = 'Could not load more. Try again';
  });
  return false;
}

var _galleryVideos = new IntersectionObserver(function (entries) {
  entries.forEach(function (e) {
    if (!e.isIntersecting) return;
    _galleryVideos.unobserve(e.target);
    e.target.preload = 'metadata';
    e.target.src = e.target.dataset.src;
    e.target.removeAttribute('data-src');
  });
});
var _galleryMore = new IntersectionObserver(function (entries) {
  entries.forEach(function (e) {
    if (!e.isIntersecting) return;
    _galleryMore.unobserve(e.target);                   // once: a page that can't be read waits for a click
    moreGallery(e.target);
  });
}, { rootMargin: '600px' });

function watchGallery() {
  document.querySelectorAll('#gallery video[data-src]').forEach(function (v) { _galleryVideos.observe(v); });
  document.querySelectorAll('#gallery .gallery-more a').forEach(function (a) { _galleryMore.observe(a); });
}

(function () {
  var d = document.getElementById('galleryDialog'), video = document.getElementById('galleryDialogVideo');
  if (d) {
    d.addEventListener('close', function () { video.pause(); video.removeAttribute('src'); video.load(); });
    sayUnplayable(video, document.getElementById('galleryDialogCaption'));
  }
  watchGallery();
})();

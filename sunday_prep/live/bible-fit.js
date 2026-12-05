/* Abundant Life Bible: shrink a Bible slide that is too big for the screen, never grow it.
   Used by OpenLP's own screens, the Chrome/Electron projector and the Live screen's pictures of a slide. */
(function () {
  if (window.__alBibleFit) return;
  window.__alBibleFit = true;
  var busy = false;

  function fitOne(block) {
    var box = block.parentElement;
    if (!box) return;
    var height = box.clientHeight, width = box.clientWidth;
    if (!height || !width) return; // not showing now: fitted when it shows
    var style = getComputedStyle(box);
    height -= (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
    width -= (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
    var size = 100;
    block.style.fontSize = '';
    while (size > 35 && (block.offsetHeight > height + 1 || block.scrollWidth > width + 1)) {
      size -= 3;
      block.style.fontSize = size + '%';
    }
  }

  function fitAll() {
    busy = false;
    var blocks = document.querySelectorAll('.al-bible');
    for (var i = 0; i < blocks.length; i++) fitOne(blocks[i]);
  }
  window.alBibleFit = fitAll;

  function soon() {
    if (busy) return;
    busy = true;
    (window.requestAnimationFrame || setTimeout)(fitAll);
  }

  function inside(node) {
    for (; node; node = node.parentNode) {
      if (node.classList && node.classList.contains('al-bible')) return true;
    }
    return false;
  }

  function start() {
    new MutationObserver(function (changes) {
      for (var i = 0; i < changes.length; i++) {
        if (!inside(changes[i].target)) { soon(); return; }
      }
    }).observe(document.body || document.documentElement,
               { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style', 'hidden'] });
    window.addEventListener('resize', soon);
    if (document.fonts) {
      document.fonts.ready.then(soon);
      document.fonts.addEventListener && document.fonts.addEventListener('loadingdone', soon);
    }
    soon();
  }
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();

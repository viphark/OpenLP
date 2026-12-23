/*
 * Abundant Life Live: help for older browser engines.
 *
 * The Live window inside OpenLP 3.1 uses the web engine OpenLP ships with (Chromium 87, from 2020). That engine
 * doesn't know two things the page's styles use:
 *   - aspect-ratio (picture boxes that keep the screen's 16:9 shape), and
 *   - container queries and cqw/cqh units (sizes that follow the panel the box sits in, not the window).
 * Here, only when the engine lacks them, boxes get their height from their width, and each container passes its
 * size to the styles as --cw / --ch (app.css uses those as the fallback). In current Chrome, Edge and Safari this
 * file does nothing.
 */
(function () {
  'use strict';
  const supports = (property, value) => !!(window.CSS && CSS.supports && CSS.supports(property, value));
  const needRatio = !supports('aspect-ratio', '1 / 1');
  const needContainers = !supports('container-type', 'inline-size');
  if (!needRatio && !needContainers || !window.ResizeObserver) return;
  document.documentElement.classList.add('compat');

  // height ÷ width of each kind of box (the same shapes as aspect-ratio in app.css)
  const RATIOS = needRatio ? [['.tile .thumb', 9 / 16], ['.song-card .thumb', 9.3 / 16], ['.screen', 9 / 16],
    ['.confidence', 9 / 16], ['.theme-card .pic', 9 / 16], ['.bible-preview', 9 / 16], ['.te-preview', 9 / 16], ['.te-design .pic', 9 / 16]] : [];
  const CONTAINERS = needContainers ? ['.main-card', '.live-frame', '.library'] : [];
  const NARROW_LIBRARY = 330;  // @container (max-width: 330px) in app.css

  const watched = new WeakSet();
  const observer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      const box = entry.target;
      if (box.compatRatio) {
        const height = Math.round(box.getBoundingClientRect().width * box.compatRatio * 10) / 10;
        if (Math.abs((parseFloat(box.style.height) || 0) - height) > 0.5) box.style.height = height + 'px';
      }
      if (box.compatContainer) {
        const style = getComputedStyle(box);
        const width = box.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
        const height = box.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
        box.style.setProperty('--cw', Math.max(0, width) + 'px');
        box.style.setProperty('--ch', Math.max(0, height) + 'px');
        if (box.classList.contains('library')) box.classList.toggle('cq-narrow', width <= NARROW_LIBRARY);
      }
    }
  });

  function watch(box) {
    if (watched.has(box)) return;
    watched.add(box);
    observer.observe(box);
  }

  function scan() {
    scan.pending = false;
    for (const [selector, ratio] of RATIOS) {
      document.querySelectorAll(selector).forEach((box) => { box.compatRatio = ratio; watch(box); });
    }
    for (const selector of CONTAINERS) {
      document.querySelectorAll(selector).forEach((box) => { box.compatContainer = true; watch(box); });
    }
  }

  function later() {
    if (scan.pending) return;
    scan.pending = true;
    requestAnimationFrame(scan);
  }

  function start() {
    scan();
    // slides, song cards and themes are drawn and redrawn all the time: look again whenever boxes are added
    new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();

// Abundant Life projector: replays what OpenLP draws, in Chrome, full screen on the projector.
(() => {
  'use strict';
  const POLL_MS = 100;
  const frame = document.getElementById('display');
  const video = document.getElementById('video');
  let seq = 0;
  let busy = false;
  let videoId = null;

  // ?claim=1: the Abundant Life Live desktop app's projector window. OpenLP hides its own projector while this page
  // keeps asking (from the same computer), and shows it again if the page stops.
  const params = new URLSearchParams(location.search);
  const CLAIM = params.get('claim') === '1' ? '&claim=1' : '';
  // ?watch=1: a silent copy inside the Live screen. It never takes the projector over and never plays sound.
  const WATCH = params.get('watch') === '1';
  if (WATCH) document.documentElement.classList.add('watch');
  // ?lite=1 (the small Projector box): words and pictures only. The big Live screen already plays the video, and
  // decoding it a third time is too much for an older Mac.
  const LITE = WATCH && params.get('lite') === '1';
  const fileUrl = (url) => '/api/sunday-prep/file?u=' + encodeURIComponent(url);

  function loadFrame() {
    return new Promise((resolve) => {
      const done = () => {
        if (frame.contentWindow && frame.contentWindow.sundayPrepReady) {
          stopRevealResizeLoop(frame.contentWindow);
          resolve();
          return;
        }
        setTimeout(done, 30);
      };
      frame.onload = done;
      frame.src = 'projector-display.html?' + Date.now();
    });
  }

  // reveal.js (OpenLP's slide engine) announces a change of scale with its own 'resize' event on the slides. It
  // bubbles up to the window, where reveal's window-resize handler lays the slides out again; if the scale then
  // differs at all (a scaled-down copy on the Live screen, a window mid-resize) it announces again, and so on until
  // the page runs out of stack. Nothing listens for reveal's event, so it stops before reaching the window. Real
  // window resizes (sent to the window itself) still lay the slides out.
  function stopRevealResizeLoop(win) {
    win.addEventListener('resize', (e) => {
      if (e.target !== win) e.stopPropagation();
    }, true);
  }

  function run(script) {
    try {
      frame.contentWindow.eval(script);
    } catch (error) {
      console.warn('Projector: could not run', script.slice(0, 80), error);
    }
  }

  // A theme's moving background keeps playing from one item to the next while the theme is the same: OpenLP stops it
  // and starts it again in between, which would show as a jump.
  const KEEP_MS = 800;
  let behind = null;    // the theme video on screen
  let stoppedAt = 0;

  function syncVideo(v, serverNow) {
    if (LITE) v = null;
    if (!v && behind) {
      stoppedAt = stoppedAt || Date.now();
      if (Date.now() - stoppedAt < KEEP_MS) return;
    }
    stoppedAt = 0;
    if (v && v.background && behind === v.src) videoId = v.id;
    behind = v && v.background ? v.src : null;
    video.classList.toggle('behind', !!behind);
    video.style.opacity = v && v.dim ? String(1 - v.dim / 100) : '';  // darker: the page underneath is black
    if (!v) {
      if (videoId !== null) {
        video.pause();
        video.removeAttribute('src');
        video.load();
        video.hidden = true;
        videoId = null;
      }
      return;
    }
    if (v.id !== videoId) {
      videoId = v.id;
      video.src = fileUrl(v.src);
      video.currentTime = (v.start || 0) / 1000;
      video.hidden = false;
    }
    video.loop = !!v.loop;
    video.muted = WATCH || !!v.background;
    video.volume = Math.max(0, Math.min(1, (v.volume == null ? 100 : v.volume) / 100));
    if (v.playing || v.background) {
      if (video.paused) video.play().catch((e) => console.warn('Projector: video', e));
      // Stay with OpenLP's (silent) player: it decides when the video ends, loops or is moved.
      // (A theme's background just loops by itself.)
      if (v.at && !v.background && video.readyState >= 2) {
        let expected = (v.position + Math.max(0, serverNow - v.at) * 1000) / 1000;
        // a looping video goes round by itself here and in OpenLP: compare positions within one time through
        if (v.loop && video.duration > 0) expected %= video.duration;
        const nearEnd = video.duration && video.duration - video.currentTime < 1;
        if (Math.abs(video.currentTime - expected) > 0.6 && !nearEnd) video.currentTime = expected;
      }
    } else if (!video.paused) {
      video.pause();
    }
  }

  async function poll() {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch('/api/sunday-prep/projector/poll?after=' + seq + CLAIM + (WATCH ? '&watch=1' : ''), { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const data = await response.json();
      if (data.reset) await loadFrame();
      data.scripts.forEach(run);
      seq = data.seq;
      syncVideo(data.video, data.now);
      if (window.sundayPrepCamera) window.sundayPrepCamera(data.camera, data.blanked);
      document.body.dataset.state = 'ok';
    } catch (error) {
      document.body.dataset.state = 'waiting';  // OpenLP closed or restarting: keep the last picture
    } finally {
      busy = false;
    }
  }

  window.sundayPrepProjector = { get seq() { return seq; }, get videoId() { return videoId; }, get ok() { return document.body.dataset.state === 'ok'; } };
  setInterval(poll, WATCH ? 200 : POLL_MS);  // the copy can be a moment behind; the projector can't
  poll();
})();

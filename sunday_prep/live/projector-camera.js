// A live camera on the projector. Only the Abundant Life Live app's own projector window (?claim=1) opens the camera;
// the small copies on the Live screen (which may be on another computer, with a camera of its own) show its name.
(() => {
  'use strict';
  const params = new URLSearchParams(location.search);
  const APP = params.get('claim') === '1';
  const WATCH = params.get('watch') === '1';
  const video = document.getElementById('camera');
  const note = document.getElementById('camera-note');
  let looked = 0;       // the last "look for cameras" answered
  let current = null;   // the camera asked for: its seq
  let stream = null;
  let ready = false;

  const tell = (data) => fetch('/api/sunday-prep/projector/camera', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }).catch(() => {});
  const stopStream = (s) => { if (s) s.getTracks().forEach((t) => t.stop()); };

  function why(error) {
    const name = error && error.name;
    if (name === 'NotAllowedError' || name === 'SecurityError') return 'This computer doesn’t let the app use the camera. On a Mac: System Preferences → Security & Privacy → Camera, tick Abundant Life Live, then quit and reopen the app. On Windows: Settings → Privacy → Camera.';
    if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'No camera was found. Check it is plugged in and switched on.';
    if (name === 'NotReadableError' || name === 'AbortError') return 'Another program is using the camera. Close it (Zoom, OBS, FaceTime…) and try again.';
    return 'The camera didn’t open.';
  }

  async function look() {
    let opened = null;
    try {
      if (!navigator.mediaDevices) throw new Error('no cameras here');
      let found = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput');
      if (found.length && !found.some((d) => d.label)) {
        opened = await navigator.mediaDevices.getUserMedia({ video: true });  // names only show once we're allowed in
        found = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput');
      }
      tell({ cameras: found.map((d, i) => ({ id: d.deviceId, name: d.label || 'Camera ' + (i + 1) })) });
    } catch (error) {
      tell({ cameras: [], error: why(error) });
    } finally {
      stopStream(opened);
    }
  }

  function close() {
    stopStream(stream);
    stream = null;
    ready = false;
    video.srcObject = null;
    video.hidden = true;
  }

  const ask = (id) => navigator.mediaDevices.getUserMedia({ audio: false, video: { deviceId: { exact: id }, width: { ideal: 1920 }, height: { ideal: 1080 } } });
  async function openCamera(camera) {
    try { return await ask(camera.id); } catch (error) {
      if (error.name !== 'OverconstrainedError' && error.name !== 'NotFoundError') throw error;
      // the browser can give a camera a new id when this page loads again: find it by its name
      const same = (await navigator.mediaDevices.enumerateDevices()).find((d) => d.kind === 'videoinput' && d.label === camera.name && d.deviceId !== camera.id);
      if (!same) throw error;
      return ask(same.deviceId);
    }
  }

  async function open(camera) {
    close();
    const seq = camera.seq;
    try {
      const opened = await openCamera(camera);
      if (current !== seq) { stopStream(opened); return; }  // stopped, or another one chosen, while it was opening
      stream = opened;
      opened.getVideoTracks()[0].addEventListener('ended', () => {
        if (current === seq) tell({ seq, error: 'The camera stopped: it was unplugged or switched off.' });
      });
      video.srcObject = opened;
      await video.play();  // the slide stays up until there is a picture
      if (current !== seq) return;
      ready = true;
      tell({ seq, showing: true });
    } catch (error) {
      if (current !== seq) return;
      close();
      tell({ seq, error: why(error) });
    }
  }

  // called with everything the projector page hears, ten times a second
  window.sundayPrepCamera = (news, blanked) => {
    const show = (news && news.show) || null;
    if (WATCH) {
      note.hidden = !show || blanked;
      note.textContent = show ? 'Camera: ' + show.name : '';
      return;
    }
    if (!APP || !news) return;
    if (news.look !== looked) { looked = news.look; if (looked) look(); }
    const seq = show ? show.seq : null;
    if (seq !== current) {
      current = seq;
      if (show) open(show); else close();
    }
    video.hidden = !ready || !!blanked;
  };
})();

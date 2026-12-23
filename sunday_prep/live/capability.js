/*
 * More capability: rehearsal timings with Auto for songs, the run sheet (is the service running late?), and the
 * Settings sections for backups, the CCLI songs report, the livestream lyrics page and testing a clicker or pedal.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL) return;
  const { el, store } = AL;

  async function send(path, body) {
    const headers = { 'Content-Type': 'application/json' };
    if (AL.state.token) headers.Authorization = AL.state.token;
    const r = await fetch('/api/sunday-prep/' + path, { method: 'POST', headers, body: JSON.stringify(body || {}) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || 'That didn’t work.');
    return data;
  }

  // ----- rehearsal timings and Auto ---------------------------------------------------------------------------------
  // Rec: while a song is live, note when each slide changes. Auto: play those changes back; any other change stops it.
  const run = { songId: null, itemId: null, slide: null, rec: null, auto: null, steps: [] };
  const liveSong = () => {
    const live = AL.state.live;
    return live && live.kind === 'song' && live.song_id ? live : null;
  };
  function paintChips() {
    const song = liveSong();
    const tracks = !!(song && AL.tracks && AL.tracks.has(song.song_id));  // a track moves its slides itself (tracks.js)
    $('live-rec').hidden = !song || !!run.auto || tracks;
    $('live-auto').hidden = !song || tracks || !!run.rec || !run.steps.length;
    $('live-rec').classList.toggle('on', !!run.rec);
    $('live-rec').textContent = run.rec ? '■ Stop rec' : '● Rec';
    $('live-auto').classList.toggle('on', !!run.auto);
    $('live-auto').textContent = run.auto ? '■ Stop auto' : '▶ Auto';
  }
  AL.paintTimings = paintChips;
  async function loadSteps(songId) {
    run.steps = [];
    try { run.steps = (await AL.api('/api/sunday-prep/timings/' + songId)).steps || []; } catch (e) { run.steps = []; }
    paintChips();
  }
  function stopAuto(reason) {
    if (!run.auto) return;
    run.auto.timers.forEach(clearTimeout);
    run.auto = null;
    if (reason) AL.toast(reason);
    paintChips();
  }
  async function stopRec(save) {
    if (!run.rec) return;
    const steps = run.rec.steps;
    const songId = run.rec.songId;
    run.rec = null;
    paintChips();
    if (!save) return;
    try {
      await send('timings', { song_id: songId, steps });
      AL.toast('Timings kept for this song (' + steps.length + ' slide changes). Next time, press ▶ Auto.');
      if (run.songId === songId) loadSteps(songId);
    } catch (e) { AL.toast(e.message); }
  }
  function startRec() {
    stopAuto();
    run.rec = { songId: run.songId, start: Date.now(), steps: [{ slide: AL.state.slide || 0, at: 0 }] };
    AL.toast('Recording: move through the song as the band plays. Press ■ Stop rec at the end.');
    paintChips();
  }
  function startAuto() {
    if (!run.steps.length) return;
    stopRec(false);
    const itemId = AL.state.liveId;
    const timers = run.steps.map((step) => setTimeout(() => {
      if (!run.auto || AL.state.liveId !== itemId) return;
      run.auto.expect = step.slide;
      AL.goLive(itemId, step.slide);
    }, step.at));
    run.auto = { itemId, timers, expect: run.steps[0].slide };
    const last = run.steps[run.steps.length - 1].at;
    timers.push(setTimeout(() => stopAuto('Auto finished the song.'), last + 1500));
    AL.toast('Auto: the slides follow the rehearsal timings. Press any key or click a slide to take over.');
    paintChips();
  }
  $('live-rec').addEventListener('click', () => (run.rec ? stopRec(true) : startRec()));
  $('live-auto').addEventListener('click', () => (run.auto ? stopAuto() : startAuto()));
  // anything the operator does stops Auto (so a repeated chorus is never fought over)
  ['keydown', 'pointerdown'].forEach((type) => document.addEventListener(type, (e) => {
    if (run.auto && !(e.target && e.target.closest && e.target.closest('#live-auto'))) stopAuto('Auto stopped: you have control.');
  }, true));

  setInterval(() => {
    const song = liveSong();
    const songId = song ? song.song_id : null;
    if (songId !== run.songId || AL.state.liveId !== run.itemId) {
      stopAuto();
      if (run.rec && run.rec.songId !== songId) stopRec(true);
      run.songId = songId;
      run.itemId = AL.state.liveId;
      run.slide = AL.state.slide;
      if (songId) loadSteps(songId); else { run.steps = []; paintChips(); }
      return;
    }
    if (AL.state.slide !== run.slide) {
      run.slide = AL.state.slide;
      if (run.rec) run.rec.steps.push({ slide: run.slide, at: Date.now() - run.rec.start });
      if (run.auto && run.slide !== run.auto.expect) stopAuto('Auto stopped: you have control.');
    }
  }, 150);

  // ----- run sheet -----------------------------------------------------------------------------------------------------
  const sheetKey = () => 'al-runsheet:' + ((AL.control && AL.control.fileName && AL.control.fileName()) || 'service');
  const plan = () => { try { return JSON.parse(store.get(sheetKey())) || {}; } catch (e) { return {}; } };
  const savePlan = (p) => store.set(sheetKey(), JSON.stringify(p));
  const itemKey = (item) => String(item.title || '').toLowerCase();
  // The minutes are kept with the item, in the service file; older run sheets were kept in this browser only
  const planned = (item, p) => Number(item.minutes || p[itemKey(item)] || 0);
  function startDate() {
    const [h, m] = String(AL.startTime ? AL.startTime() : '10:00').split(':').map(Number);
    const d = new Date();
    d.setHours(h || 0, m || 0, 0, 0);
    return d;
  }
  const clock = (d) => d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  function renderSheet() {
    const p = plan();
    let at = startDate().getTime();
    let total = 0;
    $('rs-rows').replaceChildren(...(AL.state.service || []).map((item) => {
      const minutes = planned(item, p);
      const input = el('input', { type: 'number', min: '0', max: '120', step: '1', value: minutes ? String(minutes) : '', 'aria-label': 'Minutes for ' + item.title });
      input.addEventListener('change', async () => {
        const q = plan();
        const v = Math.max(0, Math.min(120, Math.round(Number(input.value) || 0)));
        const kept = await window.AbundantFlow.run('change', { id: item.id, fields: { minutes: v } });
        if (!kept) { renderSheet(); return; }
        delete q[itemKey(item)];
        savePlan(q);
        const now = (AL.state.service || []).find((i) => i.id === item.id);
        if (now) now.minutes = v || null;
        renderSheet();
        status();
      });
      const row = el('tr', { class: item.id === AL.state.liveId ? 'live' : '' },
        el('td', { text: clock(new Date(at)) }), el('td', { text: String(item.title || '').replace(/^Sunday Prep:\s*/, '') }), el('td', {}, input));
      at += minutes * 60000;
      total += minutes;
      return row;
    }));
    $('rs-total').textContent = total ? 'Planned: ' + total + ' minutes, finishing at ' + clock(new Date(at)) + '.' : '';
  }
  function status() {
    const p = plan();
    const items = AL.state.service || [];
    const box = $('run-status');
    if (!items.some((i) => planned(i, p))) { box.textContent = 'No run sheet yet'; box.className = 'run-status muted'; return; }
    const index = items.findIndex((i) => i.id === AL.state.liveId);
    const now = Date.now();
    const start = startDate().getTime();
    if (index < 0 || now < start) { box.textContent = 'Starts at ' + clock(new Date(start)); box.className = 'run-status muted'; return; }
    let plannedStart = start;
    for (let i = 0; i < index; i += 1) plannedStart += planned(items[i], p) * 60000;
    const late = Math.round((now - plannedStart - planned(items[index], p) * 60000) / 60000);
    const lateStart = Math.round((now - plannedStart) / 60000);
    let text = 'On time';
    let cls = 'ok';
    if (late > 0) { text = 'Running ' + late + ' min over'; cls = 'late'; }
    else if (lateStart < -1) { text = Math.abs(lateStart) + ' min ahead'; cls = 'ok'; }
    box.textContent = text;
    box.className = 'run-status ' + cls;
  }
  $('run-open').addEventListener('click', () => { renderSheet(); $('runsheet').hidden = false; });
  $('rs-close').addEventListener('click', () => { $('runsheet').hidden = true; });
  $('runsheet').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); $('runsheet').hidden = true; } });
  setInterval(status, 5000);
  window.addEventListener('al-service', () => setTimeout(() => { status(); if (!$('runsheet').hidden && !$('runsheet').contains(document.activeElement)) renderSheet(); }, 300));

  // ----- Settings: backups, report, livestream, pedal -------------------------------------------------------------
  async function loadBackup() {
    try {
      const last = (await AL.api('/api/sunday-prep/backup')).last;
      $('st-backup-state').textContent = last ? 'Last backup: ' + last.when.replace('T', ' ') + ' (' + last.count + ' kept in ' + last.folder + ')' : 'No backup yet. One is made each day when OpenLP starts.';
    } catch (e) { $('st-backup-state').textContent = ''; }
  }
  $('st-backup').addEventListener('click', async () => {
    $('st-backup-state').textContent = 'Backing up…';
    try { await send('backup'); loadBackup(); AL.toast('Backed up the songs, custom slides and themes'); } catch (e) { $('st-backup-state').textContent = e.message; }
  });
  const iso = (d) => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  function reportLink() {
    $('st-report').href = '/api/sunday-prep/report/songs?from=' + $('st-from').value + '&to=' + $('st-to').value;
  }
  ['st-from', 'st-to'].forEach((id) => $(id).addEventListener('change', reportLink));
  const obsAddress = () => {
    const st = AL.state.status || {};
    return location.protocol + '//' + (st.lan || location.hostname) + ':' + (location.port || st.api_port || '4316') + location.pathname.replace(/[^/]*$/, '') + 'obs.html';
  };
  $('st-obs-copy').addEventListener('click', async () => { try { await navigator.clipboard.writeText(obsAddress()); AL.toast('Copied'); } catch (e) { AL.toast(obsAddress()); } });
  document.addEventListener('keydown', (e) => {
    if ($('settings').hidden) return;
    if (['PageDown', 'PageUp', 'ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', ' ', 'b', '.', 'F5', 'Escape'].includes(e.key) && e.key !== 'Escape') {
      $('st-pedal').textContent = 'Got “' + (e.key === ' ' ? 'Space' : e.key) + '” at ' + new Date().toLocaleTimeString() + ': it works. (' + (/Down|Right| /.test(e.key) ? 'next slide' : /Up|Left/.test(e.key) ? 'previous slide' : 'blank') + ')';
    }
  });
  $('settings-open').addEventListener('click', () => {
    loadBackup();
    const now = new Date();
    if (!$('st-from').value) { $('st-from').value = iso(new Date(now.getFullYear(), now.getMonth() - 1, 1)); $('st-to').value = iso(now); }
    reportLink();
    $('st-obs').textContent = obsAddress();
    $('st-pedal').textContent = 'Press the clicker or pedal now to test it.';
  });

  AL.capability = { startAuto, stopAuto, startRec, stopRec, status, renderSheet };
})();

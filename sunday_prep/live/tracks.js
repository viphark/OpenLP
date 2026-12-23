/*
 * Worship tracks: a song's backing music, click and guide cues, played by this page (the files are kept by OpenLP's
 * computer: lib/tracks.py).
 *
 * The files are loaded whole before they can be played, so a slow or lost connection can't stop the music, and one
 * audio clock starts them together. The slides follow that same clock, from times learned at rehearsal. An operator
 * who moves the slides takes them over; the music carries on.
 *
 * What a computer plays (everything, or music only) is its own setting and must be chosen before the first Play, so
 * the click is never sent to the church's speakers by surprise.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('track-bar')) return;
  const { el, store } = AL;
  const API = '/api/sunday-prep/tracks/';
  const PARTS = [['music', 'Music'], ['click', 'Click'], ['cues', 'Cues']];
  const OURS_MS = 2500;  // a slide change this soon after we asked for it is ours, not the operator's

  let info = null;      // the live song's tracks: { songId, title, parts, volumes, steps, order }
  let loaded = null;    // its sound, ready to play: { key, buffers: { music: AudioBuffer... } }
  let loading = null;   // key being loaded
  let problem = '';
  let play = null;      // the track playing now (it may be another song than the live one)
  let from = 0;         // where Play starts, in seconds
  let follow = true;
  let asked = 0;        // the song last asked about
  let ctx = null;

  const route = () => store.get('al.tracks.route') || '';
  const device = () => store.get('al.tracks.device') || '';
  const liveSong = () => {
    const live = AL.state.live;
    return live && live.kind === 'song' && live.song_id && live.id === AL.state.liveId ? live : null;
  };
  const orderOf = (live) => (live.slides || []).map((s) => s.tag || '').join(' ');
  const keyOf = (i) => i.songId + ':' + PARTS.map(([p]) => (i.parts[p] ? i.parts[p].file : '')).join(':');
  const hasParts = (i) => !!i && Object.keys(i.parts).length > 0;
  const clock = (s) => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  const level = (volume) => Math.pow(volume / 100, 2);
  const lengthOf = (buffers) => Math.max(0, ...Object.values(buffers).map((b) => b.duration));

  async function send(path, body) {
    const headers = {};
    if (AL.state.token) headers.Authorization = AL.state.token;
    const form = body instanceof FormData;
    if (!form) headers['Content-Type'] = 'application/json';
    const r = await fetch(API + path, { method: 'POST', headers, body: form ? body : JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || (r.status === 401 ? 'The remote password is needed first.' : 'That didn’t work.'));
    return data;
  }

  // ----- loading ------------------------------------------------------------------------------------------------
  function audio() {
    if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)({ latencyHint: 'playback' });
    return ctx;
  }
  async function loadInfo(songId) {
    asked = songId;
    from = 0;
    let got = null;
    try { got = Object.assign({ songId }, await AL.api(API + songId)); } catch (e) { /* older OpenLP, or lost for now */ }
    if (asked !== songId) return;
    info = got;
    if (!got) setTimeout(() => { if (asked === songId && !info) loadInfo(songId); }, 3000);  // ask again
    loadSound();
    paint();
    if (AL.paintTimings) AL.paintTimings();
  }
  async function loadSound() {
    if (!hasParts(info) || !route()) { if (!hasParts(info)) loaded = null; return; }  // a phone needn't fetch it all
    const key = keyOf(info);
    if (loading === key || (loaded && loaded.key === key)) return;
    const { songId, parts } = info;
    loading = key;
    loaded = null;
    problem = '';
    try {
      const buffers = {};
      for (const [part] of PARTS) {
        if (!parts[part]) continue;
        const r = await fetch(API + songId + '/' + part + '?f=' + encodeURIComponent(parts[part].file));
        if (!r.ok) throw new Error('could not be fetched');
        buffers[part] = await audio().decodeAudioData(await r.arrayBuffer());
        if (loading !== key) return;
      }
      loaded = { key, buffers };
    } catch (e) {
      if (loading === key) problem = 'The track couldn’t be loaded. Open Tracks and check its files.';
    }
    if (loading === key) loading = null;
    paint();
  }
  const ready = () => !!(loaded && hasParts(info) && loaded.key === keyOf(info));

  // ----- playing ------------------------------------------------------------------------------------------------
  function connect(buffers, volumes, split) {
    const gains = {};
    const master = ctx.createGain();
    const sides = split ? ctx.createChannelMerger(2) : null;
    if (sides) sides.connect(master);
    master.connect(ctx.destination);
    const sources = [];
    PARTS.forEach(([part]) => {
      if (!buffers[part] || (!split && part !== 'music')) return;
      const gain = ctx.createGain();
      gain.gain.value = level(volumes[part]);
      if (split) {  // one side each: stereo files are mixed to mono first
        gain.channelCount = 1;
        gain.channelCountMode = 'explicit';
        gain.connect(sides, 0, part === 'music' ? 1 : 0);
      } else gain.connect(master);
      const source = ctx.createBufferSource();
      source.buffer = buffers[part];
      source.connect(gain);
      gains[part] = gain;
      sources.push(source);
    });
    return { gains, master, sources };
  }
  async function useDevice() {
    if (!ctx.setSinkId) return;
    if ((ctx.sinkId || '') !== device()) await ctx.setSinkId(device());
  }

  async function start(learning) {
    const live = liveSong();
    if (play || !live || !ready()) return;
    if (!route()) { openPanel('Choose what this computer plays first.'); return; }
    if (route() === 'music' && !loaded.buffers.music) { AL.toast('This song has no music file yet. Open Tracks to add it.'); return; }
    const songId = info.songId;
    const sound = loaded;
    try {
      await useDevice();
      await ctx.resume();
    } catch (e) {
      openPanel('The chosen sound output isn’t connected. Plug it in, or choose another one below.');
      return;
    }
    if (play || !info || info.songId !== songId || !liveSong() || liveSong().song_id !== songId) return;  // changed meanwhile
    const offset = learning ? 0 : Math.min(from, Math.max(0, lengthOf(sound.buffers) - 0.1));
    const at = ctx.currentTime + 0.1;
    const wired = connect(sound.buffers, info.volumes, route() === 'split');
    wired.sources.forEach((s) => s.start(at, offset));
    play = Object.assign(wired, {
      songId, title: AL.cleanTitle(live.title), zero: at - offset, length: lengthOf(sound.buffers),
      steps: canFollow() ? info.steps : [], step: -1, follow: follow && !learning && canFollow(),
      sent: new Map(), seen: AL.state.slide, order: orderOf(live),
      learn: learning ? [{ slide: AL.state.slide || 0, at: 0 }] : null,
    });
    if (learning) AL.toast('Learning: move the slides as it plays.');  // short: messages sit over BACK and NEXT
    tick();
    paint();
  }
  function stop() {
    if (!play) return;
    const { sources, master } = play;
    if (play.learn) AL.toast('Track stopped. The slide times weren’t kept.');
    play = null;
    from = 0;
    master.gain.setTargetAtTime(0, ctx.currentTime, 0.02);  // no pop
    sources.forEach((s) => s.stop(ctx.currentTime + 0.15));
    paint();
  }
  async function finishLearning() {
    const { songId, learn: steps, order } = play;
    play.learn = null;
    paint();
    try {
      const got = await send(songId + '/change', { steps, order });
      if (info && info.songId === songId) Object.assign(info, got);
      follow = true;
      AL.toast('Kept ' + steps.length + ' slide changes. Next time, the slides follow the track.');
    } catch (e) { AL.toast(e.message); }
    paint();
  }

  const place = () => Math.max(0, Math.min(play.length, ctx.currentTime - play.zero));
  const canFollow = () => {
    const live = liveSong();
    return !!(info && info.steps.length && live && live.song_id === info.songId && info.order === orderOf(live));
  };

  function tick() {
    const song = liveSong();
    const songId = song ? song.song_id : 0;
    if (songId !== asked && (songId || !AL.state.liveId || AL.state.live)) {
      if (songId) { info = null; loaded = null; loadInfo(songId); } else { asked = 0; info = null; loaded = null; }
      paint();
    }
    if (!play) return;
    const now = place();
    const here = songId === play.songId;
    if (AL.state.slide !== play.seen && here) {
      play.seen = AL.state.slide;
      if (play.learn) play.learn.push({ slide: play.seen, at: Math.round(now * 1000) });
      if (play.follow && !(Date.now() - play.sent.get(play.seen) < OURS_MS)) takeOver();
    } else if (!here && play.follow && AL.state.live) takeOver();
    if (play.follow && here) {
      let step = -1;
      play.steps.forEach((s, i) => { if (s.at <= now * 1000) step = i; });
      if (step !== play.step) {
        play.step = step;
        const slide = step < 0 ? null : play.steps[step].slide;
        if (slide !== null && slide !== AL.state.slide) {
          play.sent.set(slide, Date.now());
          AL.goLive(AL.state.liveId, slide);
        }
      }
    }
    if (ctx.currentTime - play.zero > play.length + 0.1) {
      if (play.learn) finishLearning();
      play = null;
      from = 0;
      paint();
      return;
    }
    $('track-time').textContent = clock(now);
    $('track-seek').value = now;
  }
  function takeOver() {
    play.follow = false;
    AL.toast('You have the slides. The track carries on.');
    paint();
  }
  function followAgain() {
    const live = liveSong();
    if (!play || !live || live.song_id !== play.songId || !play.steps.length || play.order !== orderOf(live)) return;
    play.step = -1;
    play.seen = AL.state.slide;
    play.follow = true;
    paint();
  }

  // ----- the bar ------------------------------------------------------------------------------------------------
  function paint() {
    const song = liveSong();
    const chip = $('live-tracks');
    chip.hidden = !song;
    chip.textContent = hasParts(info) ? 'Tracks' : '+ Tracks';
    const bar = $('track-bar');
    bar.hidden = !play && !hasParts(info);
    bar.classList.toggle('playing', !!play);
    if (bar.hidden) return;
    const button = $('track-play');
    const words = play ? 'Stop the track' : 'Play the track';
    button.title = words;
    button.setAttribute('aria-label', words);
    button.disabled = !play && !!route() && !ready();
    // named after the song it was added for, if that isn't this one (a new song can get a deleted song's number)
    const other = !play && song && info.title && AL.cleanTitle(info.title) !== AL.cleanTitle(song.title);
    $('track-title').textContent = play ? play.title : problem || (loading ? 'Loading the track…' : other ? 'Track for “' + info.title + '”' : 'Track');
    $('track-title').title = $('track-title').textContent;
    const length = play ? play.length : ready() ? lengthOf(loaded.buffers) : 0;
    const seek = $('track-seek');
    seek.max = length;
    seek.disabled = !!play || !length;
    if (!play) { seek.value = from; $('track-time').textContent = clock(from); }
    $('track-length').textContent = clock(length);
    const able = play ? play.steps.length > 0 && !play.learn : canFollow();
    const on = play ? play.follow : follow && able;
    const chipFollow = $('track-follow');
    chipFollow.disabled = !able;
    chipFollow.setAttribute('aria-pressed', String(on));
    chipFollow.title = able ? 'The slides change by themselves with the track'
      : play && play.learn ? 'Learning the slides now' : info && info.steps.length ? 'This song’s slides were changed since. Press Learn slides again.' : 'Press Learn slides once at rehearsal first';
    const learn = $('track-learn');
    const learning = !!(play && play.learn);
    learn.textContent = learning ? '■ Finish' : '● Learn slides';
    learn.classList.toggle('learning', learning);
    learn.disabled = !learning && (!!play || !ready());
    learn.title = learning ? 'Keep the slide times so far' : 'Play from the start and move the slides yourself once; next time they follow the track';
    const volumes = info && (!play || play.songId === info.songId) ? info.volumes : null;
    $('track-volume').disabled = !volumes;
    if (volumes && document.activeElement !== $('track-volume')) $('track-volume').value = volumes.music;
  }
  function volume(part, value, keep) {
    if (!info) return;
    info.volumes[part] = value;
    if (play && play.songId === info.songId && play.gains[part]) play.gains[part].gain.setTargetAtTime(level(value), ctx.currentTime, 0.03);
    if (keep) send(info.songId + '/change', { volumes: { [part]: value } }).catch((e) => AL.toast(e.message));
  }

  $('track-play').addEventListener('click', (e) => {
    e.currentTarget.blur();  // Space goes back to meaning NEXT
    if (play) stop();
    else if (!route()) openPanel('Choose what this computer plays first.');
    else start(false);
  });
  $('track-learn').addEventListener('click', (e) => { e.currentTarget.blur(); if (play && play.learn) finishLearning(); else start(true); });
  $('track-follow').addEventListener('click', (e) => {
    e.currentTarget.blur();
    if (!play) follow = !follow;
    else if (play.follow) play.follow = false;
    else followAgain();
    paint();
  });
  $('track-seek').addEventListener('input', (e) => { from = +e.target.value; $('track-time').textContent = clock(from); });
  $('track-seek').addEventListener('change', (e) => e.target.blur());
  $('track-volume').addEventListener('input', (e) => volume('music', +e.target.value, false));
  $('track-volume').addEventListener('change', (e) => { volume('music', +e.target.value, true); e.target.blur(); });

  // ----- the Tracks window ----------------------------------------------------------------------------------------
  let editing = 0;
  const say = (text) => { $('tr-status').textContent = text || ''; };
  function changed(songId, got) {
    if (info && info.songId === songId) {
      info = Object.assign({ songId }, got);
      loadSound();
      paint();
      if (AL.paintTimings) AL.paintTimings();
    }
    if (editing === songId) drawRows();
  }
  function drawRows() {
    $('tr-rows').replaceChildren(...PARTS.map(([part, name]) => {
      const songId = editing;
      const have = info.parts[part];
      const file = el('input', { type: 'file', accept: '.wav,.mp3,.m4a,.aac,.flac,.ogg,audio/*', hidden: true, 'data-part': part });
      file.addEventListener('change', () => file.files[0] && add(songId, part, file.files[0]));
      const slider = el('input', { type: 'range', min: '0', max: '100', value: String(info.volumes[part]), 'aria-label': name + ' volume', disabled: !have });
      slider.addEventListener('input', () => { volume(part, +slider.value, false); paint(); });
      slider.addEventListener('change', () => volume(part, +slider.value, true));
      return el('tr', {}, el('th', { text: name, scope: 'row' }),
        el('td', { class: 'tr-file' + (have ? '' : ' muted'), text: have ? have.name : 'No file', title: have ? have.name : null }),
        el('td', {}, slider),
        el('td', {}, file, el('button', { class: 'chip small', type: 'button', text: have ? 'Change…' : 'Choose file…', onclick: () => file.click() }),
          have ? el('button', { class: 'chip small', type: 'button', text: 'Remove', 'aria-label': 'Remove ' + name, onclick: () => remove(songId, part) }) : null));
    }));
  }
  async function add(songId, part, file) {
    say('Checking ' + file.name + '…');
    try {
      try { await audio().decodeAudioData(await file.arrayBuffer()); } catch (e) { throw new Error('This computer can’t play ' + file.name + '. Try a WAV or MP3 file.'); }
      say('Adding ' + file.name + '…');
      const form = new FormData();
      form.append('file', file, file.name);
      changed(songId, await send(songId + '/' + part, form));
      say(file.name + ' added.');
    } catch (e) { say(e.message); }
  }
  async function remove(songId, part) {
    if (play && play.songId === songId) { say('Stop the track first.'); return; }
    try { changed(songId, await send(songId + '/remove', { part })); say('Removed. Your own copy of the file isn’t touched.'); } catch (e) { say(e.message); }
  }
  async function drawDevices() {
    const row = $('tr-device-row');
    let outputs = [];
    try { outputs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'audiooutput' && d.label && d.deviceId && !['default', 'communications'].includes(d.deviceId)); } catch (e) { /* not on this page */ }
    row.hidden = !('setSinkId' in AudioContext.prototype) || !(outputs.length || device());
    const options = [['', 'This computer’s usual output'], ...outputs.map((d) => [d.deviceId, d.label])];
    if (device() && !options.some(([id]) => id === device())) options.push([device(), 'The chosen output (not connected)']);
    $('tr-device').replaceChildren(...options.map(([value, text]) => el('option', { value, text })));
    $('tr-device').value = device();
  }
  function openPanel(message) {
    const song = liveSong();
    if (!song || !info || info.songId !== song.song_id) return;
    editing = info.songId;
    $('tr-title').textContent = 'Tracks for ' + AL.cleanTitle(song.title);
    $('tr-route').value = route();
    say(message);
    drawRows();
    drawDevices();
    $('tracks').hidden = false;
    $('tr-close').focus();
  }
  const closePanel = () => { $('tracks').hidden = true; editing = 0; };
  $('live-tracks').addEventListener('click', () => openPanel());
  $('tr-close').addEventListener('click', closePanel);
  $('tracks').addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') closePanel(); });
  $('tr-route').addEventListener('change', (e) => { store.set('al.tracks.route', e.target.value); say(play ? 'This starts with the next Play.' : ''); loadSound(); paint(); });
  $('tr-device').addEventListener('change', (e) => { store.set('al.tracks.device', e.target.value); if (play) say('This starts with the next Play.'); });
  if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
    navigator.mediaDevices.addEventListener('devicechange', async () => {
      if (!$('tracks').hidden) drawDevices();
      if (!play || !device()) return;
      const outputs = await navigator.mediaDevices.enumerateDevices();
      if (play && !outputs.some((d) => d.deviceId === device())) {  // never let the click jump to other speakers
        stop();
        AL.toast('The track stopped: its sound output was unplugged.');
      }
    });
  }

  AL.tracks = { playing: () => !!play, has: (songId) => !!(info && info.songId === songId && hasParts(info)),
    // for tests
    _state: () => ({ play: play && { at: place(), follow: play.follow, learning: !!play.learn }, ready: ready(), problem }), _connect: (context, buffers, volumes, split) => { const was = ctx; ctx = context; try { return connect(buffers, volumes, split); } finally { ctx = was; } } };
  setInterval(tick, 100);
  paint();
})();

/*
 * Band view: the service's songs with chords, for any phone, tablet or laptop on the church Wi-Fi, and the same page
 * as a single file to practise from at home (the "band pack": the songs are inside it as window.BAND_PACK).
 *
 * Chords are kept in the songs as OpenLP inline chords ("[G]Way maker"). Each musician can transpose and set a
 * capo on their own device; that doesn't change the song for anyone else.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const PACK = window.BAND_PACK || null;
  const API = '/api/sunday-prep';
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private window */ } },
  };
  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => {
      if (v == null || v === false) return;
      if (k === 'text') node.textContent = v;
      else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? '' : v);
    });
    children.forEach((c) => c != null && node.append(c));
    return node;
  };

  const view = { items: [], now: { item: null, tag: null }, follow: store.get('band.follow') !== 'off', lastPlace: null, editing: null };

  // ----- chords -------------------------------------------------------------------------------------------------
  const SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const FLAT = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
  const FLAT_KEYS = ['F', 'Bb', 'Eb', 'Ab', 'Db', 'Dm', 'Gm', 'Cm', 'Fm', 'Bbm', 'Ebm'];  // F# rather than Gb
  function noteIndex(note) {
    const n = note.replace('♯', '#').replace('♭', 'b');
    let i = SHARP.indexOf(n);
    if (i < 0) i = FLAT.indexOf(n);
    if (i < 0 && n === 'Cb') i = 11;
    if (i < 0 && n === 'Fb') i = 4;
    if (i < 0 && n === 'E#') i = 5;
    if (i < 0 && n === 'B#') i = 0;
    return i;
  }
  function moveNote(note, steps, flats) {
    const i = noteIndex(note);
    if (i < 0) return note;
    return (flats ? FLAT : SHARP)[((i + steps) % 12 + 12) % 12];
  }
  // "D/F#" up 2 -> "E/G#"; anything that isn't a chord is left alone
  function transpose(chord, steps, flats) {
    if (!steps) return chord;
    return chord.replace(/([A-G](?:#|b|♯|♭)?)/g, (m, note, offset, whole) => {
      // only the root and the note after "/" are notes; "add9", "sus", "dim" letters aren't A-G uppercase anyway
      if (offset > 0 && whole[offset - 1] !== '/') return m;
      return moveNote(note, steps, flats);
    });
  }
  const usesFlats = (key) => FLAT_KEYS.includes(key);
  function keyAfter(key, steps) {
    if (!key) return '';
    const minor = /m$/.test(key);
    const root = key.replace(/m$/, '');
    const sharp = moveNote(root, steps, false) + (minor ? 'm' : '');
    const flat = moveNote(root, steps, true) + (minor ? 'm' : '');
    return usesFlats(flat) ? flat : sharp;
  }

  // "[G]Way maker, [D/F#]miracle" -> [{ ch: '', txt: '' }, { ch: 'G', txt: 'Way maker, ' }, ...]
  function segments(line) {
    const parts = String(line).split(/\[([^\]]{1,12})\]/);
    const out = [{ ch: '', txt: parts[0] }];
    for (let i = 1; i < parts.length; i += 2) out.push({ ch: parts[i], txt: parts[i + 1] || '' });
    return out.filter((s, i) => i > 0 || s.txt);
  }

  // ----- per-device settings -----------------------------------------------------------------------------------
  const num = (k, d) => { const v = parseInt(store.get(k), 10); return Number.isFinite(v) ? v : d; };
  const songSteps = (id) => num('band.t.' + id, 0);
  const songCapo = (id) => num('band.c.' + id, 0);
  function applyLook() {
    document.documentElement.style.setProperty('--size', num('band.size', 20) + 'px');
    const light = store.get('band.theme') === 'light';
    document.documentElement.dataset.theme = light ? 'light' : 'dark';
    $('theme-toggle').textContent = light ? 'Dark' : 'Light';
    const chords = store.get('band.chords') !== 'off';
    document.body.classList.toggle('hide-chords', !chords);
    $('chords-toggle').setAttribute('aria-pressed', String(chords));
    $('follow-toggle').setAttribute('aria-pressed', String(view.follow));
  }

  // ----- drawing the set ----------------------------------------------------------------------------------------
  const SHORT = { v: 'V', c: 'C', b: 'B', p: 'PC', i: 'Intro', e: 'End', o: 'Int' };
  const shortTag = (tag) => (SHORT[tag[0]] || tag[0].toUpperCase()) + (tag[0] === 'v' || tag.slice(1) !== '1' ? tag.slice(1) : '');

  function drawLine(line, steps, flats) {
    const segs = segments(line);
    const hasChords = segs.some((s) => s.ch);
    return el('div', { class: 'line' }, ...segs.map((s) => el('span', { class: 'seg' },
      hasChords ? el('span', { class: 'ch', text: s.ch ? transpose(s.ch, steps, flats) : ' ' }) : null,
      el('span', { class: 'ly', text: s.txt || (s.ch ? ' ' : '') }))));
  }

  function drawSections(song, steps, flats) {
    const byTag = new Map(song.sections.map((s) => [s.tag, s]));
    const order = song.order && song.order.length ? song.order : song.sections.map((s) => s.tag);
    return order.filter((t) => byTag.has(t)).map((tag, i) => {
      const s = byTag.get(tag);
      return el('section', { class: 'section', 'data-tag': tag, 'data-pos': String(i) },
        el('h3', { text: s.name }), ...s.lines.map((line) => drawLine(line, steps, flats)));
    });
  }

  function drawSong(song) {
    const steps = songSteps(song.id);
    const capo = songCapo(song.id);
    const soundKey = keyAfter(song.key, steps);
    const shapes = steps - capo;
    const flats = usesFlats(keyAfter(song.key, shapes)) || (!song.key && false);
    const card = el('article', { class: 'song', id: 'song-' + song.item, 'data-item': song.item });
    const redraw = () => { card.replaceWith(drawSong(song)); markLive(); };
    const setSteps = (n) => { store.set('band.t.' + song.id, String(((n + 6) % 12 + 12) % 12 - 6)); redraw(); };
    const capoSelect = el('select', { 'aria-label': 'Capo for ' + song.title, title: 'Capo: the chords change to the shapes you play',
      onchange: (e) => { store.set('band.c.' + song.id, e.target.value); redraw(); } },
    ...Array.from({ length: 8 }, (_, i) => {
      const o = el('option', { value: String(i), text: i ? 'Capo ' + i : 'No capo' });
      if (i === capo) o.selected = true;
      return o;
    }));
    const keyText = soundKey ? 'Key ' + soundKey + (capo ? ' (' + keyAfter(song.key, shapes) + ' shapes)' : '') : (steps ? (steps > 0 ? '+' : '') + steps : 'Key —');
    card.append(...[
      el('div', { class: 'song-head' },
        el('h2', {}, document.createTextNode(song.title), el('span', { class: 'who', text: song.authors && song.authors.length ? song.authors.join(', ') : '' })),
        el('div', { class: 'song-tools' },
          el('button', { class: 'tool', type: 'button', 'aria-label': 'Down a semitone', title: 'Down a semitone', text: '−', onclick: () => setSteps(steps - 1) }),
          el('span', { class: 'key', text: keyText }),
          el('button', { class: 'tool', type: 'button', 'aria-label': 'Up a semitone', title: 'Up a semitone', text: '+', onclick: () => setSteps(steps + 1) }),
          capoSelect,
          el('button', { class: 'tool tempo', type: 'button', title: 'Click for this song', 'aria-label': 'Click for ' + song.title,
            text: tempoOf(song) ? '♩ ' + tempoOf(song).bpm : '♩ Click', onclick: () => openClick(song) }),
          song.practice ? el('a', { class: 'tool', href: song.practice, target: '_blank', rel: 'noopener', text: '▶ Practice' }) : null,
          PACK ? null : el('button', { class: 'tool', type: 'button', text: 'Edit chart', onclick: () => openEditor(song) }))),
      el('p', { class: 'order', text: 'Order: ' + (song.order || []).map(shortTag).join(' ') }),
      song.has_chords ? null : el('p', { class: 'no-chords', text: 'No chords in this song yet' + (PACK ? '.' : ': tap Edit chart and paste the chart.') }),
      ...drawSections(song, shapes, flats)].filter(Boolean));
    return card;
  }

  function draw() {
    const set = $('set');
    const songs = view.items.filter((i) => i.kind === 'song');
    if (!view.items.length) { set.replaceChildren(el('p', { class: 'muted empty', text: 'No service is open yet.' })); $('jump').replaceChildren(); return; }
    set.replaceChildren(...view.items.map((item) => (item.kind === 'song' ? drawSong(item) : el('div', { class: 'divider', text: String(item.title || item.kind).replace(/^Sunday Prep:\s*/i, '').replace(/\.[A-Za-z0-9]{2,4}$/, '') }))));
    $('jump').replaceChildren(...songs.map((s) => el('a', { href: '#song-' + s.item, 'data-item': s.item, text: s.title })));
    if (!songs.length) set.append(el('p', { class: 'muted empty', text: 'There are no songs in this service yet.' }));
    markLive();
  }

  // ----- following the screen -------------------------------------------------------------------------------------
  function markLive() {
    document.querySelectorAll('.song.live, .section.live, .jump a.live').forEach((n) => n.classList.remove('live'));
    const { item, tag } = view.now;
    followClick();
    if (!item) return;
    const card = document.getElementById('song-' + item);
    if (!card) return;
    card.classList.add('live');
    const chip = document.querySelector('.jump a[data-item="' + CSS.escape(item) + '"]');
    if (chip) chip.classList.add('live');
    const sections = [...card.querySelectorAll('.section[data-tag="' + CSS.escape(tag || '') + '"]')];
    if (!sections.length) return;
    // a chorus is played several times: take the next one after where we were
    const last = view.lastPlace && view.lastPlace.item === item ? view.lastPlace.pos : -1;
    const target = sections.find((s) => +s.dataset.pos > last) || sections[0];
    target.classList.add('live');
    const place = { item, pos: +target.dataset.pos, tag };
    const moved = !view.lastPlace || view.lastPlace.item !== place.item || view.lastPlace.tag !== place.tag;
    view.lastPlace = place;
    if (moved && view.follow && !view.editing) target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  async function getJson(path) {
    const r = await fetch(API + path, { cache: 'no-store' });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }
  let setKey = '';
  async function loadSet() {
    try {
      const data = await getJson('/band/set');
      const key = JSON.stringify(data.items);
      view.now = data.now || view.now;
      if (key !== setKey) { setKey = key; view.items = data.items; if (!view.editing) draw(); } else markLive();
      $('when').textContent = 'From the church computer · follows the screen';
    } catch (e) { $('when').textContent = 'Can’t reach the church computer. Check the Wi-Fi.'; }
  }
  async function pollNow() {
    try {
      const now = await getJson('/band/now');
      if (now.item !== view.now.item || now.tag !== view.now.tag) { view.now = now; markLive(); }
    } catch (e) { /* the next try will do */ }
  }

  // ----- the click ------------------------------------------------------------------------------------------------
  // Made by this device, for whoever runs it into the band's in-ears. One bar is drawn as sound and looped, so it
  // stays exactly in time however busy the page is, and nothing that happens on the Wi-Fi or the church computer
  // can stop it. The tempo is kept with the song; a change here is this device's own until it is saved.
  // Before the click a voice says the song's name: a kept sound (band_names.py), or else the device's own voice.
  const BEATS = { '4/4': 4, '3/4': 3, '2/4': 2, '6/8': 6, '12/8': 12 };
  const DEFAULT_TEMPO = { bpm: 72, time: '4/4' };
  const AFTER_NAME = 0.4;  // seconds between the name and beat 1
  const click = { song: null, tempo: DEFAULT_TEMPO, ctx: null, gain: null, on: null, naming: null, turn: 0, taps: [], recording: null };
  const songs = () => view.items.filter((i) => i.kind === 'song');
  const goodTempo = (t) => !!t && t.bpm >= 30 && t.bpm <= 300 && !!BEATS[t.time];
  function ownTempo(song) {
    let own = null;
    try { own = JSON.parse(store.get('band.b.' + song.id)); } catch (e) { /* none */ }
    return goodTempo(own) ? own : null;
  }
  const tempoOf = (song) => ownTempo(song) || (goodTempo(song.tempo) ? song.tempo : null);
  const accent = (time, beat) => (beat === 0 ? 2 : time.endsWith('/8') && beat % 3 === 0 ? 1 : 0);  // 6/8: ONE two three FOUR five six
  const clicking = () => !!(click.on || click.naming);

  // one tick of an old wind-up metronome: a tap of the wood (noise) and the short ring of the case
  function tick(rate, strong) {
    const out = new Float32Array(Math.round(rate * 0.05));
    let seed = 1;
    let top = 0;
    for (let i = 0; i < out.length; i += 1) {
      const t = i / rate;
      seed = (seed * 16807) % 2147483647;
      const noise = seed / 1073741824 - 1;
      out[i] = 0.7 * noise * Math.exp(-t * 500) + Math.sin(2 * Math.PI * [1900, 2000, 2200][strong] * t + 0.6) * Math.exp(-t * 160);
      top = Math.max(top, Math.abs(out[i]));
    }
    return out.map((v) => v / top * [0.6, 0.75, 1][strong]);
  }
  function barOfClicks(context, { bpm, time }) {
    const rate = context.sampleRate;
    const beats = BEATS[time];
    const buffer = context.createBuffer(1, Math.round(beats * 60 / bpm * rate), rate);
    const data = buffer.getChannelData(0);
    for (let beat = 0; beat < beats; beat += 1) {
      const from = Math.round(beat * 60 / bpm * rate);
      data.set(tick(rate, accent(time, beat)).subarray(0, data.length - from), from);
    }
    return buffer;
  }
  const level = () => Math.pow(num('band.clickvol', 70) / 100, 2);
  function audio() {
    if (!click.ctx) {
      click.ctx = new (window.AudioContext || window.webkitAudioContext)();
      click.gain = click.ctx.createGain();
      click.gain.connect(click.ctx.destination);
    }
    click.gain.gain.value = level();
    return click.ctx.resume();
  }

  // ----- the songs' names -----
  const names = new Map();  // title -> {version, bytes (a promise), sound}
  const fromBase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;
  // read before it is needed, so that Start never waits for the Wi-Fi
  function readName(song) {
    if (!song.spoken) { names.delete(song.title); return null; }
    let kept = names.get(song.title);
    if (!kept || kept.version !== song.spoken) {
      const bytes = PACK ? Promise.resolve(fromBase64(song.sound || ''))
        : fetch(API + '/band/name?title=' + encodeURIComponent(song.title), { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.arrayBuffer(); });
      kept = { version: song.spoken, bytes, sound: null };
      names.set(song.title, kept);
      bytes.catch(() => { if (names.get(song.title) === kept) names.delete(song.title); });  // try again next time
    }
    return kept;
  }
  async function nameSound(song) {
    const kept = readName(song);
    if (!kept) return null;
    try {
      if (!kept.sound) {
        const bytes = await Promise.race([kept.bytes, new Promise((_, no) => { setTimeout(() => no(new Error('slow')), 1500); })]);
        kept.sound = await click.ctx.decodeAudioData(bytes.slice(0));
      }
      return kept.sound;
    } catch (e) { return null; }
  }
  // the device's own voice, an Australian one if it has it; then() when it has finished
  function speak(title, then) {
    const speech = window.speechSynthesis;
    const voices = speech ? speech.getVoices() : [];
    if (!voices.length) { then(false); return; }
    let done = false;
    const finish = () => { if (!done) { done = true; clearTimeout(late); then(true); } };
    const late = setTimeout(finish, 5000);  // some voices never say they have finished
    const words = new SpeechSynthesisUtterance(title);
    const khmer = /[\u1780-\u17FF]/.test(title);
    words.lang = khmer ? 'km-KH' : 'en-AU';
    const lang = (v) => v.lang.replace('_', '-').toLowerCase();
    const voice = voices.find((v) => lang(v) === words.lang.toLowerCase()) || voices.find((v) => lang(v).startsWith(khmer ? 'km' : 'en'));
    if (voice) words.voice = voice;
    words.volume = level();
    words.onend = finish;
    words.onerror = finish;
    speech.speak(words);
    click.words = words;  // Chrome forgets to say "end" for one nothing holds on to
  }
  const quiet = () => {
    click.turn += 1;
    if (click.naming && click.naming.source) click.naming.source.stop();
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    click.naming = null;
  };
  // say the name, then call then(when the click may start, on the audio clock)
  async function sayName(song, then) {
    const { turn } = click;
    click.naming = { song };
    const sound = await nameSound(song);
    if (turn !== click.turn) return;
    if (sound) {
      const source = click.ctx.createBufferSource();
      const at = click.ctx.currentTime + 0.05;
      source.buffer = sound;
      source.connect(click.gain);
      source.start(at);
      click.naming = { song, source };
      source.onended = () => { if (turn === click.turn) { click.naming = null; paintClick(); } };
      then(at + sound.duration + AFTER_NAME);
    } else {
      speak(song.title, (spoke) => {
        if (turn !== click.turn) return;
        click.naming = null;
        then(click.ctx.currentTime + (spoke ? AFTER_NAME : 0.05));
        paintClick();
      });
    }
    paintClick();
  }
  async function hearName(song) {
    stopClick();
    try { await audio(); } catch (e) { return; }
    sayName(song, () => {});
  }

  // ----- playing -----
  async function startClick() {
    const { song } = click;
    if (!song) return;
    if (!tempoOf(song)) { clickNote(NO_TEMPO); return; }
    stopSound();
    const { turn } = click;
    clickNote('');
    try { await audio(); } catch (e) { clickNote('This device couldn’t play the click.'); return; }
    if (turn !== click.turn) return;
    if (store.get('band.say') === 'off') playFrom(click.ctx.currentTime + 0.05);
    else sayName(song, playFrom);
    paintClick();
  }
  function playFrom(at) {
    if (click.on) click.on.source.stop(at);
    const source = click.ctx.createBufferSource();
    source.buffer = barOfClicks(click.ctx, click.tempo);
    source.loop = true;
    source.connect(click.gain);
    source.start(at);
    const before = click.on && at > click.ctx.currentTime + 0.06 ? click.on : null;  // still sounding until then
    if (before) before.before = null;
    click.on = { source, at, bar: source.buffer.duration, beats: BEATS[click.tempo.time], before };
    paintClick();
  }
  function stopSound() {
    quiet();
    if (click.on) [click.on, click.on.before].forEach((c) => { if (c) c.source.stop(); });
    click.on = null;
  }
  function stopClick() {
    stopSound();
    paintClick();
    followClick();  // the screen may be on the next song by now
  }
  function setTempo(change) {
    const next = Object.assign({}, click.tempo, change);
    next.bpm = Math.max(30, Math.min(300, Math.round(next.bpm)));
    click.tempo = next;
    const song = click.song;
    if (song) {
      const saved = song.tempo && song.tempo.bpm === next.bpm && song.tempo.time === next.time;
      store.set('band.b.' + song.id, saved ? '' : JSON.stringify(next));
      paintTempo(song);
    }
    if (click.on) {  // the new tempo comes in on the next beat 1
      const now = click.ctx.currentTime;
      const { at, bar, before } = click.on;
      if (now < at && before) {  // changed again before the last change was heard
        const playing = before;
        click.on.source.stop();
        click.on = playing;
        playFrom(at);
      } else playFrom(now < at ? at : at + Math.ceil((now + 0.02 - at) / bar) * bar);
    }
    clickNote('');
    paintClick();
  }
  function tap() {
    const now = performance.now();
    if (click.taps.length && now - click.taps[click.taps.length - 1] > 2200) click.taps = [];
    click.taps.push(now);
    click.taps = click.taps.slice(-9);
    const n = click.taps.length;
    if (n >= 4) setTempo({ bpm: 60000 * (n - 1) / (now - click.taps[0]) });
    else clickNote('Keep tapping…');
  }
  const NO_TEMPO = 'No tempo saved for this song yet. Press Tap in time with it, four times or more, or type its BPM.';
  const clickNote = (text) => { $('click-note').textContent = text; };
  function paintTempo(song) {
    const button = document.querySelector('#song-' + CSS.escape(song.item) + ' .tempo');
    const tempo = tempoOf(song);
    if (button) button.textContent = tempo ? '♩ ' + tempo.bpm : '♩ Click';
  }

  // ----- the click's screens: the song list, chords, big beats, and setting the songs up -----
  const wide = window.matchMedia('(min-width: 900px)');
  const inClick = () => document.body.classList.contains('with-click');
  function showView(name) {
    document.body.dataset.view = name;
    document.querySelectorAll('#click-tabs button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.view === name || (wide.matches && name === 'songs' && b.dataset.view === 'chords'))));
    if (name !== 'setup') followClick();
    paintClick();
  }
  const songInfo = (song) => { const key = keyAfter(song.key, songSteps(song.id)); return [key ? 'Key ' + key : '', tempoOf(song) ? tempoOf(song).time : ''].filter(Boolean).join(' · '); };
  const isPlaying = (song) => clicking() && !!click.song && click.song.item === song.item;
  function pressSong(song) {
    if (isPlaying(song)) { stopClick(); return; }
    pickSong(song);
    startClick();
  }
  function playButton(song) {
    const playing = isPlaying(song);
    if (!playing && !tempoOf(song)) return el('button', { class: 'go unset', type: 'button', 'data-focus': 'go' + song.item, 'aria-label': 'Set the tempo of ' + song.title, text: 'Set tempo', onclick: () => pickSong(song) });
    return el('button', { class: 'go' + (playing ? ' on' : ''), type: 'button', 'data-focus': 'go' + song.item, 'aria-label': (playing ? 'Stop ' : 'Start ') + song.title, text: playing ? 'Stop' : 'Start', onclick: () => pressSong(song) });
  }
  function drawRow(song) {
    const tempo = tempoOf(song);
    const chosen = click.song && click.song.item === song.item;
    return el('li', { class: 'row' + (chosen ? ' chosen' : ''), 'data-item': song.item }, playButton(song),
      el('button', { class: 'row-song', type: 'button', 'data-focus': 'song' + song.item, 'aria-pressed': String(!!chosen), title: 'Show this song',
        onclick: () => { if (clicking() && !chosen) clickNote('Press Stop first, or press Start beside the song you want.'); else { pickSong(song); if (!wide.matches) showView('chords'); } } },
      el('strong', { text: song.title }), el('span', { class: 'muted', text: songInfo(song) }),
      view.now.item === song.item ? el('span', { class: 'on-screen', text: 'On the screen now' }) : null),
      el('span', { class: 'row-bpm', text: tempo ? tempo.bpm : '–' }));
  }
  function drawSetup(song) {
    const act = (work) => () => { if (!click.song || click.song.item !== song.item) pickSong(song); work(); };
    const id = (what) => ({ type: 'button', 'data-focus': what + song.item });
    const tempo = tempoOf(song);
    const recording = click.recording && click.recording.title === song.title;
    const tapButton = el('button', Object.assign(id('tap'), { class: 'tool', text: 'Tap', 'aria-label': 'Tap the tempo of ' + song.title, onpointerdown: act(tap),
      onkeydown: (e) => { if (!e.repeat && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); act(tap)(); } } }));
    const time = el('select', { 'data-focus': 'time' + song.item, 'aria-label': 'Time signature of ' + song.title, onchange: (e) => { const { value } = e.target; act(() => setTempo({ time: value }))(); } },
      ...Object.keys(BEATS).map((t) => el('option', { text: t, selected: t === (tempo || DEFAULT_TEMPO).time })));
    const bpm = el('input', { type: 'number', min: 30, max: 300, inputmode: 'numeric', value: tempo ? tempo.bpm : null, placeholder: '–', 'data-focus': 'bpm' + song.item, 'aria-label': 'BPM of ' + song.title,
      onchange: (e) => { const value = +e.target.value; if (value) act(() => setTempo({ bpm: value }))(); } });
    return el('li', { class: 'row setup-row' + (click.song && click.song.item === song.item ? ' chosen' : ''), 'data-item': song.item },
      el('div', { class: 'setup-song' }, el('strong', { text: song.title }), el('span', { class: 'muted', text: song.spoken ? 'Name recorded' : 'Name said by this device’s voice' })),
      el('div', { class: 'setup-group' },
        el('button', Object.assign(id('hear'), { class: 'tool', text: 'Hear name', 'aria-label': 'Hear the name ' + song.title, onclick: () => hearName(song) })),
        PACK ? null : el('button', Object.assign(id('rec'), { class: 'tool' + (recording ? ' recording' : ''), text: recording ? 'Stop recording' : 'Record', 'aria-label': (recording ? 'Stop recording ' : 'Record the name ') + song.title, onclick: () => record(song) })),
        PACK || !song.spoken ? null : el('button', Object.assign(id('del'), { class: 'tool', text: 'Remove', 'aria-label': 'Remove the recorded name of ' + song.title, onclick: () => keepName(song.title, '') }))),
      el('div', { class: 'setup-group' }, tapButton,
        el('button', Object.assign(id('down'), { class: 'tool', text: '−', 'aria-label': 'Slower', onclick: act(() => setTempo({ bpm: click.tempo.bpm - 1 })) })),
        el('label', { class: 'bpm' }, bpm, el('span', { class: 'muted', text: 'BPM' })),
        el('button', Object.assign(id('up'), { class: 'tool', text: '+', 'aria-label': 'Faster', onclick: act(() => setTempo({ bpm: click.tempo.bpm + 1 })) })), time),
      el('div', { class: 'setup-group' }, playButton(song), PACK ? null
        : ownTempo(song) ? el('button', Object.assign(id('save'), { class: 'tool save', text: 'Save', 'aria-label': 'Save the tempo of ' + song.title, onclick: act(saveTempo) }))
          : el('span', { class: 'state ' + (tempo ? 'good' : 'none'), text: tempo ? 'Saved' : 'Not set' })));
  }
  // drawn again only when something in it changed, and without losing the place of someone using the keyboard
  function fill(list, draw, key) {
    if (list.dataset.key === key) return;
    list.dataset.key = key;
    const at = document.activeElement && list.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    list.replaceChildren(...songs().map(draw));
    const again = at && list.querySelector('[data-focus="' + CSS.escape(at) + '"]');
    if (again) again.focus({ preventScroll: true });
  }
  function paintClick() {
    const { song, tempo, on } = click;
    const set = song && tempoOf(song);
    const playing = clicking();
    document.querySelectorAll('.song').forEach((card) => card.classList.toggle('chosen', !!song && card.dataset.item === song.item));
    $('click-title').textContent = song ? song.title : 'No songs in this service yet';
    $('now-title').textContent = song ? song.title : 'No songs in this service yet';
    $('now-info').textContent = song ? songInfo(song) : '';
    ['now-cue', 'click-cue'].forEach((id) => {
      $(id).textContent = !song ? '' : click.naming ? 'Saying the song’s name' : playing ? 'Now playing' : 'Chosen song';
      $(id).className = 'cue' + (click.naming ? ' naming' : playing ? ' playing' : '');
    });
    $('click-play').textContent = playing ? '■ Stop' : '▶ Start';
    $('click-play').classList.toggle('on', playing);
    $('click-play').disabled = !playing && !set;
    $('click-one').disabled = !on;
    if (document.activeElement !== $('click-bpm')) $('click-bpm').value = set ? tempo.bpm : '';
    $('click-time').value = tempo.time;
    ['click-beats', 'big-beats'].forEach((id) => {
      if ($(id).childElementCount !== BEATS[tempo.time]) $(id).replaceChildren(...Array.from({ length: BEATS[tempo.time] }, (_, i) => el('i', { text: id === 'big-beats' ? i + 1 : null })));
    });
    $('click-save').hidden = !song || !ownTempo(song);
    const say = store.get('band.say') !== 'off';
    $('say').setAttribute('aria-pressed', String(say));
    $('say').textContent = say ? 'On' : 'Off';
    if (!inClick()) return;
    const key = JSON.stringify([songs().map((s) => [s.item, s.title, s.spoken, songInfo(s), tempoOf(s), !!ownTempo(s)]), song && song.item, playing, view.now.item, click.recording && click.recording.title]);
    fill($('list'), drawRow, key);
    fill($('setup-list'), drawSetup, key);
    $('setup-ready').textContent = songs().filter((s) => tempoOf(s) && (PACK || !ownTempo(s))).length + ' of ' + songs().length + ' songs ready';
  }
  function pickSong(song) {
    if (clicking() && click.song && song.item !== click.song.item) stopSound();
    click.song = song;
    click.taps = [];
    click.tempo = tempoOf(song) || DEFAULT_TEMPO;
    clickNote(tempoOf(song) ? '' : NO_TEMPO);
    paintClick();
  }
  function showClick(shown) {
    $('click-bar').hidden = !shown;
    document.body.classList.toggle('with-click', shown);
    $('click-toggle').textContent = shown ? 'Back to all charts' : 'Click';
    store.set('band.click', shown ? 'on' : 'off');
    if (!shown) { stopClick(); return; }
    if (!document.body.dataset.view) showView(wide.matches ? 'chords' : 'songs');
    songs().forEach(readName);
    if (window.speechSynthesis) window.speechSynthesis.getVoices();  // some browsers only look for them when asked
    if (!click.song) followClick();
    if (!click.song && songs().length) pickSong(songs()[0]);
    paintClick();
  }
  function openClick(song) { showClick(true); if (!click.song || click.song.item !== song.item) pickSong(song); }
  // a new song on the screen is made ready, but never while a click is playing: the musician decides when it stops
  function followClick() {
    if (!inClick()) return;
    songs().forEach(readName);
    if (click.song) {  // the set was read again: use the newest copy of the song
      const fresh = songs().find((i) => i.item === click.song.item);
      if (fresh) { click.song = fresh; if (!clicking()) click.tempo = tempoOf(fresh) || click.tempo; } else if (!clicking()) click.song = null;
    }
    const live = songs().find((i) => i.item === view.now.item);
    if (live && !clicking() && document.body.dataset.view !== 'setup' && click.liveItem !== live.item) { click.liveItem = live.item; pickSong(live); }
    if (!click.song && songs().length) pickSong(songs()[0]);
    paintClick();
  }
  async function saveTempo() {
    const { song, tempo } = click;
    if (!song) return;
    try {
      const got = await signedIn(() => send('/band/tempo', { song_id: song.id, bpm: tempo.bpm, time: tempo.time }));
      view.items.forEach((i) => { if (i.kind === 'song' && i.id === song.id) i.tempo = got.tempo; });
      store.set('band.b.' + song.id, '');
      setKey = '';
      clickNote('Saved with the song.');
    } catch (e) { clickNote('Kept on this device only. ' + (e.signIn ? 'Sign in to save it for everyone.' : e.message)); }
    paintClick();
  }
  function lights() {
    const { on, ctx } = click;
    let beat = -1;
    if (on) {
      const sounding = ctx.currentTime < on.at && on.before ? on.before : on;
      const since = ctx.currentTime - (ctx.outputLatency || ctx.baseLatency || 0) - sounding.at;
      if (since >= 0) beat = Math.floor((since % sounding.bar) / sounding.bar * sounding.beats);
    }
    ['click-beats', 'big-beats'].forEach((id) => Array.from($(id).children).forEach((dot, i) => dot.classList.toggle('on', i === beat)));
  }

  // ----- recording a song's name (church Wi-Fi only) -----
  // Any sound this browser can play becomes a small WAV: one channel, the silence cut off, and as loud as the others.
  async function toWav(bytes) {
    await audio();
    const sound = await click.ctx.decodeAudioData(bytes);
    const rate = 24000;
    const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(sound.duration * rate)), rate);
    const source = offline.createBufferSource();
    source.buffer = sound;
    source.connect(offline.destination);
    source.start();
    const all = (await offline.startRendering()).getChannelData(0);
    const top = all.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
    if (top < 0.005) throw new Error('Nothing was heard in that recording.');
    const loud = (v) => Math.abs(v) > top * 0.04;
    const from = Math.max(0, all.findIndex(loud) - rate * 0.03);
    let to = all.length;
    while (to > from && !loud(all[to - 1])) to -= 1;
    const data = all.slice(from, Math.min(all.length, to + rate * 0.12));
    if (data.length > rate * 10) throw new Error('A song’s name can be up to 10 seconds long.');
    const heard = data.filter(loud);
    const gain = Math.min(0.95 / top, 0.16 / Math.sqrt(heard.reduce((sum, v) => sum + v * v, 0) / heard.length));
    const wav = new DataView(new ArrayBuffer(44 + data.length * 2));
    [...'RIFF'].forEach((c, i) => wav.setUint8(i, c.charCodeAt(0)));
    wav.setUint32(4, 36 + data.length * 2, true);
    [...'WAVEfmt '].forEach((c, i) => wav.setUint8(8 + i, c.charCodeAt(0)));
    wav.setUint32(16, 16, true);
    wav.setUint16(20, 1, true);
    wav.setUint16(22, 1, true);
    wav.setUint32(24, rate, true);
    wav.setUint32(28, rate * 2, true);
    wav.setUint16(32, 2, true);
    wav.setUint16(34, 16, true);
    [...'data'].forEach((c, i) => wav.setUint8(36 + i, c.charCodeAt(0)));
    wav.setUint32(40, data.length * 2, true);
    data.forEach((v, i) => wav.setInt16(44 + i * 2, Math.round(v * gain * 32767), true));
    let text = '';
    new Uint8Array(wav.buffer).forEach((b) => { text += String.fromCharCode(b); });
    return btoa(text);
  }
  const setupNote = (text) => { $('setup-note').textContent = text; };
  async function keepName(title, sound) {
    try {
      const got = await signedIn(() => send('/band/name', { title, sound }));
      view.items.forEach((i) => { if (i.kind === 'song' && i.title === title) i.spoken = got.spoken; });
      setKey = '';
      setupNote(sound ? 'Saved the name of ' + title + '.' : 'Removed the recorded name of ' + title + '.');
      followClick();
      return true;
    } catch (e) { setupNote(e.signIn ? 'Not saved. Sign in to save song names.' : e.message); return false; }
  }
  async function record(song) {
    if (click.recording) { click.recording.stop(); return; }
    stopClick();
    if (!navigator.mediaDevices || !window.MediaRecorder) {  // browsers only lend the microphone to https and to the computer itself
      setupNote('This device can’t record here. Record on the church computer, or choose a sound file.');
      $('name-file').dataset.title = song.title;
      $('name-file').click();
      return;
    }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) { setupNote('The microphone isn’t allowed. Allow it in the browser, then press Record again.'); return; }
    const recorder = new MediaRecorder(stream);
    const parts = [];
    recorder.ondataavailable = (e) => parts.push(e.data);
    recorder.onstop = async () => {
      clearTimeout(limit);
      stream.getTracks().forEach((t) => t.stop());
      click.recording = null;
      paintClick();
      try { if (await keepName(song.title, await toWav(await new Blob(parts).arrayBuffer()))) hearName(songs().find((s) => s.item === song.item) || song); } catch (e) { setupNote(e.message || 'That recording couldn’t be read.'); }
    };
    const limit = setTimeout(() => recorder.stop(), 9000);
    click.recording = { title: song.title, stop: () => recorder.stop() };
    recorder.start();
    setupNote('Recording. Say the song’s name, then press Stop recording.');
    paintClick();
  }
  async function addFiles(files, title) {
    let kept = 0;
    const trouble = [];
    for (const file of files) {
      try { if (await keepName(title || file.name.replace(/\.[^.]*$/, ''), await toWav(await file.arrayBuffer()))) kept += 1; else return; } catch (e) { trouble.push(file.name); }
    }
    setKey = '';
    await loadSet();
    setupNote(kept + (kept === 1 ? ' name' : ' names') + ' saved.' + (trouble.length ? ' Couldn’t read: ' + trouble.join(', ') + '.' : ''));
  }

  // ----- signing in, when saving needs it -----
  async function signedIn(work) {
    try { return await work(); } catch (e) {
      if (!e.signIn || !(await askSignIn())) throw e;
      return work();
    }
  }
  function askSignIn() {
    const box = $('sign-in');
    $('sign-status').textContent = '';
    box.showModal();
    return new Promise((resolve) => {
      let ok = false;
      $('sign-form').onsubmit = async (event) => {
        event.preventDefault();
        ok = await login($('sign-user').value, $('sign-pass').value);
        if (ok) box.close(); else $('sign-status').textContent = 'That username and password didn’t work.';
      };
      box.onclose = () => { $('sign-pass').value = ''; resolve(ok); };
    });
  }

  // ----- the chart editor (church Wi-Fi only) -------------------------------------------------------------------
  const EDIT_NAMES = { v: 'Verse', c: 'Chorus', b: 'Bridge', p: 'Pre-Chorus', i: 'Intro', e: 'Ending', o: 'Interlude' };
  const editName = (tag) => EDIT_NAMES[tag[0]] + (tag[0] === 'v' || tag.slice(1) !== '1' ? ' ' + tag.slice(1) : '');
  // inline chords back to the familiar "chords on the line above" layout, sections in play order
  function chartText(song) {
    const byTag = new Map(song.sections.map((s) => [s.tag, s]));
    const done = new Set();
    const out = [];
    (song.order && song.order.length ? song.order : song.sections.map((s) => s.tag)).forEach((tag) => {
      const s = byTag.get(tag);
      if (!s) return;
      out.push(editName(tag));
      if (!done.has(tag)) {
        done.add(tag);
        s.lines.forEach((line) => {
          let chords = '';
          let words = '';
          segments(line).forEach((seg) => {
            if (seg.ch) {
              if (chords.length > words.length) words = words.padEnd(chords.length, ' ');
              chords = chords.padEnd(words.length, ' ') + seg.ch + ' ';
            }
            words += seg.txt;
          });
          if (chords.trim()) out.push(chords.trimEnd());
          out.push(words.trimEnd());
        });
      }
      out.push('');
    });
    return out.join('\n').trim() + '\n';
  }

  let previewTimer = null;
  async function preview() {
    try {
      const r = await fetch(API + '/band/chart-preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: $('ed-text').value }) });
      const data = await r.json();
      const song = { sections: data.sections || [], order: data.order || [] };
      $('ed-preview').replaceChildren(...drawSections(song, 0, false),
        ...(data.notes || []).map((n) => el('p', { class: 'ed-note', text: n })));
      if (!song.sections.length) $('ed-preview').append(el('p', { class: 'ed-note', text: 'Paste the chart on the left to see it here.' }));
    } catch (e) { /* preview is a nicety */ }
  }

  function openEditor(song) {
    view.editing = song;
    $('ed-title').textContent = 'Chart: ' + song.title;
    $('ed-text').value = song.has_chords || song.sections.length ? chartText(song) : '';
    $('ed-practice').value = song.practice || '';
    $('ed-status').textContent = '';
    $('ed-status').className = 'ed-status';
    $('ed-login').hidden = true;
    $('editor').hidden = false;
    preview();
    $('ed-text').focus();
  }
  function closeEditor() { $('editor').hidden = true; view.editing = null; draw(); }

  async function send(path, body) {
    const headers = { 'Content-Type': 'application/json' };
    const token = store.get('al-token');
    if (token) headers.Authorization = token;
    const r = await fetch(API + path, { method: 'POST', headers, body: JSON.stringify(body) });
    if (r.status === 401) { const e = new Error('sign in'); e.signIn = true; throw e; }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || 'Couldn’t save. Try again.');
    return data;
  }
  async function save() {
    const song = view.editing;
    if (!song) return;
    const status = $('ed-status');
    status.className = 'ed-status';
    status.textContent = 'Saving…';
    $('ed-save').disabled = true;
    try {
      let saved = await send('/band/chart', { song_id: song.id, text: $('ed-text').value });
      if (($('ed-practice').value || '') !== (song.practice || '')) saved = await send('/band/practice', { song_id: song.id, url: $('ed-practice').value });
      view.items.forEach((item, i) => { if (item.kind === 'song' && item.id === song.id) view.items[i] = Object.assign({}, saved, { item: item.item, kind: 'song' }); });
      setKey = '';
      status.textContent = 'Saved. Everyone sees the new chart; the projector still shows just the words.';
      setTimeout(closeEditor, 900);
    } catch (e) {
      status.className = 'ed-status bad';
      if (e.signIn) { $('ed-login').hidden = false; status.textContent = ''; $('ed-user').focus(); } else status.textContent = e.message;
    }
    $('ed-save').disabled = false;
  }
  async function login(username, password) {
    try {
      const r = await fetch('/api/v2/core/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password }) });
      if (!r.ok) return false;
      store.set('al-token', (await r.json()).token);
      return true;
    } catch (e) { return false; }
  }
  async function signIn(event) {
    event.preventDefault();
    if (await login($('ed-user').value, $('ed-pass').value)) { $('ed-login').hidden = true; save(); return; }
    $('ed-status').className = 'ed-status bad';
    $('ed-status').textContent = 'That username and password didn’t work.';
  }

  // ----- start --------------------------------------------------------------------------------------------------
  $('size-down').addEventListener('click', () => { store.set('band.size', String(Math.max(12, num('band.size', 20) - 2))); applyLook(); });
  $('size-up').addEventListener('click', () => { store.set('band.size', String(Math.min(40, num('band.size', 20) + 2))); applyLook(); });
  $('chords-toggle').addEventListener('click', () => { store.set('band.chords', store.get('band.chords') === 'off' ? 'on' : 'off'); applyLook(); });
  $('theme-toggle').addEventListener('click', () => { store.set('band.theme', store.get('band.theme') === 'light' ? 'dark' : 'light'); applyLook(); });
  $('follow-toggle').addEventListener('click', () => { view.follow = !view.follow; store.set('band.follow', view.follow ? 'on' : 'off'); applyLook(); if (view.follow) { view.lastPlace = null; markLive(); } });
  $('click-toggle').addEventListener('click', () => showClick($('click-bar').hidden));
  $('click-play').addEventListener('click', (e) => { e.currentTarget.blur(); if (clicking()) stopClick(); else startClick(); });
  $('click-one').addEventListener('click', (e) => { e.currentTarget.blur(); if (click.on) { quiet(); playFrom(click.ctx.currentTime + 0.05); } });
  $('click-down').addEventListener('click', () => setTempo({ bpm: click.tempo.bpm - 1 }));
  $('click-up').addEventListener('click', () => setTempo({ bpm: click.tempo.bpm + 1 }));
  $('click-tap').addEventListener('pointerdown', tap);
  $('click-tap').addEventListener('keydown', (e) => { if (!e.repeat && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); tap(); } });
  $('click-bpm').addEventListener('change', (e) => { if (+e.target.value) setTempo({ bpm: +e.target.value }); paintClick(); });
  $('click-time').addEventListener('change', (e) => { setTempo({ time: e.target.value }); e.target.blur(); });
  $('click-volume').value = num('band.clickvol', 70);
  $('click-volume').addEventListener('input', (e) => { store.set('band.clickvol', e.target.value); if (click.gain) click.gain.gain.setTargetAtTime(level(), click.ctx.currentTime, 0.02); });
  $('click-save').addEventListener('click', saveTempo);
  $('click-tabs').addEventListener('click', (e) => { if (e.target.dataset.view) showView(e.target.dataset.view); });
  wide.addEventListener('change', () => showView(document.body.dataset.view || 'chords'));
  $('say').addEventListener('click', () => { store.set('band.say', store.get('band.say') === 'off' ? 'on' : 'off'); paintClick(); });
  $('name-files').addEventListener('click', () => { delete $('name-file').dataset.title; $('name-file').click(); });
  $('name-file').addEventListener('change', (e) => { const files = [...e.target.files]; const { title } = e.target.dataset; e.target.value = ''; if (files.length) addFiles(title ? files.slice(0, 1) : files, title); });
  $('sign-cancel').addEventListener('click', () => $('sign-in').close());
  document.addEventListener('keydown', (e) => {  // Space: start and stop, for a laptop on a stand
    if (e.key !== ' ' || e.repeat || $('click-bar').hidden || !$('editor').hidden || (e.target.closest && e.target.closest('button, a, input, select, textarea, dialog'))) return;
    e.preventDefault();
    if (clicking()) stopClick(); else startClick();
  });
  setInterval(() => { if (!$('click-bar').hidden) lights(); }, 40);
  $('print').addEventListener('click', () => window.print());
  $('ed-close').addEventListener('click', closeEditor);
  $('ed-save').addEventListener('click', save);
  $('ed-login').addEventListener('submit', signIn);
  $('ed-text').addEventListener('input', () => { clearTimeout(previewTimer); previewTimer = setTimeout(preview, 350); });
  $('editor').addEventListener('keydown', (e) => { if (e.key === 'Escape') closeEditor(); });
  applyLook();

  window.Band = { transpose, keyAfter, segments, chartText, barOfClicks, click, names };
  if (PACK) {
    document.body.classList.add('packed');
    $('when').textContent = 'Band pack · ' + PACK.when;
    view.items = PACK.items || [];
    draw();
    if (store.get('band.click') === 'on') showClick(true);
  } else {
    loadSet().then(() => { if (store.get('band.click') === 'on') showClick(true); });
    setInterval(loadSet, 20000);
    setInterval(pollNow, 1500);
  }
})();

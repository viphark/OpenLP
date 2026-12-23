/*
 * Abundant Life Live: the theme designer. A projector theme from scratch (or from another), with a colour, picture,
 * video or moving background, by hand or with Claude.
 *
 * OpenLP keeps the theme (lib/theme_design.py). Moving backgrounds are drawn by motion.js and saved as a video here, in
 * the browser, so OpenLP and every other computer simply play a looping video.
 */
(() => {
  'use strict';
  const app = window.AbundantLife;
  const Motion = window.AlliveMotion;
  if (!app || !Motion) return;
  const $ = (id) => document.getElementById(id);
  const WIDTH = 1920, HEIGHT = 1080;
  // Public-domain words, and a Khmer line, so both scripts are judged
  const SAMPLE = [['en', 'Amazing grace! How sweet the sound'], ['en', 'That saved a wretch like me'], ['km', 'ព្រះអម្ចាស់ជាអ្នកគង្វាលខ្ញុំ']];
  const PLACES = { whole: ['Whole screen', null], roomy: ['Whole screen, wide margins', { x: 10, y: 8, w: 80, h: 78 }], lower: ['Lower third', { x: 5, y: 60, w: 90, h: 30 }],
    upper: ['Upper half', { x: 6, y: 6, w: 88, h: 44 }], left: ['Left half', { x: 5, y: 8, w: 45, h: 78 }], right: ['Right half', { x: 50, y: 8, w: 45, h: 78 }], own: ['My own…', null] };
  const F = { font: 'te-font', khmer_font: 'te-khmer', size: 'te-size', color: 'te-color', line_spacing: 'te-line', letter_spacing: 'te-letter', bold: 'te-bold',
    italics: 'te-italics', fade: 'te-fade', align: 'te-align', valign: 'te-valign', outline: 'te-outline', outline_color: 'te-outline-color', outline_size: 'te-outline-size',
    shadow: 'te-shadow', shadow_color: 'te-shadow-color', shadow_size: 'te-shadow-size', background: 'te-bg', background_color: 'te-bg-color', gradient_start: 'te-g1',
    gradient_end: 'te-g2', gradient_direction: 'te-gdir', footer_size: 'te-footer-size', footer_color: 'te-footer-color', dim: 'te-dim' };
  const START = { font: 'Inter', khmer_font: 'Kantumruy Pro', size: 56, color: '#FFFFFF', line_spacing: 15, letter_spacing: 0, bold: true, italics: false, fade: true, align: 2, valign: 1,
    outline: false, outline_color: '#000000', outline_size: 2, shadow: true, shadow_color: '#000000', shadow_size: 4, background: 'motion', background_color: '#101820',
    gradient_start: '#1B2A5C', gradient_end: '#0B1026', gradient_direction: 'vertical', footer_size: 14, footer_color: '#FFFFFF', dim: 0, area: null };

  const now = { open: false, mode: 'new', name: null, base: null, info: null, motion: null, motionSaved: null, file: null, fileUrl: null, kept: null, busy: false, stop: false, undo: null, before: '' };

  // ----- talking to OpenLP ------------------------------------------------------------------------------------
  const auth = () => (app.state.token ? { Authorization: app.state.token } : {});
  async function ask(path, body) {
    const form = body instanceof FormData;
    const response = await fetch('/api/sunday-prep/' + path, body === undefined ? { headers: auth(), cache: 'no-store' }
      : { method: 'POST', headers: form ? auth() : Object.assign({ 'Content-Type': 'application/json' }, auth()), body: form ? body : JSON.stringify(body) });
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) throw new Error('Sign in to OpenLP first (reload the page).');
    if (!response.ok) throw new Error(data.error || 'That didn’t work. Try again.');
    return data;
  }

  // ----- the design on the page -------------------------------------------------------------------------------
  function read() {
    const d = {};
    Object.entries(F).forEach(([k, id]) => {
      const n = $(id);
      d[k] = n.type === 'checkbox' ? n.checked : ['align', 'valign', 'size', 'line_spacing', 'letter_spacing', 'outline_size', 'shadow_size', 'footer_size', 'dim'].includes(k) ? Number(n.value) : n.value;
    });
    const place = $('te-place').value;
    d.area = place === 'own' ? { x: Number($('te-ax').value), y: Number($('te-ay').value), w: Number($('te-aw').value), h: Number($('te-ah').value) } : PLACES[place][1];
    d.motion = d.background === 'motion' ? now.motion : null;
    return d;
  }
  function pick(select, value, label) {  // a value the list may not have
    if (value && ![...select.options].some((o) => o.value === String(value))) select.add(new Option(label || value, value));
    select.value = value;
  }
  function fill(d) {
    Object.entries(F).forEach(([k, id]) => {
      if (!(k in d)) return;
      const n = $(id);
      if (n.type === 'checkbox') n.checked = !!d[k];
      else if (n.type === 'color') n.value = /^#[0-9a-f]{6}$/i.test(d[k] || '') ? d[k] : '#000000';
      else if (k === 'khmer_font') pick(n, d[k] || '');
      else n.value = d[k] == null ? '' : String(d[k]);
    });
    const same = Object.keys(PLACES).find((k) => k !== 'own' && JSON.stringify(PLACES[k][1]) === JSON.stringify(d.area || null));
    $('te-place').value = same || 'own';
    const a = d.area || { x: 0, y: 0, w: 100, h: 90 };
    [['te-ax', a.x], ['te-ay', a.y], ['te-aw', a.w], ['te-ah', a.h]].forEach(([id, v]) => { $(id).value = v; });
    if (d.motion) { now.motion = d.motion; showMotion(); }
    refresh();
  }
  function showMotion() {
    const m = now.motion;
    pick($('te-style'), m.style || 'custom', 'Designed by Claude');
    $('te-m1').value = m.colors[0];
    $('te-m2').value = m.colors[m.colors.length - 1];
    $('te-m3').value = (m.layers[0] && m.layers[0].color) || '#FFFFFF';
    $('te-pace').value = String([24, 16, 10].reduce((best, s) => (Math.abs(s - m.seconds) < Math.abs(best - m.seconds) ? s : best), 16));
  }

  // ----- drawing the words the way the projector does ------------------------------------------------------------
  const screenSize = () => (now.info && now.info.screen) || [1920, 1080];
  function shadows(d, k) {
    const out = [];
    if (d.outline) for (let i = 0; i < 16; i++) { const a = i / 16 * Math.PI * 2; out.push((Math.cos(a) * d.outline_size * k).toFixed(2) + 'px ' + (Math.sin(a) * d.outline_size * k).toFixed(2) + 'px 0 ' + d.outline_color); }
    if (d.shadow) { const s = (d.shadow_size + (d.outline ? d.outline_size : 0)) * k; out.push(s.toFixed(2) + 'px ' + s.toFixed(2) + 'px 0 ' + d.shadow_color); }
    return out.join(', ') || 'none';
  }
  function words(area, sample, d, width) {
    const [sw] = screenSize();
    const k = width / sw;
    const a = d.area || { x: 0.5, y: 0, w: 99, h: 90 };
    Object.assign(area.style, { left: a.x + '%', top: a.y + '%', width: a.w + '%', height: a.h + '%', justifyContent: ['flex-start', 'center', 'flex-end'][d.valign] || 'center' });
    sample.replaceChildren(...SAMPLE.map(([lang, text]) => { const n = document.createElement('div'); n.lang = lang; n.textContent = text; return n; }));
    Object.assign(sample.style, { textAlign: ['left', 'right', 'center', 'justify'][d.align] || 'center', fontFamily: '"' + d.font.replace(/["\\]/g, '') + '"' + (d.khmer_font ? ', "' + d.khmer_font + '"' : '') + ', sans-serif',
      fontSize: (d.size * 4 / 3 * k) + 'px', color: d.color, fontWeight: d.bold ? '700' : '400', fontStyle: d.italics ? 'italic' : 'normal', lineHeight: String(1 + d.line_spacing / 100),
      letterSpacing: (d.letter_spacing * k) + 'px', textShadow: shadows(d, k) });
  }
  function flat(d) {  // CSS for a colour, gradient or nothing
    if (d.background === 'solid') return d.background_color;
    if (d.background === 'transparent') return 'repeating-conic-gradient(#444 0 25%, #333 0 50%) 0 0 / 16px 16px';
    if (d.background !== 'gradient') return '#000';
    const ends = d.gradient_start + ', ' + d.gradient_end + ')';
    return d.gradient_direction === 'circular' ? 'radial-gradient(circle, ' + ends : 'linear-gradient(' + ({ horizontal: 'to right', leftTop: 'to right bottom', leftBottom: 'to top right' }[d.gradient_direction] || 'to bottom') + ', ' + ends;
  }

  function refresh() {
    const d = read();
    document.querySelectorAll('.te-right [data-bg]').forEach((n) => { n.hidden = !n.dataset.bg.split(' ').includes(d.background); });
    $('te-place-own').hidden = $('te-place').value !== 'own';
    const box = $('te-preview');
    box.style.background = flat(d);
    const source = mediaUrl(d.background);
    show($('te-motion'), d.background === 'motion', d.dim);
    show($('te-video'), d.background === 'video' && !!source, d.dim);
    show($('te-image'), d.background === 'image' && !!source, d.dim);
    [['te-video', 'video'], ['te-image', 'image']].forEach(([id, kind]) => {
      const n = $(id);
      const want = d.background === kind ? source : null;
      if ((n.dataset.src || '') === (want || '')) return;
      n.dataset.src = want || '';
      if (want) n.src = want; else n.removeAttribute('src');
    });
    $('te-file').accept = d.background === 'image' ? 'image/*' : 'video/*,.mp4,.mov,.m4v,.webm,.mkv';
    $('te-file-name').textContent = now.file && now.file.kind === d.background ? now.file.name : now.kept && now.kept.kind === d.background ? 'The one it has now' : d.background === 'image' ? 'A photo or picture' : 'MP4 or MOV works best';
    words($('te-area'), $('te-sample'), d, box.clientWidth || 640);
    const k = (box.clientWidth || 640) / screenSize()[0];
    Object.assign($('te-foot').style, { color: d.footer_color, fontSize: d.footer_size * 4 / 3 * k + 'px', fontFamily: $('te-sample').style.fontFamily });
    clearTimeout(refresh.later);
    refresh.later = setTimeout(checkReading, 500);
  }
  const show = (n, on, dim) => { n.hidden = !on; n.style.opacity = String(1 - dim / 100); };
  function mediaUrl(kind) {
    if (now.file && now.file.kind === kind) return now.file.url;
    return now.kept && now.kept.kind === kind ? now.kept.url : null;
  }

  // ----- a still of the background: for the theme's small picture, for Claude, and to check the words can be read ----
  const canvas = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };
  function cover(g, node, w, h) {
    const nw = node.videoWidth || node.naturalWidth, nh = node.videoHeight || node.naturalHeight;
    if (!nw || !nh) return false;
    const s = Math.max(w / nw, h / nh);
    g.drawImage(node, (w - nw * s) / 2, (h - nh * s) / 2, nw * s, nh * s);
    return true;
  }
  function still(d, w, h, dimmed) {  // a canvas, or null when the background can't be seen yet
    const c = canvas(w, h);
    const g = c.getContext('2d');
    g.fillStyle = '#000';
    g.fillRect(0, 0, w, h);
    if (d.background === 'solid') { g.fillStyle = d.background_color; g.fillRect(0, 0, w, h); return c; }
    if (d.background === 'gradient') {
      const f = g.createLinearGradient(0, 0, 0, h);
      f.addColorStop(0, d.gradient_start);
      f.addColorStop(1, d.gradient_end);
      g.fillStyle = f;
      g.fillRect(0, 0, w, h);
      return c;
    }
    if (d.background === 'motion') Motion.draw(g, w, h, d.motion, 0.3);
    else if (d.background === 'video') { if (!cover(g, $('te-video'), w, h)) return null; } else if (d.background === 'image') { if (!cover(g, $('te-image'), w, h)) return null; } else return null;
    if (dimmed && d.dim) { g.fillStyle = 'rgba(0,0,0,' + d.dim / 100 + ')'; g.fillRect(0, 0, w, h); }
    return c;
  }
  const toJpeg = (c, quality) => new Promise((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error('The picture couldn’t be made.'))), 'image/jpeg', quality));
  const linear = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const light = (r, g, b) => 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
  function checkReading() {
    const hint = $('te-hint');
    hint.hidden = true;
    if (!now.open) return;
    const d = read();
    const c = still(d, 64, 36, true);
    if (!c) return;
    const a = d.area || { x: 0, y: 0, w: 100, h: 90 };
    const x = Math.floor(a.x * 0.64), y = Math.floor(a.y * 0.36);
    let p;
    try { p = c.getContext('2d').getImageData(x, y, Math.max(1, Math.min(64 - x, Math.round(a.w * 0.64))), Math.max(1, Math.min(36 - y, Math.round(a.h * 0.36)))).data; } catch (e) { return; }
    const n = parseInt(d.color.slice(1), 16);
    const text = light(n >> 16, n >> 8 & 255, n & 255);
    let hard = 0;
    for (let i = 0; i < p.length; i += 4) {
      const b = light(p[i], p[i + 1], p[i + 2]);
      if ((Math.max(b, text) + 0.05) / (Math.min(b, text) + 0.05) < (d.outline ? 1.8 : 3)) hard++;
    }
    if (hard / (p.length / 4) > 0.12) {
      hint.textContent = 'The words may be hard to read on this background. ' + (['motion', 'video', 'image'].includes(d.background) ? 'Darken it, or change the words’ colour.' : 'Change one of the colours.');
      hint.hidden = false;
    }
  }

  // ----- opening ------------------------------------------------------------------------------------------------
  function setFile(file) {
    if (now.file && now.file.blob) URL.revokeObjectURL(now.file.url);
    now.file = file;
  }
  const status = (text) => { $('te-status').textContent = text || ''; };

  async function open(mode, withClaude) {  // mode: 'new' (from scratch), 'edit' or 'copy' (of the theme in use)
    const current = window.AbundantLifeThemes && window.AbundantLifeThemes.data && window.AbundantLifeThemes.data.current;
    if (mode !== 'new' && !current) return;
    window.AbundantLifeThemes.close();
    setFile(null);
    Object.assign(now, { open: true, mode, name: mode === 'edit' ? current : null, base: mode === 'copy' ? current : null, motionSaved: null, kept: null, busy: false, stop: false, undo: null });
    now.motion = Motion.fromStyle('glow', ['#0B1026', '#1B2A5C'], '#5B8CFF', 16);
    $('te-title').textContent = mode === 'new' ? 'New theme' : mode === 'copy' ? 'New theme from “' + current + '”' : 'Edit theme “' + current + '”';
    $('te-newname-row').hidden = mode === 'edit';
    $('te-newname').value = mode === 'copy' ? current + ' (copy)' : '';
    $('te-delete').hidden = mode !== 'edit';
    $('te-delete').textContent = 'Delete this theme';
    delete $('te-delete').dataset.sure;
    $('te-designs').hidden = $('te-why').hidden = $('te-hint').hidden = $('te-ask-undo').hidden = true;
    $('te-ask').value = '';
    $('te-ask-status').textContent = '';
    $('te-save').textContent = 'Save theme';
    $('te-save').disabled = true;  // until the theme is here: saving sooner would save the last one's values
    status('Loading…');
    $('theme-editor').hidden = false;
    let info;
    try { info = await ask('theme-design' + (mode === 'new' ? '' : '?name=' + encodeURIComponent(current))); } catch (e) { status(e.message); return; }
    now.info = info;
    $('te-fonts').replaceChildren(...info.fonts.everywhere.concat(info.fonts.installed).map((f) => new Option(f, f)));
    $('te-khmer').replaceChildren(new Option('Automatic', ''), ...info.fonts.khmer.map((f) => new Option(f, f)));
    $('te-library').replaceChildren(new Option(info.videos.length ? 'Choose…' : 'No videos there yet', ''), ...info.videos.map((v) => new Option(v.name, v.id)));
    $('te-style').replaceChildren(...Object.entries(Motion.STYLES).map(([k, s]) => new Option(s.label, k)));
    showMotion();
    const design = Object.assign({}, START, info.theme || {});
    if (info.theme) {
      const url = '/api/sunday-prep/theme-media?name=' + encodeURIComponent(current) + '&f=' + encodeURIComponent(info.theme.file_name);
      if (info.theme.motion) {
        design.background = 'motion';
        if (info.theme.has_file) now.motionSaved = JSON.stringify(info.theme.motion);
      } else if (info.theme.has_file) now.kept = { kind: info.theme.background, url };
      if (info.theme.background === 'image') design.dim = 0;  // already in the picture; this darkens it further
      if (!['motion', 'video', 'image', 'solid', 'gradient', 'transparent'].includes(design.background)) design.background = 'solid';
    }
    fill(design);
    $('te-save').disabled = false;
    status(mode === 'edit' ? 'Changes show on the projector as soon as you save, if this theme is in use.' : '');
    now.before = snapshot();
    let ready = false;
    try { ready = (await ask('claude/status')).ready; } catch (e) { /* shown as not set up */ }
    ['te-ask', 'te-ask-new', 'te-ask-change'].forEach((id) => { $(id).disabled = !ready; });
    if (!ready) $('te-ask-status').textContent = 'Claude isn’t set up yet: in OpenLP choose Tools > Sunday Prep > Claude API key…';
    else if (withClaude) $('te-ask').focus();
    if (!withClaude && mode !== 'edit') $('te-newname').focus();
  }
  const snapshot = () => JSON.stringify([read(), $('te-newname').value, now.file && now.file.name]);

  function close() {
    if (now.busy === 'saving' && !now.stop) { now.stop = true; status('Stopping…'); return; }
    if (now.info && !$('te-save').disabled && snapshot() !== now.before && !$('te-close').dataset.sure) {
      $('te-close').dataset.sure = '1';
      $('te-close').textContent = 'Close without saving';
      status('This theme isn’t saved yet.');
      setTimeout(resetClose, 6000);
      return;
    }
    hide();
  }
  function resetClose() { delete $('te-close').dataset.sure; $('te-close').textContent = 'Close'; }
  function hide() {
    now.open = false;
    now.info = null;
    resetClose();
    setFile(null);
    now.kept = null;
    ['te-video', 'te-image'].forEach((id) => { $(id).removeAttribute('src'); $(id).dataset.src = ''; });
    $('te-video').load();
    $('te-designs').replaceChildren();
    $('theme-editor').hidden = true;
  }

  // ----- saving ---------------------------------------------------------------------------------------------------
  function send(form, progress) {  // a video can be large: say how far it is
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open('POST', '/api/sunday-prep/theme-design');
      Object.entries(auth()).forEach(([k, v]) => x.setRequestHeader(k, v));
      x.upload.onprogress = (e) => { if (e.lengthComputable) progress(e.loaded / e.total); };
      x.onerror = () => reject(new Error('OpenLP didn’t answer. Is it still open?'));
      x.onload = () => {
        let data = {};
        try { data = JSON.parse(x.responseText); } catch (e) { /* not JSON */ }
        if (x.status === 200) resolve(data);
        else reject(new Error(x.status === 401 ? 'Sign in to OpenLP first (reload the page).' : data.error || 'Couldn’t save the theme.'));
      };
      x.send(form);
    });
  }
  const average = (c) => { const s = canvas(1, 1); const g = s.getContext('2d'); g.drawImage(c, 0, 0, 1, 1); return '#' + [...g.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => v.toString(16).padStart(2, '0')).join(''); };

  async function save() {
    if (now.busy) return;
    const d = read();
    const kind = d.background;
    const name = now.mode === 'edit' ? now.name : $('te-newname').value.trim();
    if (!name) { status('Give the theme a name.'); $('te-newname').focus(); return; }
    if ((kind === 'video' || kind === 'image') && !mediaUrl(kind)) { status(kind === 'video' ? 'Choose a video first.' : 'Choose a picture first.'); return; }
    now.busy = 'saving';
    now.stop = false;
    $('te-save').disabled = true;
    $('te-close').textContent = 'Stop';
    try {
      const form = new FormData();
      form.set('name', name);
      if (now.mode !== 'edit') form.set('new', '1');
      if (now.base) form.set('base', now.base);
      const design = Object.assign({}, d);
      if (kind === 'motion' || kind === 'video') {
        await Motion.loadArt(d.motion && d.motion.art);
        const picture = still(d, 960, 540, true);
        if (picture) { form.set('poster', await toJpeg(picture, 0.88), 'poster.jpg'); design.under_video = average(picture); }
      }
      if (kind === 'motion') {
        design.background = 'video';
        if (JSON.stringify(d.motion) !== now.motionSaved) {
          const made = await Motion.encode(d.motion, WIDTH, HEIGHT, (p) => status('Making the moving background… ' + Math.round(p * 100) + '%'), () => now.stop);
          if (!made) throw new Error('Stopped. Nothing was saved.');
          form.set('media', made, 'background.webm');
        }
      } else if (kind === 'image' && (now.file && now.file.kind === 'image' || d.dim)) {
        const picture = still(d, WIDTH, HEIGHT, true);
        if (!picture) throw new Error('That picture hasn’t loaded. Try again, or choose another.');
        form.set('media', await toJpeg(picture, 0.92), 'background.jpg');
      } else if (kind === 'video' && now.file && now.file.kind === 'video') {
        if (now.file.id) form.set('video_id', now.file.id); else form.set('media', now.file.blob, now.file.name);
      }
      if (now.stop) throw new Error('Stopped. Nothing was saved.');
      form.set('design', JSON.stringify(design));
      $('te-close').disabled = true;  // from here OpenLP saves it
      status('Saving…');
      const done = await send(form, (p) => status(p < 1 ? 'Saving… ' + Math.round(p * 100) + '%' : 'Saving… (OpenLP draws the small picture)'));
      app.toast('Saved theme “' + done.saved + '”' + (now.mode === 'edit' ? '' : '. Choose it from the theme list to use it.'));
      now.busy = false;
      hide();
      window.AbundantLifeThemes.load();
    } catch (e) { status(e.message); }
    now.busy = false;
    now.stop = false;
    $('te-close').disabled = false;
    $('te-save').disabled = false;
    resetClose();
  }

  async function remove() {
    const button = $('te-delete');
    if (now.busy) return;
    if (!button.dataset.sure) { button.dataset.sure = '1'; button.textContent = 'Delete it for good?'; return; }
    try {
      await ask('theme-delete', { name: now.name });
      app.toast('Deleted theme “' + now.name + '”');
      hide();
      window.AbundantLifeThemes.load();
    } catch (e) {
      status(e.message);
      delete button.dataset.sure;
      button.textContent = 'Delete this theme';
    }
  }

  // ----- Design with Claude ----------------------------------------------------------------------------------------
  async function design(change) {
    if (now.busy) return;
    const request = $('te-ask').value.trim();
    if (!request) { $('te-ask-status').textContent = change ? 'Say what to change, e.g. warmer colours, bigger words.' : 'Describe the look first.'; $('te-ask').focus(); return; }
    const d = read();
    const own = ['video', 'image'].includes(d.background) && mediaUrl(d.background) ? d.background : null;
    const info = now.info;
    now.busy = 'claude';
    ['te-ask-new', 'te-ask-change', 'te-save'].forEach((id) => { $(id).disabled = true; });
    $('te-ask-status').textContent = change ? 'Claude is changing it…' : own ? 'Claude is looking at your ' + (own === 'image' ? 'picture' : 'video') + '…' : 'Claude is designing… (up to a minute or two)';
    try {
      const body = { request, own };
      if (change) body.current = Object.assign({ name: $('te-newname').value || now.name || '' }, d);
      const picture = own && still(d, 960, 540, false);
      if (picture) body.still = picture.toDataURL('image/jpeg', 0.8);
      const designs = (await ask('claude/theme', body)).designs;
      if (now.info !== info) return;  // closed (or another theme opened) meanwhile
      $('te-ask-status').textContent = '';
      if (change) {
        apply(designs[0]);
        $('te-ask').value = '';
        $('te-designs').querySelectorAll('.te-design').forEach((n) => n.setAttribute('aria-pressed', 'false'));
      } else showDesigns(designs, own, picture);
    } catch (e) { if (now.info === info) $('te-ask-status').textContent = e.message; } finally {
      if (now.info === info || !now.open) now.busy = false;
      if (now.info === info) ['te-ask-new', 'te-ask-change', 'te-save'].forEach((id) => { $(id).disabled = false; });
    }
  }
  function apply(d) {
    now.undo = { design: read(), motion: now.motion, name: $('te-newname').value };
    $('te-ask-undo').hidden = false;
    fill(d);
    if (now.mode !== 'edit' && d.name && (!$('te-newname').value || $('te-newname').dataset.byClaude === $('te-newname').value)) { $('te-newname').value = d.name; $('te-newname').dataset.byClaude = d.name; }
    $('te-why').textContent = d.why || '';
    $('te-why').hidden = !d.why;
  }
  function showDesigns(designs, own, picture) {
    const box = $('te-designs');
    box.hidden = false;
    box.replaceChildren(...designs.map((d) => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'te-design';
      card.setAttribute('aria-pressed', 'false');
      card.title = d.why || '';
      const pic = document.createElement('div');
      pic.className = 'pic';
      pic.style.background = flat(d);
      if (d.background === 'motion' || own) {
        const c = canvas(480, 270);
        c.style.opacity = String(1 - d.dim / 100);
        pic.append(c);
        if (own) { if (picture) c.getContext('2d').drawImage(picture, 0, 0, 480, 270); } else Motion.play(c, () => d.motion);
      }
      const area = document.createElement('div');
      area.className = 'words';
      const sample = document.createElement('div');
      area.append(sample);
      pic.append(area);
      const name = document.createElement('b');
      name.textContent = d.name;
      card.append(pic, name);
      card.addEventListener('click', () => {
        box.querySelectorAll('.te-design').forEach((n) => n.setAttribute('aria-pressed', String(n === card)));
        apply(d);
      });
      requestAnimationFrame(() => words(area, sample, d, pic.clientWidth || 220));
      return card;
    }));
    if (box.firstChild) box.firstChild.click();
  }

  // ----- the small picture of a video theme made elsewhere ----------------------------------------------------------
  async function posterFor(name) {
    const video = document.createElement('video');
    try {
      video.muted = true;
      video.preload = 'auto';
      const seen = new Promise((resolve, reject) => { video.onloadeddata = resolve; video.onerror = () => reject(new Error('not playable here')); setTimeout(() => reject(new Error('too slow')), 15000); });
      video.src = '/api/sunday-prep/theme-media?name=' + encodeURIComponent(name);
      await seen;
      const moved = new Promise((resolve) => { video.onseeked = resolve; setTimeout(resolve, 5000); });
      video.currentTime = Math.min(2, (video.duration || 0) / 3);
      await moved;
      const c = canvas(960, 540);
      if (!cover(c.getContext('2d'), video, 960, 540)) return false;
      const form = new FormData();
      form.set('name', name);
      form.set('poster', await toJpeg(c, 0.85), 'poster.jpg');
      await ask('theme-poster', form);
      return true;
    } catch (e) { return false; } finally { video.removeAttribute('src'); video.load(); }
  }

  // ----- wiring -----------------------------------------------------------------------------------------------------
  $('te-place').replaceChildren(...Object.entries(PLACES).map(([k, [label]]) => new Option(label, k)));
  $('te-sample').textContent = SAMPLE[0][1];
  Object.values(F).concat(['te-place', 'te-ax', 'te-ay', 'te-aw', 'te-ah']).forEach((id) => { $(id).addEventListener('input', refresh); $(id).addEventListener('change', refresh); });
  $('te-style').addEventListener('change', () => {
    if (!Motion.STYLES[$('te-style').value]) return;
    now.motion = Motion.fromStyle($('te-style').value, [$('te-m1').value, $('te-m2').value], $('te-m3').value, Number($('te-pace').value));
    refresh();
  });
  const recolour = (fn) => () => { const m = JSON.parse(JSON.stringify(now.motion)); fn(m); now.motion = m; refresh(); };
  $('te-m1').addEventListener('input', recolour((m) => { m.colors[0] = $('te-m1').value; }));
  $('te-m2').addEventListener('input', recolour((m) => { if (m.colors.length < 2) m.colors.push(''); m.colors[m.colors.length - 1] = $('te-m2').value; }));
  $('te-m3').addEventListener('input', recolour((m) => { m.layers.forEach((l) => { l.color = $('te-m3').value; }); }));
  $('te-pace').addEventListener('change', recolour((m) => { m.seconds = Number($('te-pace').value); }));
  $('te-choose').addEventListener('click', () => { $('te-file').value = ''; $('te-file').click(); });
  $('te-file').addEventListener('change', () => {
    const file = $('te-file').files[0];
    if (!file) return;
    if (file.size > 480 * 1024 * 1024) { status('That video is too big (over 480 MB). A short loop of 10 to 60 seconds is plenty.'); return; }
    setFile({ kind: $('te-bg').value, blob: file, name: file.name, url: URL.createObjectURL(file) });
    $('te-library').value = '';
    status('');
    refresh();
  });
  $('te-library').addEventListener('change', () => {
    const id = $('te-library').value;
    setFile(id ? { kind: 'video', id, name: $('te-library').selectedOptions[0].text, url: '/api/sunday-prep/theme-media?video=' + encodeURIComponent(id) } : null);
    status('');
    refresh();
  });
  ['te-video', 'te-image'].forEach((id) => {
    $(id).addEventListener(id === 'te-video' ? 'loadeddata' : 'load', checkReading);
    $(id).addEventListener('error', () => { if ($(id).dataset.src) status(id === 'te-video' ? 'This computer’s browser can’t show that video. MP4 (H.264) is the safest kind.' : 'That picture can’t be opened. Use a JPEG or PNG.'); });
  });
  $('te-ask-new').addEventListener('click', () => design(false));
  $('te-ask-change').addEventListener('click', () => design(true));
  $('te-ask-undo').addEventListener('click', () => {
    if (!now.undo) return;
    now.motion = now.undo.motion;
    showMotion();
    $('te-newname').value = now.undo.name;
    fill(now.undo.design);
    now.undo = null;
    $('te-ask-undo').hidden = $('te-why').hidden = true;
  });
  [['theme-new', 'new'], ['theme-ask', 'new', true], ['theme-edit', 'edit'], ['theme-copy', 'copy']].forEach(([id, mode, claude]) => $(id).addEventListener('click', (e) => { e.stopPropagation(); open(mode, claude); }));
  $('te-save').addEventListener('click', save);
  $('te-delete').addEventListener('click', remove);
  $('te-close').addEventListener('click', close);
  $('theme-editor').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
  window.addEventListener('resize', () => { if (now.open) refresh(); });
  Motion.play($('te-motion'), () => (now.open && !now.busy && $('te-bg').value === 'motion' || now.busy === 'claude' && $('te-bg').value === 'motion' ? now.motion : null));

  window.AbundantLifeThemeDesigner = { open, posterFor };
})();

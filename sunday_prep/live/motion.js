/*
 * Abundant Life Live: moving backgrounds, drawn from a small recipe and saved as an ordinary looping video.
 *
 * The recipe (see clean_motion in lib/theme_design.py) is colours for a gradient, an optional still drawing, and up to
 * four layers of slow movement. Everything moves in whole cycles per loop, so the last frame runs into the first.
 * Nothing here knows about OpenLP.
 */
(() => {
  'use strict';
  const TAU = Math.PI * 2;
  const FPS = 30;
  const rgba = (hex, a) => 'rgba(' + parseInt(hex.slice(1, 3), 16) + ',' + parseInt(hex.slice(3, 5), 16) + ',' + parseInt(hex.slice(5, 7), 16) + ',' + Math.max(0, Math.min(1, a)).toFixed(4) + ')';
  // the same "random" numbers every time, so a preview and the saved video look the same
  const chance = (a, b) => { const v = Math.sin(a * 127.1 + b * 311.7 + 7.3) * 43758.5453; return v - Math.floor(v); };
  const wrap = (v) => v - Math.floor(v);

  // ----- ready-made styles ------------------------------------------------------------------------------------
  const layer = (kind, color, opacity, size, count, move, more) => Object.assign({ kind, color, opacity, size, count, speed: 1, move: move || 'still', behind_art: false }, more);
  const STYLES = {
    glow: { label: 'Soft glow', layers: (c) => [layer('glow', c, 45, 80, 4)] },
    rays: { label: 'Light from above', layers: (c) => [layer('rays', c, 24, 45, 8), layer('dust', c, 40, 10, 40, 'up')] },
    bokeh: { label: 'Soft lights', layers: (c) => [layer('bokeh', c, 24, 22, 22, 'up'), layer('glow', c, 22, 80, 2)] },
    dust: { label: 'Stars', layers: (c) => [layer('dust', c, 75, 12, 110, 'still'), layer('glow', c, 9, 90, 2)] },
    waves: { label: 'Waves', layers: (c) => [layer('waves', c, 26, 50, 4), layer('glow', c, 18, 80, 2)] },
    mist: { label: 'Mist', layers: (c) => [layer('mist', c, 26, 80, 6, 'right')] },
  };
  function fromStyle(style, colors, accent, seconds) {
    const s = STYLES[style] || STYLES.glow;
    return { style: STYLES[style] ? style : 'glow', colors: colors.slice(), angle: 180, layers: s.layers(accent), vignette: 35, seconds: seconds || 16, art: '' };
  }

  // ----- drawing one moment (t: 0 to 1 through the loop) -------------------------------------------------------
  const sprites = new Map();
  function softDot(color, edge) {  // a round light, drawn once and stretched
    const key = color + edge;
    if (!sprites.has(key)) {
      if (sprites.size > 60) sprites.clear();
      const c = document.createElement('canvas');
      c.width = c.height = 256;
      const g = c.getContext('2d');
      const fill = g.createRadialGradient(128, 128, 0, 128, 128, 128);
      if (edge) {
        [[0, 0.75], [0.72, 0.85], [0.86, 1], [0.93, 0.55], [1, 0]].forEach(([at, a]) => fill.addColorStop(at, rgba(color, a)));
      } else {
        for (let i = 0; i <= 10; i++) fill.addColorStop(i / 10, rgba(color, Math.pow(Math.cos(i / 10 * Math.PI / 2), 2.2)));
      }
      g.fillStyle = fill;
      g.fillRect(0, 0, 256, 256);
      sprites.set(key, c);
    }
    return sprites.get(key);
  }
  const MOVES = { up: [0, -1], down: [0, 1], left: [-1, 0], right: [1, 0], still: [0, 0] };

  const DRAW = {
    glow(g, w, h, l, t, k) {
      const dot = softDot(l.color, false);
      for (let i = 0; i < Math.min(l.count, 8); i++) {
        const a = TAU * (l.speed * t + chance(i, k));
        const b = TAU * (l.speed * t * (i % 2 ? 1 : -1) + chance(i, k + 1));
        const r = w * (0.18 + 0.32 * l.size / 100) * (0.75 + 0.5 * chance(i, k + 2));
        const x = w * (0.1 + 0.8 * chance(i, k + 3)) + Math.cos(a) * w * 0.1;
        const y = h * (0.1 + 0.8 * chance(i, k + 4)) + Math.sin(b) * h * 0.14;
        g.globalAlpha = l.opacity / 100 * (0.75 + 0.25 * Math.sin(a + i));
        g.drawImage(dot, x - r, y - r, r * 2, r * 2);
      }
    },
    mist(g, w, h, l, t, k) {
      const dot = softDot(l.color, false);
      const [mx, my] = MOVES[l.move] || MOVES.still;
      for (let i = 0; i < Math.min(l.count, 10); i++) {
        const rx = w * (0.3 + 0.4 * l.size / 100) * (0.7 + 0.6 * chance(i, k));
        const ry = h * (0.14 + 0.2 * l.size / 100) * (0.7 + 0.6 * chance(i, k + 1));
        const spanX = w + rx * 2, spanY = h + ry * 2;
        const a = TAU * (l.speed * t + chance(i, k + 2));
        const x = wrap(chance(i, k + 3) + mx * l.speed * t) * spanX - rx + (mx ? 0 : Math.cos(a) * w * 0.06);
        const y = wrap(0.15 + 0.75 * chance(i, k + 4) + my * l.speed * t) * spanY - ry + (my ? 0 : Math.sin(a) * h * 0.04);
        g.globalAlpha = l.opacity / 100 * 0.8;
        g.drawImage(dot, x - rx, y - ry, rx * 2, ry * 2);
      }
    },
    bokeh(g, w, h, l, t, k) {
      const dot = softDot(l.color, true);
      const [mx, my] = MOVES[l.move] || MOVES.still;
      for (let i = 0; i < Math.min(l.count, 60); i++) {
        const r = w * (0.008 + 0.075 * l.size / 100) * (0.35 + chance(i, k));
        const a = TAU * (l.speed * t + chance(i, k + 1));
        const x = wrap(chance(i, k + 2) + mx * l.speed * t) * (w + r * 2) - r + (mx ? 0 : Math.sin(a) * w * 0.02);
        const y = wrap(chance(i, k + 3) + my * l.speed * t) * (h + r * 2) - r + (my ? 0 : Math.cos(a) * h * 0.03);
        g.globalAlpha = l.opacity / 100 * (0.35 + 0.65 * (0.5 + 0.5 * Math.sin(a * 1 + TAU * chance(i, k + 4))));
        g.drawImage(dot, x - r, y - r, r * 2, r * 2);
      }
    },
    dust(g, w, h, l, t, k) {
      const dot = softDot(l.color, false);
      const [mx, my] = MOVES[l.move] || MOVES.still;
      for (let i = 0; i < Math.min(l.count, 120); i++) {
        const r = w * (0.0012 + 0.006 * l.size / 100) * (0.5 + 1.2 * chance(i, k));
        const a = TAU * (l.speed * t * (1 + Math.floor(3 * chance(i, k + 5))) + chance(i, k + 1));
        const x = wrap(chance(i, k + 2) + mx * l.speed * t) * (w + r * 2) - r + (mx ? 0 : Math.sin(a) * w * 0.004);
        const y = wrap(chance(i, k + 3) + my * l.speed * t) * (h + r * 2) - r;
        g.globalAlpha = l.opacity / 100 * (0.3 + 0.7 * (0.5 + 0.5 * Math.sin(a)));
        g.drawImage(dot, x - r, y - r, r * 2, r * 2);
      }
    },
    rays(g, w, h, l, t, k) {
      const n = Math.min(l.count, 14);
      const top = -h * 0.25;
      for (let i = 0; i < n; i++) {
        const a = TAU * (l.speed * t + chance(i, k));
        const lean = ((i + 0.5) / n - 0.5) * 1.9 + Math.sin(a) * 0.05;
        const wide = (0.03 + 0.13 * l.size / 100) * (0.6 + 0.8 * chance(i, k + 1));
        const from = w * (0.5 + 0.22 * ((i + 0.5) / n - 0.5));
        const len = h * 1.35;
        const strength = l.opacity / 100 * (0.45 + 0.55 * (0.5 + 0.5 * Math.sin(a + TAU * chance(i, k + 2))));
        const fade = g.createLinearGradient(0, top, 0, h);
        fade.addColorStop(0, rgba(l.color, 1));
        fade.addColorStop(1, rgba(l.color, 0));
        g.fillStyle = fade;
        for (let s = 0; s < 6; s++) {  // several narrower ones on top of each other: soft edges
          const f = wide * (1 - s / 6.5);
          g.globalAlpha = strength / 5;
          g.beginPath();
          g.moveTo(from - w * f * 0.12, top);
          g.lineTo(from + w * f * 0.12, top);
          g.lineTo(from + Math.tan(lean) * len * 0.75 + w * f, top + len);
          g.lineTo(from + Math.tan(lean) * len * 0.75 - w * f, top + len);
          g.fill();
        }
      }
    },
    waves(g, w, h, l, t, k) {
      const n = Math.min(l.count, 7);
      for (let i = 0; i < n; i++) {
        const base = h * (0.95 - (0.1 + 0.4 * l.size / 100) * (n - i) / n);
        const tall = h * (0.02 + 0.07 * l.size / 100);
        const way = i % 2 ? 1 : -1;
        const fade = g.createLinearGradient(0, base - tall * 2, 0, base + h * 0.35);
        fade.addColorStop(0, rgba(l.color, 0.9));
        fade.addColorStop(1, rgba(l.color, 0));
        g.fillStyle = fade;
        g.globalAlpha = l.opacity / 100 * 0.6;
        g.beginPath();
        g.moveTo(0, h);
        for (let s = 0; s <= 48; s++) {
          const u = s / 48;
          g.lineTo(u * w, base + tall * Math.sin(TAU * (u * (0.8 + 0.5 * chance(i, k)) + way * l.speed * t + chance(i, k + 1)))
            + tall * 0.5 * Math.sin(TAU * (u * 1.9 - way * l.speed * t + chance(i, k + 2))));
        }
        g.lineTo(w, h);
        g.fill();
      }
    },
  };

  const art = new Map();
  function loadArt(svg) {  // drawn as a picture: nothing in it can run
    if (!svg) return Promise.resolve(null);
    if (!art.has(svg)) {
      if (art.size > 12) art.clear();
      const entry = { img: null };
      entry.ready = new Promise((resolve) => {
        const img = new Image();
        img.onload = () => { entry.img = img; resolve(img); };
        img.onerror = () => resolve(null);
        img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
      });
      art.set(svg, entry);
    }
    return art.get(svg).ready;
  }

  let grain = null;
  function grainTile() {  // a barely visible fixed grain: without it, dark gradients show as bands on a projector
    if (grain) return grain;
    grain = document.createElement('canvas');
    grain.width = grain.height = 256;
    const g = grain.getContext('2d');
    const d = g.createImageData(256, 256);
    for (let i = 0; i < d.data.length; i += 4) {
      const v = chance(i, 1) > 0.5 ? 255 : 0;
      d.data[i] = d.data[i + 1] = d.data[i + 2] = v;
      d.data[i + 3] = chance(i, 2) * 7;
    }
    g.putImageData(d, 0, 0);
    return grain;
  }

  function backdrop(g, w, h, m) {
    const a = (m.angle - 90) * Math.PI / 180;
    const len = (Math.abs(Math.cos(a)) * w + Math.abs(Math.sin(a)) * h) / 2;
    const fill = g.createLinearGradient(w / 2 - Math.cos(a) * len, h / 2 - Math.sin(a) * len, w / 2 + Math.cos(a) * len, h / 2 + Math.sin(a) * len);
    m.colors.forEach((c, i) => fill.addColorStop(m.colors.length > 1 ? i / (m.colors.length - 1) : 0, c));
    g.fillStyle = fill;
    g.fillRect(0, 0, w, h);
  }

  let soft = null;
  function draw(g, w, h, m, t) {
    g.globalAlpha = 1;
    g.globalCompositeOperation = 'source-over';
    backdrop(g, w, h, m);
    const paint = (behind) => m.layers.forEach((l, i) => {
      if (!!l.behind_art !== behind || !DRAW[l.kind]) return;
      g.globalCompositeOperation = l.kind === 'waves' ? 'source-over' : 'screen';
      if (l.kind === 'glow' || l.kind === 'mist' || l.kind === 'rays') {  // nothing sharp in these: small, then stretched
        const sw = Math.max(1, Math.round(w / 4)), sh = Math.max(1, Math.round(h / 4));
        soft = soft || document.createElement('canvas');
        if (soft.width !== sw || soft.height !== sh) { soft.width = sw; soft.height = sh; }
        const s = soft.getContext('2d');
        s.globalAlpha = 1;
        s.clearRect(0, 0, sw, sh);
        DRAW[l.kind](s, sw, sh, l, t, i * 10 + 1);
        g.globalAlpha = 1;
        g.imageSmoothingQuality = 'high';
        g.drawImage(soft, 0, 0, w, h);
      } else DRAW[l.kind](g, w, h, l, t, i * 10 + 1);
      g.globalAlpha = 1;
      g.globalCompositeOperation = 'source-over';
    });
    paint(true);
    const picture = m.art && art.get(m.art) && art.get(m.art).img;
    if (picture) g.drawImage(picture, 0, 0, w, h);
    paint(false);
    if (m.vignette) {
      const v = g.createRadialGradient(w / 2, h / 2, h * 0.35, w / 2, h / 2, w * 0.62);
      v.addColorStop(0, 'rgba(0,0,0,0)');
      v.addColorStop(1, 'rgba(0,0,0,' + (m.vignette / 100 * 0.8).toFixed(3) + ')');
      g.fillStyle = v;
      g.fillRect(0, 0, w, h);
    }
    if (w >= 900) {
      g.fillStyle = g.createPattern(grainTile(), 'repeat');
      g.fillRect(0, 0, w, h);
    }
  }

  // Keeps a canvas moving while it is on the page. get() gives the recipe (or null to rest).
  function play(canvas, get) {
    let last = 0;
    const step = (now) => {
      if (!canvas.isConnected) return;
      requestAnimationFrame(step);
      if (now - last < 1000 / FPS - 4 || !canvas.offsetParent) return;
      last = now;
      const m = get();
      if (!m) return;
      if (m.art) loadArt(m.art);
      draw(canvas.getContext('2d'), canvas.width, canvas.height, m, (now / 1000 / m.seconds) % 1);
    };
    requestAnimationFrame(step);
  }

  // ----- saving as a video (WebM) ------------------------------------------------------------------------------
  const bytes = (n) => { const out = []; do { out.unshift(n % 256); n = Math.floor(n / 256); } while (n > 0); return out; };
  function size(n) {  // EBML length, 8 bytes
    const out = [1, 0, 0, 0, 0, 0, 0, 0];
    for (let i = 7; i > 0 && n > 0; i--) { out[i] = n % 256; n = Math.floor(n / 256); }
    return out;
  }
  const lengthOf = (parts) => parts.reduce((sum, p) => sum + p.length, 0);
  const el = (id, parts) => [new Uint8Array(bytes(id).concat(size(lengthOf(parts))))].concat(parts);
  const num = (id, n) => el(id, [new Uint8Array(bytes(n))]);
  const str = (id, s) => el(id, [new TextEncoder().encode(s)]);
  const float = (id, n) => { const b = new Uint8Array(8); new DataView(b.buffer).setFloat64(0, n); return el(id, [b]); };

  // how the colours are stored, so every player shows them alike (numbers from the WebM / H.273 lists)
  const MATRIX = { rgb: 0, bt709: 1, bt470bg: 5, smpte170m: 6 };
  const TRANSFER = { bt709: 1, smpte170m: 6, 'iec61966-2-1': 13 };
  const PRIMARIES = { bt709: 1, bt470bg: 5, smpte170m: 6 };
  function colour(space) {
    if (!space || !space.matrix) return [];
    return el(0x55B0, [].concat(num(0x55B1, MATRIX[space.matrix] || 1), num(0x55B9, space.fullRange ? 2 : 1),
      num(0x55BA, TRANSFER[space.transfer] || 1), num(0x55BB, PRIMARIES[space.primaries] || 1)));
  }

  function webm(frames, w, h, codec, space) {  // frames: [{ data, key }]
    const at = (i) => Math.round(i * 1000 / FPS);
    const head = el(0x1A45DFA3, [].concat(num(0x4286, 1), num(0x42F7, 1), num(0x42F2, 4), num(0x42F3, 8), str(0x4282, 'webm'), num(0x4287, 2), num(0x4285, 2)));
    const info = el(0x1549A966, [].concat(num(0x2AD7B1, 1000000), float(0x4489, frames.length * 1000 / FPS), str(0x4D80, 'Abundant Life Live'), str(0x5741, 'Abundant Life Live')));
    const tracks = el(0x1654AE6B, el(0xAE, [].concat(num(0xD7, 1), num(0x73C5, 1), num(0x83, 1), num(0x9C, 0), str(0x86, codec),
      num(0x23E383, Math.round(1e9 / FPS)), el(0xE0, [].concat(num(0xB0, w), num(0xBA, h), colour(space))))));
    const clusters = [];
    const starts = [];
    frames.forEach((f, i) => {
      if (f.key || !clusters.length) { starts.push(i); clusters.push([].concat(num(0xE7, at(i)))); }
      const rel = at(i) - at(starts[starts.length - 1]);
      const block = [new Uint8Array([0x81, rel >> 8 & 255, rel & 255, f.key ? 0x80 : 0]), f.data];
      el(0xA3, block).forEach((p) => clusters[clusters.length - 1].push(p));
    });
    const whole = clusters.map((c) => el(0x1F43B675, c));
    // Cues before the clusters: a player can jump back to the start without reading the whole file. Fixed-size
    // numbers, so the cues' own length is known before the positions are.
    const fixed = (id, n) => el(id, [new Uint8Array([n >>> 24, n >>> 16 & 255, n >>> 8 & 255, n & 255])]);
    const cues = (places) => el(0x1C53BB6B, [].concat(...starts.map((s, i) => el(0xBB, [].concat(fixed(0xB3, at(s)), el(0xB7, [].concat(num(0xF7, 1), fixed(0xF1, places[i]))))))));
    let place = lengthOf(info) + lengthOf(tracks) + lengthOf(cues(starts.map(() => 0)));
    const places = whole.map((c) => { const here = place; place += lengthOf(c); return here; });
    const segment = el(0x18538067, [].concat(info, tracks, cues(places), ...whole));
    return new Blob(head.concat(segment), { type: 'video/webm' });
  }

  const supported = () => typeof window.VideoEncoder === 'function' && typeof window.VideoFrame === 'function';

  async function encode(m, w, h, progress, stopped) {
    if (!supported()) throw new Error('A moving background can only be made on the church computer itself, in the Abundant Life Live app or a current Chrome.');
    await loadArt(m.art);
    const setup = { codec: 'vp8', width: w, height: h, bitrate: 7e6, framerate: FPS, latencyMode: 'quality' };
    const able = await VideoEncoder.isConfigSupported(setup).catch(() => null);
    if (!able || !able.supported) throw new Error('This browser can’t save videos. Use the Abundant Life Live app or a current Chrome.');
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const g = canvas.getContext('2d', { alpha: false });
    const frames = [];
    let failed = null;
    let space = null;
    const encoder = new VideoEncoder({
      output: (chunk, meta) => {
        if (meta && meta.decoderConfig && meta.decoderConfig.colorSpace) space = meta.decoderConfig.colorSpace;
        const data = new Uint8Array(chunk.byteLength); chunk.copyTo(data); frames.push({ data, key: chunk.type === 'key' });
      },
      error: (e) => { failed = e; },
    });
    encoder.configure(setup);
    const total = Math.round(m.seconds * FPS);
    try {
      for (let i = 0; i < total; i++) {
        if (failed) throw failed;
        if (stopped && stopped()) return null;
        draw(g, w, h, m, i / total);
        const frame = new VideoFrame(canvas, { timestamp: Math.round(i * 1e6 / FPS), duration: Math.round(1e6 / FPS) });
        encoder.encode(frame, { keyFrame: i % (FPS * 2) === 0 });
        frame.close();
        while (encoder.encodeQueueSize > 4 && !failed) await new Promise((r) => setTimeout(r, 4));
        if (i % 6 === 0) { if (progress) progress(i / total); await new Promise((r) => setTimeout(r, 0)); }
      }
      await encoder.flush();
    } finally {
      if (encoder.state !== 'closed') encoder.close();
    }
    if (failed) throw failed;
    if (frames.length !== total) throw new Error('The video came out incomplete. Try again.');
    if (progress) progress(1);
    return webm(frames, w, h, 'V_VP8', space);
  }

  window.AlliveMotion = { STYLES, fromStyle, draw, play, loadArt, encode, supported, FPS };
})();

// The Band page's click (see e2e_live.py, E2E_ONLY=band): tempo per song, exact timing, and that nothing on the
// network or the projector stops it.
// node e2e_band_click.js <url of band.html> <result.json> <screenshot folder>
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [url, outFile, shotDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  page.on('pageerror', (e) => result.page_errors.push(String(e.stack || e).slice(0, 600)));
  const waitFor = async (fn, what, ms = 6000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e); }
      await page.waitForTimeout(80);
    }
    return what + ': ' + JSON.stringify(last);
  };
  const set = () => page.evaluate(async () => (await (await fetch('/api/sunday-prep/band/set', { cache: 'no-store' })).json()).items);
  const go = (id) => context.request.post(new URL('/api/sunday-prep/go', url).href, { data: { id, slide: 0 } });
  const title = () => page.locator('#click-title').innerText();
  const loudest = (ms) => page.evaluate(async (ms) => {  // what really comes out of the click's volume control
    const { ctx, gain } = window.Band.click;
    const ear = ctx.createAnalyser();
    ear.fftSize = 32768;
    gain.connect(ear);
    await new Promise((r) => setTimeout(r, ms));
    const data = new Float32Array(ear.fftSize);
    ear.getFloatTimeDomainData(data);
    gain.disconnect(ear);
    return Math.max(...data.map(Math.abs));
  }, ms);

  try {
    const songs = (await (await context.request.get(new URL('/api/sunday-prep/band/set', url).href)).json()).items.filter((i) => i.kind === 'song');
    await go(songs[0].item);
    await page.goto(url);
    check('songs', await waitFor(async () => (await page.locator('article.song').count()) >= 2, 'songs'));
    check('hidden_until_asked', !(await page.locator('#click-bar').isVisible()));

    // ----- the sound: every click exactly where it belongs, beat 1 the loudest -----
    result.notes.bars = await page.evaluate(() => [[72, '4/4'], [140, '6/8'], [93, '3/4']].map(([bpm, time]) => {
      const context = new OfflineAudioContext(1, 1, 44100);
      const bar = window.Band.barOfClicks(context, { bpm, time });
      const data = bar.getChannelData(0);
      const starts = [];
      const peaks = [];
      for (let i = 0; i < data.length; i += 1) {
        if (Math.abs(data[i]) > 0.01) { starts.push(i / 44100); let top = 0; for (let j = i; j < i + 1800; j += 1) top = Math.max(top, Math.abs(data[j] || 0)); peaks.push(top); i += 4000; }
      }
      return { bpm, time, length: bar.duration, worst: Math.max(...starts.map((s, n) => Math.abs(s - n * 60 / bpm))), peaks };
    }));
    check('clicks_exact', result.notes.bars.every((b) => b.worst < 0.0005 && b.peaks.length === { '4/4': 4, '6/8': 6, '3/4': 3 }[b.time]
      && Math.abs(b.length - b.peaks.length * 60 / b.bpm) < 0.0001));
    check('accents', result.notes.bars.every((b) => b.peaks.slice(1).every((p) => p < b.peaks[0])) && result.notes.bars[1].peaks[3] > result.notes.bars[1].peaks[2]);

    // ----- pick a song, set its tempo, save it for everyone -----
    const card = page.locator(`#song-${songs[0].item}`);
    await card.locator('.tempo').click();
    check('bar_opens_on_song', await page.locator('#click-bar').isVisible() && await title() === songs[0].title);
    check('says_no_tempo', (await page.locator('#click-note').innerText()).includes('No tempo saved'));
    await page.fill('#click-bpm', '120');
    await page.press('#click-bpm', 'Tab');
    await page.locator('#click-save').click();
    check('saved', await waitFor(async () => { const t = (await set()).find((i) => i.item === songs[0].item).tempo; return !!t && t.bpm === 120 && t.time === '4/4'; }, 'saved'));
    check('shown_on_card', await waitFor(async () => (await card.locator('.tempo').innerText()) === '♩ 120', 'card'));

    // ----- play; change the tempo while it plays; the church computer drops out -----
    await page.locator('#click-play').click();
    check('heard', (await loudest(700)) > 0.2);
    check('stop_shown', (await page.locator('#click-play').innerText()) === '■ Stop');
    const first = await page.evaluate(() => ({ at: window.Band.click.on.at, bar: window.Band.click.on.bar }));
    await page.locator('#click-up').click();
    await page.locator('#click-up').click();
    const second = await page.evaluate(() => ({ at: window.Band.click.on.at, bar: window.Band.click.on.bar }));
    const bars = (second.at - first.at) / first.bar;
    check('new_tempo_on_beat_one', Math.abs(bars - Math.round(bars)) < 1e-6 && Math.round(bars) >= 1 && Math.abs(second.bar - 4 * 60 / 122) < 0.001 || { first, second });
    check('no_gap_while_changing', (await loudest(600)) > 0.2);
    check('lights_move', await waitFor(async () => (await page.locator('#click-beats i.on').count()) === 1, 'lights'));
    await page.screenshot({ path: path.join(shotDir, 'band-click.png') });
    await go(songs[1].item);
    check('next_song_marked', await waitFor(async () => (await page.locator('article.song.live').getAttribute('data-item')) === songs[1].item, 'live'));
    check('still_the_same_click', await title() === songs[0].title && (await loudest(700)) > 0.2);
    await page.route('**/api/**', (r) => r.abort());
    await page.waitForTimeout(2500);
    check('plays_without_the_network', (await loudest(700)) > 0.2);
    await page.unroute('**/api/**');

    // ----- stop: silent, and the live song is made ready -----
    await page.locator('#click-play').click();
    check('silent', (await loudest(900)) === 0 || 'still sounding');
    check('live_song_ready', await waitFor(async () => await title() === songs[1].title, 'ready'));
    await page.keyboard.press(' ');
    check('space_starts', (await page.locator('#click-play').innerText()) === '■ Stop');
    await page.keyboard.press(' ');
    check('space_stops', (await page.locator('#click-play').innerText()) === '▶ Start');

    // ----- tapping along at 100 -----
    const tapped = await page.evaluate(async () => {
      for (let i = 0; i < 6; i += 1) {
        document.getElementById('click-tap').dispatchEvent(new PointerEvent('pointerdown'));
        await new Promise((r) => setTimeout(r, 600));
      }
      return window.Band.click.tempo.bpm;
    });
    check('tap', Math.abs(tapped - 100) <= 2 || tapped);

    // ----- another device: the saved tempo, not this one's unsaved changes; and a phone's width -----
    const phone = await (await browser.newContext({ viewport: { width: 390, height: 780 } })).newPage();
    phone.on('pageerror', (e) => result.page_errors.push('phone: ' + e));
    await phone.goto(url);
    await phone.locator(`#song-${songs[0].item} .tempo`).click();
    check('others_get_saved_tempo', (await phone.locator('#click-bpm').inputValue()) === '120');
    check('phone_fits', await phone.evaluate(() => { const wide = [...document.querySelectorAll('#click-bar, #click-bar *, .song-tools *')].filter((n) => n.getBoundingClientRect().right > innerWidth + 1).map((n) => n.id || n.className); return !wide.length || wide; }));
    await phone.screenshot({ path: path.join(shotDir, 'band-click-phone.png') });
    // the take-home file has the tempo and the click too
    const pack = await context.newPage();
    pack.on('pageerror', (e) => result.page_errors.push('pack: ' + e));
    const file = path.join(shotDir, 'click-pack.html');
    fs.writeFileSync(file, await (await context.request.get(new URL('/api/sunday-prep/band/pack', url).href)).text());
    await pack.goto('file://' + file);
    await pack.locator(`#song-${songs[0].item} .tempo`).click();
    await pack.locator('#click-play').click();
    check('pack_click', await pack.evaluate(() => !!window.Band.click.on && window.Band.click.tempo.bpm === 120));
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

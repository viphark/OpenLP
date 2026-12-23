// Drives the Chrome projector page (projector.html) against a running OpenLP (see e2e_live.py).
// node e2e_projector_browser.js <base url> <result.json> <screenshot folder>
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, shotDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [], console_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  let page = await context.newPage();
  const watch = (p) => {
    p.on('pageerror', (e) => result.page_errors.push(String(e)));
    p.on('console', (m) => { if (m.type() === 'error') result.console_errors.push(m.text()); });
  };
  watch(page);
  const api = (p, body) => page.evaluate(async ([p, body]) => {
    const r = await fetch(p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { cache: 'no-store' });
    const text = await r.text();
    try { return JSON.parse(text); } catch (e) { return { status: r.status, text: text.slice(0, 100) }; }
  }, [p, body]);
  const fetchStatus = (p, headers) => page.evaluate(async ([p, headers]) => (await fetch(p, { headers: headers || {} })).status, [p, headers]);
  const waitFor = async (fn, what, ms = 8000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e); }
      await page.waitForTimeout(150);
    }
    return what + ': ' + JSON.stringify(last);
  };
  const display = () => page.frame({ url: /projector-display\.html/ });
  const present = async () => {
    const frame = display();
    if (!frame) return '(no frame)';
    return frame.evaluate(() => { const s = document.querySelector('.slides section.present section.present, .slides section.present'); return s ? s.innerText : '(none)'; });
  };
  const itemId = async (word) => (await api('/api/sunday-prep/service')).find((i) => i.title.includes(word)).id;

  try {
    await page.goto(base + 'projector.html');
    check('frame_loaded', await waitFor(async () => !!(display() && await display().evaluate(() => !!window.sundayPrepReady)), 'frame'));
    check('chrome_in_charge', await waitFor(async () => (await api('/api/sunday-prep/projector/status')).in_charge === true, 'in charge'));

    await api('/api/sunday-prep/go', { id: await itemId('Way Maker'), slide: 0 });
    check('song_verse', await waitFor(async () => (await present()).includes('moving in our midst') || await present(), 'verse'));
    await api('/api/v2/controller/progress', { action: 'next' });
    check('song_next', await waitFor(async () => (await present()).toLowerCase().includes('miracle worker') || await present(), 'chorus'));
    await page.waitForTimeout(900);
    await page.screenshot({ path: path.join(shotDir, 'proj-song.png') });
    const grab = await api('/api/v2/core/live-image');  // what OpenLP's own (now invisible) projector window shows
    if (grab && grab.binary_image) fs.writeFileSync(path.join(shotDir, 'openlp-song.png'), Buffer.from(grab.binary_image.split(',')[1], 'base64'));

    await api('/api/v2/core/display', { display: 'blank' });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(shotDir, 'proj-blank.png') });
    await api('/api/v2/core/display', { display: 'show' });
    await page.waitForTimeout(1200);
    check('shows_again', (await present()).toLowerCase().includes('miracle worker') || await present());

    // Reloading the projector page rebuilds the same picture
    await page.reload();
    check('reload_restores', await waitFor(async () => (await present()).toLowerCase().includes('miracle worker') || await present(), 'reload'));

    // A picture (announcement loop)
    await api('/api/sunday-prep/go', { id: await itemId('Announcements'), slide: 1 });
    check('image_shown', await waitFor(async () => {
      const src = await display().evaluate(() => { const img = document.querySelector('.slides section.present img'); return img ? img.getAttribute('src') : ''; });
      return src.startsWith('/api/sunday-prep/file?u=') || src;
    }, 'image'));
    const imgSrc = await display().evaluate(() => document.querySelector('.slides section.present img').getAttribute('src'));
    check('image_served', (await fetchStatus(imgSrc)) === 200);
    await api('/api/v2/core/display', { display: 'show' });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(shotDir, 'proj-image.png') });

    // Only files OpenLP put on the projector are served
    check('no_other_files', (await fetchStatus('/api/sunday-prep/file?u=' + encodeURIComponent('file:///etc/passwd'))) === 404);
    check('display_files_only', (await fetchStatus('/api/sunday-prep/display/..%2F..%2Fapp.py')) === 404);

    // A video: Chrome loads it itself (ranges, so it can seek)
    const video = (await api('/api/sunday-prep/service')).find((i) => i.kind === 'video');
    if (video) {
      await api('/api/sunday-prep/go', { id: video.id, slide: 0 });
      check('video_loaded', await waitFor(async () => {
        const v = await page.evaluate(() => { const el = document.getElementById('video'); return { src: el.getAttribute('src') || '', hidden: el.hidden }; });
        return (v.src.startsWith('/api/sunday-prep/file?u=') && !v.hidden) || v;
      }, 'video'));
      const videoSrc = await page.evaluate(() => document.getElementById('video').getAttribute('src'));
      check('video_range', (await fetchStatus(videoSrc, { Range: 'bytes=0-99' })) === 206);
      result.notes.video_poll = (await api('/api/sunday-prep/projector/poll?after=999999999')).video;
      // Playback controls: OpenLP's API has none, Sunday Prep's /media does; Chrome's video follows OpenLP
      const m0 = await api('/api/sunday-prep/media');
      check('media_state_video', (m0.video === true && m0.length > 5000) || m0);
      const stage = await context.newPage();
      watch(stage);
      await stage.goto(base);
      check('media_bar_shown', await waitFor(async () => await stage.evaluate(() => !document.getElementById('media-bar').hidden), 'media bar'));
      await api('/api/sunday-prep/media', { action: 'stop' });
      await page.waitForTimeout(500);
      await stage.click('#media-play');  // the big play button on the Live screen
      check('media_playing', await waitFor(async () => (await api('/api/sunday-prep/media')).playing === true || await api('/api/sunday-prep/media'), 'playing'));
      check('media_bar_playing', await waitFor(async () => await stage.evaluate(() => document.getElementById('media-bar').classList.contains('playing')), 'bar playing'));
      check('media_chrome_playing', await waitFor(async () => await page.evaluate(() => !document.getElementById('video').paused), 'chrome playing'));
      check('media_moves', await waitFor(async () => (await api('/api/sunday-prep/media')).position > 300 || await api('/api/sunday-prep/media'), 'position'));
      await stage.screenshot({ path: path.join(shotDir, 'stage-video.png') });
      // the confidence monitor plays the same video (karaoke words and all), in step and silent
      const conf = await context.newPage();
      watch(conf);
      await conf.goto(new URL('confidence.html', page.url()).href);
      check('confidence_video_mirror', await waitFor(async () => conf.evaluate(() => {
        const frame = document.getElementById('mirror');
        const v = frame && frame.contentDocument && frame.contentDocument.getElementById('video');
        return !!(v && v.getAttribute('src') && v.muted && !v.paused);
      }), 'confidence video'));
      const box = await conf.locator('#mirrorBox').boundingBox();
      check('confidence_video_size', !!box && box.width > 1000 || box);
      // as big as the stage screen allows: fills the middle area's height or width, no caption underneath
      const fill = await conf.evaluate(() => {
        const area = document.getElementById('currentBox').getBoundingClientRect();
        const b = document.getElementById('mirrorBox').getBoundingClientRect();
        return { area: [area.width, area.height], box: [b.width, b.height], vh: innerHeight,
          caption: !!document.querySelector('.media .cap') };
      });
      result.notes.confidence_video_fill = fill;
      check('confidence_video_fills', (fill.box[1] >= fill.area[1] * 0.97 || fill.box[0] >= fill.area[0] * 0.97) &&
        fill.box[1] > fill.vh * 0.8 && !fill.caption);
      await conf.screenshot({ path: path.join(shotDir, 'confidence-video.png') });
      await conf.close();
      const sought = await api('/api/sunday-prep/media', { action: 'seek', value: 8000 });
      check('media_seek', (sought.position >= 7500) || sought);
      await stage.click('#media-play');  // now pause
      check('media_paused', await waitFor(async () => (await api('/api/sunday-prep/media')).playing === false, 'paused'));
      check('media_chrome_paused', await waitFor(async () => await page.evaluate(() => document.getElementById('video').paused), 'chrome paused'));
      const loopBefore = (await api('/api/sunday-prep/media')).loop;
      await stage.click('#media-loop');
      check('media_loop_toggles', await waitFor(async () => (await api('/api/sunday-prep/media')).loop === !loopBefore, 'loop'));
      await stage.click('#media-loop');
      await stage.click('#media-stop');
      check('media_stopped', await waitFor(async () => { const m = await api('/api/sunday-prep/media'); return (m.playing === false && m.position < 1000) || m; }, 'stopped'));
      check('media_bad_action', (await api('/api/sunday-prep/media', { action: 'explode' })).status === 400);
      // Looping belongs to each video (saved in the service), not to every video like OpenLP's own switch
      const svcVideo = async () => (await api('/api/sunday-prep/service')).find((i) => i.id === video.id);
      check('video_loop_off_after_toggles', (await svcVideo()).loop_video === !!loopBefore);
      await api('/api/sunday-prep/video-loop', { id: video.id, on: true });
      check('video_loop_saved', (await svcVideo()).loop_video === true && (await svcVideo()).notes === '');
      check('video_loop_mark', await waitFor(async () => (await stage.locator('#flow .flow-item .loop-mark').count()) === 1, 'loop mark'));
      check('video_loop_live_now', (await api('/api/sunday-prep/media')).loop === true);
      await api('/api/sunday-prep/go', { id: await itemId('Goodness'), slide: 0 });
      await page.waitForTimeout(600);
      await api('/api/sunday-prep/go', { id: video.id, slide: 0 });
      check('video_loop_applied_when_live', await waitFor(async () => { const m = await api('/api/sunday-prep/media'); return (m.video && m.loop === true) || m; }, 'loop applied'));
      // through the end of a looping video: it starts over with no blank screen in between
      // (OpenLP may still be loading the video it just put live: wait for it, then play until it is playing)
      await page.waitForTimeout(1500);
      for (let i = 0; i < 4 && (await api('/api/sunday-prep/media')).playing !== true; i++) {
        await api('/api/sunday-prep/media', { action: 'play' });
        await waitFor(async () => (await api('/api/sunday-prep/media')).playing === true, 'playing again', 3000);
      }
      check('video_loop_playing_before_end', (await api('/api/sunday-prep/media')).playing === true);
      const len = (await api('/api/sunday-prep/media')).length;
      await api('/api/sunday-prep/media', { action: 'seek', value: Math.max(0, len - 1500) });
      const seen = await page.evaluate(async () => {
        const out = { blank: false, hidden: false, samples: 0 };
        const end = Date.now() + 4000;
        while (Date.now() < end) {
          const poll = await (await fetch('/api/v2/core/poll', { cache: 'no-store' })).json().catch(() => null);
          const r = poll && (poll.results || poll);
          if (r && r.blank) out.blank = true;
          if (document.getElementById('video').hidden) out.hidden = true;
          // OpenLP's "black" is Reveal's pause overlay in the display drawn over the video
          try {
            const w = document.getElementById('display').contentWindow;
            if (w.Reveal && w.Reveal.isPaused() && w.document.body.style.opacity !== '0') out.black = (out.black || 0) + 1;
          } catch (e) { out.frameError = String(e).slice(0, 80); }
          out.samples++;
          await new Promise((res) => setTimeout(res, 100));
        }
        return out;
      });
      const after = await api('/api/sunday-prep/media');
      check('video_loop_no_blank', (!seen.blank && !seen.hidden && !seen.black && !seen.frameError && seen.samples > 10) || seen);
      check('video_loop_starts_over', (after.playing === true && after.position < len - 1500) || after);
      result.notes.video_loop_end = { seen, after, len };
      // right-click → Loop this video turns it off again, and the next time it goes live it plays once
      await stage.locator('#flow .flow-item', { hasText: video.title.replace(/^Sunday Prep: /, '').slice(0, 12) }).first().click({ button: 'right' });
      await stage.locator('#menu .menu-item', { hasText: 'Loop this video' }).click();
      check('video_loop_menu_off', await waitFor(async () => (await svcVideo()).loop_video === false, 'menu off'));
      check('video_loop_off_live', await waitFor(async () => (await api('/api/sunday-prep/media')).loop === false, 'loop off'));
      await stage.screenshot({ path: path.join(shotDir, 'stage-video-loop.png') });
      await stage.close();
      // Then a song again: the video goes away
      await api('/api/sunday-prep/go', { id: await itemId('Goodness'), slide: 0 });
      check('video_cleared', await waitFor(async () => await page.evaluate(() => document.getElementById('video').hidden), 'video cleared'));
      check('media_none_for_song', (await api('/api/sunday-prep/media')).video === false);
    } else {
      check('video_item_in_service', 'no video item');
    }

    // Confidence monitor
    const conf = await context.newPage();
    watch(conf);
    await conf.goto(base + 'confidence.html');
    check('confidence', await waitFor(async () => (await conf.locator('#title').innerText()).toLowerCase() === 'goodness of god' || await conf.locator('#title').innerText(), 'confidence title'));
    check('confidence_text', await waitFor(async () => (await conf.locator('#current').innerText()).toLowerCase().includes('i love you lord') || await conf.locator('#current').innerText(), 'confidence text'));
    check('confidence_clock', /\d:\d\d/.test(await conf.locator('#clock').innerText()));
    await conf.screenshot({ path: path.join(shotDir, 'confidence.png') });
    await conf.close();
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

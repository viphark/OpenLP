// Worship tracks on the Live screen (see e2e_live.py, E2E_ONLY=tracks): adding files, which side each sound comes
// out of, learning the slides, the slides following, and the operator taking them over.
// node e2e_tracks_browser.js <url> <result.json> <screenshot folder, with music.wav, click.wav and words.wav in it>
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [url, outFile, shotDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(10000);
  page.on('pageerror', (e) => result.page_errors.push(String(e.stack || e).slice(0, 600)));
  const waitFor = async (fn, what, ms = 8000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e); }
      await page.waitForTimeout(60);
    }
    return what + ': ' + JSON.stringify(last);
  };
  const api = (p, body) => page.evaluate(async ([p, body]) => {
    const r = await fetch('/api/sunday-prep/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { cache: 'no-store' });
    return r.json().catch(() => ({ status: r.status }));
  }, [p, body]);
  const live = () => page.evaluate(() => ({ slide: AbundantLife.state.slide, item: AbundantLife.state.liveId, song: AbundantLife.state.live && AbundantLife.state.live.song_id }));
  const track = () => page.evaluate(() => AbundantLife.tracks._state());
  const slideIs = (n, ms) => waitFor(async () => (await live()).slide === n || await live(), 'slide ' + n, ms);
  const add = (part, file) => page.locator(`#tr-rows input[data-part="${part}"]`).setInputFiles(path.join(shotDir, file));

  try {
    await page.goto(url);
    check('loaded', await waitFor(async () => (await page.locator('#flow .flow-item').count()) >= 8, 'flow'));
    const songs = (await api('service')).filter((i) => i.kind === 'song' && i.slides >= 3);
    check('two_songs', songs.length >= 2 || songs);
    const go = (i, slide) => api('go', { id: songs[i].id, slide });
    await go(0, 0);
    check('chip_shown', await waitFor(async () => await page.locator('#live-tracks').innerText() === '+ Tracks' && await page.locator('#live-tracks').isVisible(), 'chip'));
    check('no_bar_without_tracks', !(await page.locator('#track-bar').isVisible()));
    const songId = (await live()).song;
    await waitFor(async () => { await page.locator('#live-tracks').click(); return page.locator('#tracks').isVisible(); }, 'window');

    // ----- files -----
    await add('music', 'words.wav');
    check('not_a_sound_refused', await waitFor(async () => (await page.locator('#tr-status').innerText()).includes('can’t play'), 'refused'));
    await add('music', 'music.wav');
    check('music_added', await waitFor(async () => (await page.locator('#tr-status').innerText()) === 'music.wav added.', 'music'));
    await add('click', 'click.wav');
    check('click_added', await waitFor(async () => (await page.locator('#tr-status').innerText()) === 'click.wav added.', 'click'));
    await page.locator('#tr-close').click();
    check('bar_shown', await page.locator('#track-bar').isVisible());
    check('old_auto_hidden', await waitFor(async () => !(await page.locator('#live-rec').isVisible()), 'rec hidden'));
    // Play before saying what this computer plays: it asks, and stays silent
    await page.locator('#track-play').click();
    check('asks_first', await page.locator('#tracks').isVisible() && (await track()).play === null);
    await page.locator('#tr-route').selectOption('split');
    await page.screenshot({ path: path.join(shotDir, 'tracks-window.png') });
    await page.locator('#tr-close').click();
    check('ready', await waitFor(async () => (await track()).ready, 'ready'));

    // ----- left and right: the same wiring, played into memory. music.wav is 440 Hz, click.wav 1000 Hz -----
    const sides = await page.evaluate(async (songId) => {
      const loudness = (data, rate, hz) => { let a = 0, b = 0; for (let i = 0; i < data.length; i++) { const w = 2 * Math.PI * hz * i / rate; a += data[i] * Math.cos(w); b += data[i] * Math.sin(w); } return 2 * Math.hypot(a, b) / data.length; };
      const out = {};
      for (const split of [true, false]) {
        const context = new OfflineAudioContext(2, 44100, 44100);
        const buffers = {};
        for (const part of ['music', 'click']) buffers[part] = await context.decodeAudioData(await (await fetch(`/api/sunday-prep/tracks/${songId}/${part}`)).arrayBuffer());
        AbundantLife.tracks._connect(context, buffers, { music: 100, click: 100, cues: 100 }, split).sources.forEach((s) => s.start(0));
        const heard = await context.startRendering();
        out[split ? 'split' : 'music'] = [0, 1].map((c) => [440, 1000].map((hz) => Math.round(100 * loudness(heard.getChannelData(c), 44100, hz))));
      }
      return out;
    }, songId);
    result.notes.sides = sides;
    const [left, right] = sides.split;
    check('click_only_left', left[1] > 5 && left[0] === 0 || sides);
    check('music_only_right', right[0] > 5 && right[1] === 0 || sides);
    check('music_only_has_no_click', sides.music[0][1] === 0 && sides.music[1][1] === 0 && sides.music[0][0] > 5 && sides.music[1][0] > 5 || sides);

    // ----- learn the slides -----
    check('follow_off_before_learning', await page.locator('#track-follow').isDisabled());
    await page.locator('#track-learn').click();
    check('learning', await waitFor(async () => { const s = await track(); return !!(s.play && s.play.learning && s.play.at > 1); }, 'learning'));
    await go(0, 1); await slideIs(1);
    await waitFor(async () => (await track()).play.at > 2.2, 'later');
    await go(0, 2); await slideIs(2);
    await page.screenshot({ path: path.join(shotDir, 'tracks-learning.png') });
    await page.locator('#track-learn').click();
    check('learned', await waitFor(async () => (await api('tracks/' + songId)).steps.length === 3, 'steps'));
    const steps = (await api('tracks/' + songId)).steps;
    result.notes.steps = steps;
    check('plays_on_after_learning', !!(await track()).play);
    await page.locator('#track-play').click();
    check('stopped', (await track()).play === null);

    // ----- the slides follow -----
    await go(0, 0); await slideIs(0);
    await page.locator('#track-play').click();
    const at = {};
    for (const n of [1, 2]) { check('follows_' + n, await slideIs(n)); at[n] = (await track()).play.at * 1000; }
    result.notes.late = [1, 2].map((n) => Math.round(at[n] - steps[n].at));
    check('follows_on_time', result.notes.late.every((ms) => ms > -50 && ms < 700) || result.notes.late);
    check('still_following', (await track()).play.follow);
    // the operator goes back: the slides are theirs, the music carries on
    await page.waitForTimeout(300);
    await go(0, 0); await slideIs(0);
    check('operator_takes_over', await waitFor(async () => { const s = await track(); return !!s.play && !s.play.follow; }, 'taken over'));
    await page.waitForTimeout(500);
    check('operator_not_fought', (await live()).slide === 0);
    await page.locator('#track-follow').click();
    check('follow_again', await slideIs(2));
    // the next song goes live while the track is still playing: it can still be stopped
    await go(1, 0);
    check('next_song_live', await waitFor(async () => (await live()).item === songs[1].id, 'next song'));
    await page.waitForTimeout(400);
    check('plays_into_next_song', !!(await track()).play && await page.locator('#track-bar').isVisible());
    check('next_song_slide_left_alone', (await live()).slide === 0);
    await page.locator('#track-play').click();
    check('bar_gone', await waitFor(async () => !(await page.locator('#track-bar').isVisible()), 'gone'));

    // ----- the end of the track; volume; a wrong start; music only -----
    await go(0, 0);
    check('ready_again', await waitFor(async () => (await track()).ready, 'ready'));
    await page.evaluate(() => { const v = document.getElementById('track-volume'); v.value = 30; v.dispatchEvent(new Event('input')); v.dispatchEvent(new Event('change')); });
    check('volume_kept', await waitFor(async () => (await api('tracks/' + songId)).volumes.music === 30, 'volume'));
    await page.evaluate(() => { const s = document.getElementById('track-seek'); s.value = 5; s.dispatchEvent(new Event('input')); });
    await page.locator('#track-play').click();
    check('starts_partway', await waitFor(async () => (await track()).play.at >= 5, 'at 5'));
    check('partway_slide', await slideIs(2));
    check('ends_by_itself', await waitFor(async () => (await track()).play === null, 'end', 8000));

    // ----- a song with tracks isn't deleted by mistake; files removed -----
    const refused = await api('song-delete', { id: songId, song_id: songId });
    check('delete_refused', String(refused.error).includes('worship tracks') || refused);
    await page.locator('#live-tracks').click();
    await page.locator('#tr-rows [aria-label="Remove Click"]').click();
    await waitFor(async () => (await page.locator('#tr-rows [aria-label="Remove Click"]').count()) === 0, 'click removed');
    await page.locator('#tr-rows [aria-label="Remove Music"]').click();
    check('removed', await waitFor(async () => Object.keys((await api('tracks/' + songId)).parts).length === 0, 'removed'));
    await page.locator('#tr-close').click();
    check('rec_back', await waitFor(async () => await page.locator('#live-rec').isVisible(), 'rec'));
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

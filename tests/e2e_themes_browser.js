// The theme designer against a running OpenLP (E2E_ONLY=themes, see e2e_live.py): from scratch, a picture, a video, a
// moving background, "Design with Claude" (a stand-in answers), and what the projector page then shows.
// node e2e_themes_browser.js <url> <result.json> <work folder>
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [url, outFile, work] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  page.on('pageerror', (e) => result.page_errors.push(String(e) + ' @ ' + String(e.stack || '').slice(0, 600)));
  const api = (p) => page.evaluate(async (p) => (await fetch(p, { cache: 'no-store' })).json(), p);
  const waitFor = async (fn, what, ms = 8000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e); }
      await page.waitForTimeout(150);
    }
    return what + ': ' + JSON.stringify(last);
  };
  const shot = (name, on = page) => on.screenshot({ path: path.join(work, name + '.png') });
  const open = async (button) => {
    await page.locator('#theme-open').click();
    await page.locator(button).click();
    return waitFor(async () => await page.locator('#te-save').isEnabled(), 'designer');
  };
  const set = (id, value) => page.locator(id).evaluate((n, v) => { n.value = v; n.dispatchEvent(new Event('input')); n.dispatchEvent(new Event('change')); }, value);
  const saved = async (name, ms = 60000) => {
    const done = await waitFor(async () => await page.locator('#theme-editor').isHidden() && (await api('/api/sunday-prep/themes')).themes.some((t) => t.name === name), name, ms);
    return done === true || done + ' ' + await page.locator('#te-status').innerText();
  };
  const describe = async (name) => (await api('/api/sunday-prep/theme-design?name=' + encodeURIComponent(name))).theme;

  try {
    await page.goto(url);
    await page.locator('#theme-open').waitFor();

    // ----- from scratch: a gradient, words in the lower third -----
    check('opens', await open('#theme-new'));
    await page.locator('#te-save').click();
    check('needs_a_name', /name/i.test(await page.locator('#te-status').innerText()));
    await page.locator('#te-newname').fill('Lower words');
    await set('#te-bg', 'gradient');
    await set('#te-g1', '#204060');
    await set('#te-place', 'lower');
    await set('#te-khmer', 'Hanuman');
    await page.locator('#te-save').click();
    check('gradient_saved', await saved('Lower words'));
    const lower = await describe('Lower words');
    check('gradient_values', lower.background === 'gradient' && lower.gradient_start === '#204060' && lower.khmer_font === 'Hanuman' && lower.area.y === 60 && lower.fade === true || lower);

    // ----- the readability hint -----
    await open('#theme-new');
    await set('#te-bg', 'solid');
    await set('#te-bg-color', '#EEEEEE');
    check('warns_when_hard_to_read', await waitFor(async () => await page.locator('#te-hint').isVisible(), 'hint'));
    await set('#te-color', '#101010');
    check('no_warning_when_fine', await waitFor(async () => await page.locator('#te-hint').isHidden(), 'no hint'));

    // ----- a picture, darkened -----
    await set('#te-color', '#FFFFFF');
    await set('#te-bg', 'image');
    await page.locator('#te-newname').fill('Lower words');
    await page.locator('#te-save').click();
    check('needs_a_picture', /picture/i.test(await page.locator('#te-status').innerText()));
    await page.locator('#te-file').setInputFiles(path.join(work, 'Baptism photo.png'));
    await set('#te-dim', '50');
    await page.waitForTimeout(600);
    await page.locator('#te-save').click();
    check('name_taken_is_said', await waitFor(async () => /already a theme/.test(await page.locator('#te-status').innerText()), 'taken'));
    await page.locator('#te-newname').fill('Red picture');
    await page.locator('#te-save').click();
    check('picture_saved', await saved('Red picture'));
    result.notes.picture = await page.evaluate(async () => {
      const img = new Image();
      img.src = '/api/sunday-prep/theme-media?name=Red%20picture';
      await img.decode();
      const c = document.createElement('canvas');
      c.width = c.height = 1;
      c.getContext('2d').drawImage(img, 0, 0, 1, 1);
      return [img.naturalWidth, img.naturalHeight, c.getContext('2d').getImageData(0, 0, 1, 1).data[0]];
    });
    check('picture_darkened', result.notes.picture[0] === 1920 && Math.abs(result.notes.picture[2] - 100) < 12);

    // ----- Design with Claude: three designs, one changed, saved as a moving background -----
    await open('#theme-ask');
    await page.locator('#te-ask').fill('Sunrise behind a hill, warm and hopeful');
    await page.locator('#te-ask-new').click();
    check('three_designs', await waitFor(async () => (await page.locator('.te-design').count()) === 3, 'designs', 15000));
    check('first_is_shown', await page.locator('#te-newname').inputValue() === 'Dawn on the hill' && (await page.locator('#te-font').inputValue()) === 'Inter');
    await page.waitForTimeout(700);
    await shot('claude-designs');
    await page.locator('#te-ask').fill('golden words');
    await page.locator('#te-ask-change').click();
    check('changed', await waitFor(async () => (await page.locator('#te-color').inputValue()) === '#ffd23f', 'gold', 15000));
    await page.locator('#te-ask-undo').click();
    check('undone', (await page.locator('#te-color').inputValue()) === '#fff8e7');
    check('khmer_in_sample', (await page.locator('#te-sample').innerText()).includes('ព្រះអម្ចាស់'));
    await page.locator('#te-save').click();
    check('moving_saved', await saved('Dawn on the hill', 90000));
    const dawn = await describe('Dawn on the hill');
    check('recipe_kept', dawn.motion && dawn.motion.layers.length === 2 && dawn.motion.art.includes('<path') && dawn.motion.seconds === 8 && dawn.has_file || dawn);
    result.notes.video = await page.evaluate(async () => {
      const v = document.createElement('video');
      v.src = '/api/sunday-prep/theme-media?name=Dawn%20on%20the%20hill';
      await new Promise((r, j) => { v.onloadedmetadata = r; v.onerror = () => j(new Error('video')); });
      return [v.duration, v.videoWidth, v.videoHeight];
    });
    check('loops_exactly', JSON.stringify(result.notes.video) === '[8,1920,1080]');
    await page.locator('#theme-open').click();
    await page.waitForTimeout(500);
    await shot('theme-list');

    // ----- used in the service: the projector page plays it behind the words -----
    await page.locator('#theme-grid .theme-card', { hasText: 'Dawn on the hill' }).click();
    check('chosen', await waitFor(async () => (await api('/api/sunday-prep/themes')).current === 'Dawn on the hill', 'current'));
    await page.keyboard.press('Escape');
    const service = async (word) => page.locator('#flow .flow-item', { hasText: word }).first();
    await (await service('Way Maker')).dblclick();
    const projector = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    projector.on('pageerror', (e) => result.page_errors.push('projector: ' + e));
    await projector.goto(url.replace(/[^/]*$/, '') + 'projector.html');
    const video = () => projector.evaluate(() => { const v = document.getElementById('video'); return { hidden: v.hidden, paused: v.paused, time: v.currentTime, opacity: v.style.opacity, fit: getComputedStyle(v).objectFit, src: v.src, id: window.sundayPrepProjector.videoId }; });
    check('projector_plays_it', await waitFor(async () => { const v = await video(); return !v.hidden && !v.paused && v.time > 0.5 && v.fit === 'cover' && v.opacity === '0.5' || v; }, 'video', 15000));
    const words = () => projector.frame({ url: /projector-display/ }).evaluate(() => { const n = document.querySelector('.slides section.present .text-slides .present, .slides .present .present') || document.querySelector('.slides'); const main = [...document.querySelectorAll('.slides section')].find((s) => s.offsetWidth && s.innerText.trim()); return { font: getComputedStyle(main || n).fontFamily, text: document.querySelector('.slides').innerText.slice(0, 80) }; });
    result.notes.words = await words();
    await projector.waitForTimeout(1200);
    await shot('projector-moving', projector);

    // Bible passages take the default theme's background: the same file, not a copy of a large video
    check('bible_uses_same_file', await waitFor(async () => (await describe('Abundant Life Bible')).file_name === dawn.file_name
      && !fs.readdirSync(path.join(work, 'Data', 'themes', 'Abundant Life Bible')).some((f) => f.endsWith('.webm')), 'bible theme'));

    // the next song has the same theme: the background carries on without starting again
    const before = await video();
    await projector.evaluate(() => { window.jumps = 0; document.getElementById('video').addEventListener('loadstart', () => { window.jumps++; }); });
    await (await service('Goodness')).dblclick();
    check('next_song', await waitFor(async () => (await video()).id !== before.id, 'new video id', 10000));
    await projector.waitForTimeout(1500);
    check('openlp_plays_it_too', (await api('/api/sunday-prep/projector/poll?after=0&watch=1')).video.playing);
    check('background_carries_on', (await projector.evaluate(() => window.jumps)) === 0 && !(await video()).paused);

    // Khmer and English words together, in the theme's two fonts
    await page.evaluate(() => fetch('/api/sunday-prep/custom-slides', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: 'Khmer words', slides: ['ព្រះអម្ចាស់ជាអ្នកគង្វាលខ្ញុំ\nThe Lord is my shepherd'], where: 'next' }) }));
    await (await service('Khmer words')).waitFor();
    await (await service('Khmer words')).dblclick();
    const display = () => projector.frame({ url: /projector-display/ });
    check('khmer_on_projector', await waitFor(async () => (await display().evaluate(() => document.querySelector('.slides').innerText)).includes('គង្វាល'), 'khmer'));
    check('khmer_font_used', await display().evaluate(async () => { await document.fonts.ready; return [...document.fonts].some((f) => /Battambang/.test(f.family) && f.status === 'loaded'); }));
    await projector.waitForTimeout(1200);
    await shot('projector-khmer', projector);

    // ----- a video from the library behind the words, designed by Claude from a still of it -----
    await open('#theme-new');
    await set('#te-bg', 'video');
    result.notes.library = await page.locator('#te-library option').allInnerTexts();
    await page.locator('#te-file').setInputFiles(path.join(work, 'Clip A.mp4'));
    await page.waitForTimeout(800);
    const playable = await page.locator('#te-video').evaluate((v) => v.readyState >= 2);
    result.notes.mp4_playable_here = playable;  // Playwright's Chromium has no H.264; the app and Chrome do
    await page.locator('#te-file').setInputFiles(path.join(work, 'Clip.webm'));
    check('video_preview', await waitFor(async () => await page.locator('#te-video').evaluate((v) => v.readyState >= 2), 'preview'));
    await page.locator('#te-ask').fill('make the words clear on this');
    await page.locator('#te-ask-new').click();
    check('designs_for_own_video', await waitFor(async () => (await page.locator('.te-design').count()) === 3, 'designs', 15000));
    check('own_video_kept', (await page.locator('#te-bg').inputValue()) === 'video' && (await page.locator('#te-dim').inputValue()) === '50');
    await page.locator('#te-newname').fill('Our clip');
    await page.locator('#te-save').click();
    check('video_saved', await saved('Our clip'));
    const clip = await describe('Our clip');
    check('video_values', clip.background === 'video' && !clip.motion && clip.has_file && clip.dim === 50 || clip);
    const themes = (await api('/api/sunday-prep/themes')).themes;
    check('video_has_small_picture', !!themes.find((t) => t.name === 'Our clip' && t.poster && t.thumbnail));

    // ----- changing the theme in use, copying, deleting -----
    check('edit_opens', await open('#theme-edit'));
    check('edit_shows_moving', (await page.locator('#te-bg').inputValue()) === 'motion' && (await page.locator('#te-style option:checked').innerText()) === 'Designed by Claude');
    await set('#te-size', '72');
    const start = Date.now();
    await page.locator('#te-save').click();
    check('edit_saved', await saved('Dawn on the hill'));
    result.notes.edit_seconds = (Date.now() - start) / 1000;
    const again = await describe('Dawn on the hill');
    check('edit_keeps_video', again.size === 72 && again.file_name === dawn.file_name || again);
    await open('#theme-edit');
    await page.locator('#te-delete').click();
    await page.locator('#te-delete').click();
    check('in_use_not_deleted', await waitFor(async () => /in use/.test(await page.locator('#te-status').innerText()), 'in use'));
    await page.locator('#te-close').click();
    check('closes', await page.locator('#theme-editor').isHidden());
    await open('#theme-copy');
    await page.locator('#te-newname').fill('Dawn copy');
    await page.locator('#te-save').click();
    check('copy_saved', await saved('Dawn copy'));
    const copy = await describe('Dawn copy');
    check('copy_has_video', copy.has_file && !!copy.motion || copy);
    const gone = await page.evaluate(async () => (await fetch('/api/sunday-prep/theme-delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"name":"Dawn copy"}' })).status);
    check('deleted', gone === 200 && !(await api('/api/sunday-prep/themes')).themes.some((t) => t.name === 'Dawn copy'));

    // unsaved work isn't lost to one click
    await open('#theme-new');
    await page.locator('#te-newname').fill('Half done');
    await page.locator('#te-close').click();
    check('asks_before_losing', await page.locator('#theme-editor').isVisible());
    await page.locator('#te-close').click();
    check('then_closes', await page.locator('#theme-editor').isHidden());
  } catch (e) {
    result.error = String(e.stack || e);
    await shot('themes-error').catch(() => {});
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 1));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

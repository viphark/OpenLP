// Drives the Abundant Life Live screen in headless Chrome against a running OpenLP (see e2e_live.py).
// node e2e_live_browser.js <url> <result.json> <screenshot folder>
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [url, outFile, shotDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [], console_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => result.page_errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') result.console_errors.push(m.text()); });
  const api = (p) => page.evaluate(async (p) => (await fetch(p, { cache: 'no-store' })).json(), p);
  const liveSlide = async () => {
    const live = await api('/api/v2/controller/live-items');
    return { title: live.title, index: (live.slides || []).findIndex((s) => s.selected) };
  };
  const waitFor = async (fn, what, ms = 8000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e); }
      await page.waitForTimeout(150);
    }
    return what + ': ' + JSON.stringify(last);
  };

  try {
    await page.goto(url);
    check('flow_loaded', await waitFor(async () => (await page.locator('#flow .flow-item').count()) >= 8, 'flow items'));
    result.notes.flow = await page.locator('#flow').innerText();
    check('connected', await waitFor(async () => (await page.locator('#conn').innerText()) === 'Connected', 'conn'));
    const heads = await page.locator('#flow .flow-head').allInnerTexts();
    check('sections', ['PRE-SERVICE', 'WORSHIP', 'GIVING & COMMUNION', 'MESSAGE'].every((h) => heads.includes(h)) || heads);
    check('preroll_tiles', (await page.locator('#preroll-grid .tile').count()) === 4 || await page.locator('#preroll-grid .tile').count());

    // Click a song in the service flow
    await page.locator('#flow .flow-item', { hasText: 'Way Maker' }).click();
    check('song_live_in_openlp', await waitFor(async () => (await liveSlide()).title === 'Way Maker' || await liveSlide(), 'openlp live'));
    check('song_live_on_screen', await waitFor(async () => (await page.locator('#live-title').innerText()) === 'Way Maker', 'title'));
    check('flow_highlight', await waitFor(async () => (await page.locator('#flow .flow-item.live').innerText()).includes('Way Maker'), 'highlight'));
    check('strip', await waitFor(async () => (await page.locator('#strip .tile').count()) >= 4, 'strip'));
    check('section_label', (await page.locator('#live-section').innerText()) === 'WORSHIP' || await page.locator('#live-section').innerText());
    check('live_text', await waitFor(async () => (await page.locator('#live-text').innerText()).length > 5, 'live text'));
    check('projector_preview', await waitFor(async () => ((await page.locator('#proj-image').getAttribute('src')) || '').startsWith('data:image'), 'projector preview'));

    // NEXT button, arrow key, clicking a slide in the strip
    await page.locator('#next').click();
    check('next_button', await waitFor(async () => (await liveSlide()).index === 1, 'next'));
    check('next_on_screen', await waitFor(async () => (await page.locator('#live-pos').innerText()).includes('slide 2 of'), 'pos'));
    await page.keyboard.press('ArrowRight');
    check('arrow_key', await waitFor(async () => (await liveSlide()).index === 2, 'arrow'));
    await page.locator('#back').click();
    check('back_button', await waitFor(async () => (await liveSlide()).index === 1, 'back'));
    await page.locator('#strip .tile').nth(3).click();
    check('strip_click', await waitFor(async () => (await liveSlide()).index === 3, 'strip click'));
    check('up_next_text', ((await page.locator('#next-text').innerText()) + (await page.locator('#next-label').innerText())).length > 0);
    await page.screenshot({ path: path.join(shotDir, 'live-song.png') });

    // Blank to black and back
    await page.locator('.dbtn[data-display="blank"]').click();
    check('blank', await waitFor(async () => (await page.locator('.dbtn[data-display="blank"]').getAttribute('aria-pressed')) === 'true', 'blank'));
    check('blank_overlay', await page.locator('#live-overlay').isVisible());
    await page.screenshot({ path: path.join(shotDir, 'live-blank.png') });
    await page.locator('.dbtn[data-display="show"]').click();
    check('show', await waitFor(async () => (await page.locator('.dbtn[data-display="show"]').getAttribute('aria-pressed')) === 'true', 'show'));

    // Pre-roll: click the second announcement
    await page.locator('#preroll-grid .tile').nth(1).click();
    check('preroll_live', await waitFor(async () => { const l = await liveSlide(); return (l.title.includes('Announcements') && l.index === 1) || l; }, 'preroll'));
    check('preroll_marked', await waitFor(async () => (await page.locator('#preroll-grid .tile.live').count()) === 1, 'preroll mark'));
    await page.screenshot({ path: path.join(shotDir, 'live-preroll.png') });

    // Back to the song, then ⌘F quick find: add "Goodness" after it... it's already there, so use the library song
    await page.locator('#flow .flow-item', { hasText: 'Way Maker' }).click();
    await waitFor(async () => (await liveSlide()).title === 'Way Maker', 'back to song');
    const before = (await api('/api/sunday-prep/service')).map((i) => i.title);
    await page.keyboard.press('Meta+f');
    check('find_opens', await page.locator('#find').isVisible());
    await page.keyboard.type('goodness');
    check('find_results', await waitFor(async () => (await page.locator('#find-results .result').count()) >= 1, 'results'));
    result.notes.find_first = await page.locator('#find-results .result').first().innerText();
    await page.screenshot({ path: path.join(shotDir, 'live-find.png') });
    await page.keyboard.press('Enter');
    check('find_closes', !(await page.locator('#find').isVisible()));
    check('find_added_after_live', await waitFor(async () => {
      const after = (await api('/api/sunday-prep/service')).map((i) => i.title);
      const at = after.indexOf('Way Maker');
      return (after.length === before.length + 1 && after[at + 1] === 'Goodness Of God') || after;
    }, 'added'));

    // Library: songs listed; + adds after the live item
    check('library_songs', await waitFor(async () => (await page.locator('#lib-list .lib-row').count()) >= 2, 'library'));
    await page.locator('.tab[data-tab="media"]').click();
    check('library_media_tab', await waitFor(async () => (await page.locator('#lib-crumb').innerText()).includes('Media'), 'media tab'));
    await page.locator('.tab[data-tab="songs"]').click();

    // NEXT at the end of a song goes to the next item
    const slides = await page.locator('#strip .tile').count();
    await page.locator('#strip .tile').nth(slides - 1).click();
    await waitFor(async () => (await liveSlide()).index === slides - 1, 'last slide');
    check('next_label_names_item', await waitFor(async () => (await page.locator('#next').innerText()).startsWith('NEXT: '), 'next label'));
    await page.locator('#next').click();
    check('next_item', await waitFor(async () => (await liveSlide()).title === 'Goodness Of God' || await liveSlide(), 'next item'));
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(shotDir, 'live-final.png') });
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

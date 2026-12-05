// The Bible window (run by e2e_live.py after it installs two small test Bibles, "ESV" and "KJV"):
// versions, books by testament, typing a book or reference, reading a chapter, choosing verses, slide settings,
// and adding passages to the service.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, shotDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [] };
const check = (name, ok) => { result.checks[name] = ok === true ? true : (ok || false); };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => result.page_errors.push(String(e)));
  const api = (p) => page.evaluate(async (p) => (await fetch(p)).json(), p);
  const waitFor = async (fn, what, ms = 8000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { try { const v = await fn(); if (v === true) return true; } catch (e) { /* again */ } await page.waitForTimeout(150); }
    result.notes['timeout_' + what] = true;
    return false;
  };
  const text = async (sel) => (await page.locator(sel).first().innerText()).trim();
  try {
    await page.goto(base);
    await waitFor(async () => (await page.locator('#conn').getAttribute('class')).includes('ok'), 'connected');

    // ----- open from Libraries → Bible: versions, Old and New Testament books -----
    await page.locator('.tab[data-tab="bibles"]').click();
    check('window_opens_from_tab', await waitFor(async () => await page.locator('#bible').isVisible(), 'open'));
    const versions = await page.locator('#bible-version option').allInnerTexts();
    result.notes.versions = versions;
    check('versions_listed', versions.length === 2 && versions.includes('ESV') && versions.includes('KJV') || versions);
    check('testaments', await waitFor(async () => (await page.locator('.bb-testament h3').allTextContents()).join('|') === 'Old Testament|New Testament', 'testaments'));
    const old = await page.locator('.bb-testament').nth(0).locator('.bb-book').allInnerTexts();
    const nt = await page.locator('.bb-testament').nth(1).locator('.bb-book').allInnerTexts();
    check('books_sorted', JSON.stringify(old) === JSON.stringify(['Genesis', 'Psalms']) && JSON.stringify(nt) === JSON.stringify(['John', '2 Corinthians', '1 John', 'Revelation']) || [old, nt]);
    await page.screenshot({ path: path.join(shotDir, 'bible-books.png') });

    // ----- a book, its chapters, a chapter to read -----
    await page.locator('.bb-book', { hasText: 'Psalms' }).click();
    check('chapters_shown', await waitFor(async () => (await page.locator('.bb-ch').count()) === 23, 'chapters'));
    await page.locator('.bb-ch').nth(22).click();
    check('chapter_opens', await waitFor(async () => (await text('.bb-chapter-title')) === 'Psalms 23' && (await page.locator('.bb-verse').count()) === 6, 'psalm 23'));
    await page.keyboard.press('Escape');
    check('escape_back_to_chapters', await waitFor(async () => (await page.locator('.bb-ch').count()) === 23, 'back'));
    await page.keyboard.press('Escape');
    check('escape_back_to_books', await waitFor(async () => (await page.locator('.bb-testament').count()) === 2, 'books'));

    // ----- typing: "cor" finds the book, "john" finds John and 1 John with chapter buttons -----
    await page.fill('#bible-search', 'cor');
    check('type_book', await waitFor(async () => (await page.locator('.bb-match h3').allInnerTexts()).join('|') === '2 Corinthians', 'cor'));
    await page.fill('#bible-search', 'john');
    check('type_finds_all_johns', await waitFor(async () => (await page.locator('.bb-match h3').allInnerTexts()).join('|') === 'John|1 John', 'john'));
    await page.fill('#bible-search', 'jn 3:16');
    check('reference_offered', await waitFor(async () => (await text('.bb-go')).startsWith('Open John 3:16'), 'go'));
    await page.fill('#bible-search', 'John 3:16');
    await page.keyboard.press('Enter');
    check('reference_opens_with_verse_chosen', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 3'
      && JSON.stringify(await page.locator('.bb-verse.sel sup').allInnerTexts()) === '["16"]', 'john 3:16'));

    // ----- choose verses: shift-click for a range; slide settings change the count and preview -----
    await page.locator('.bb-verse[data-n="18"]').click({ modifiers: ['Shift'] });
    check('range_chosen', await waitFor(async () => (await text('#bible-ref')) === 'John 3:16–18 · ESV' && (await text('#bible-count')) === '3 verses → 3 slides', 'range'));
    await page.selectOption('#bible-per-slide', '2');
    check('two_per_slide', await waitFor(async () => (await text('#bible-count')) === '3 verses → 2 slides', 'per slide'));
    check('preview_shows_text', (await text('.bb-preview-text')).includes('John 3:16') && (await text('.bb-preview-text')).includes('3:17'));
    await page.locator('#bible-numbers').uncheck();
    check('numbers_off_in_preview', !(await text('.bb-preview-text')).includes('3:16 ') && (await page.locator('.bb-preview-text sup').count()) === 0);
    await page.locator('#bible-numbers').check();
    await page.screenshot({ path: path.join(shotDir, 'bible-read.png') });
    check('no_null_text', !(await page.locator('#bible').innerText()).includes('null'));

    const before = await api('/api/sunday-prep/service');
    await page.locator('#bible-next').click();
    let added = null;
    check('added_after_live', await waitFor(async () => {
      const now = await api('/api/sunday-prep/service');
      added = now.find((i) => !before.some((b) => b.id === i.id));
      return !!added && added.kind === 'bible' && added.title.includes('John 3:16-18');
    }, 'added'));
    result.notes.added = added;
    if (added) {
      const item = await api('/api/sunday-prep/item/' + added.id);
      result.notes.added_slides = item.slides.map((s) => s.text);
      check('two_verses_per_slide_in_openlp', item.slides.length === 2 && item.slides[0].text.includes('3:16') && item.slides[0].text.includes('3:17'));
    }
    check('selection_cleared_after_add', await waitFor(async () => (await page.locator('.bb-verse.sel').count()) === 0 && await page.locator('#bible-next').isDisabled(), 'cleared'));

    // ----- next chapter, a second version underneath, and Show now -----
    await page.locator('.bb-turn').nth(0).click();  // back to John 2
    check('previous_chapter', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 2', 'prev'));
    await page.keyboard.press('ArrowLeft');
    check('arrow_to_previous', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 1', 'arrow'));
    await page.locator('.bb-verse[data-n="1"]').click();
    await page.locator('.bb-verse[data-n="2"]').click();
    await page.selectOption('#bible-second', 'KJV');
    check('second_version_one_per_slide', await page.locator('#bible-per-slide').isDisabled() && (await text('#bible-count')) === '2 verses → 2 slides');
    await page.locator('#bible-now').click();
    check('show_now_live', await waitFor(async () => {
      const live = await api('/api/v2/controller/live-items');
      return /John 1:1-2/.test(live.title || '') && /KJV/.test(live.title || '') && (live.slides || []).length === 2 && (live.slides[0].text || '').includes('Verily');
    }, 'live'));
    check('window_closes_on_show_now', await waitFor(async () => !(await page.locator('#bible').isVisible()), 'closed'));

    // ----- the library keeps recent passages; one click reopens it with the verses chosen -----
    check('recent_passages', await waitFor(async () => (await page.locator('.bb-recent').allInnerTexts()).join('\n').includes('John 3:16–18 (ESV)'), 'recent'));
    await page.locator('.bb-recent', { hasText: 'John 3:16–18' }).click();
    check('recent_reopens', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 3' && (await page.locator('.bb-verse.sel').count()) === 3, 'reopen'));

    // ----- another version: the same chapter in KJV -----
    await page.selectOption('#bible-version', 'KJV');
    check('version_switch_keeps_place', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 3' && (await text('.bb-verse[data-n="1"]')).includes('Verily'), 'kjv'));
    await page.selectOption('#bible-version', 'ESV');
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    check('escape_closes', await waitFor(async () => !(await page.locator('#bible').isVisible()), 'esc close'));
    await page.keyboard.press(process.platform === 'darwin' ? 'Meta+b' : 'Control+b');
    check('shortcut_opens', await waitFor(async () => await page.locator('#bible').isVisible(), 'shortcut'));
    await page.keyboard.press('Escape');
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

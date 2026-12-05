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
    // short names in the list (the Khmer Standard Version shows as KSV), the full name when hovered
    check('versions_listed', JSON.stringify(versions) === JSON.stringify(['ESV', 'KJV', 'KSV']) || versions);
    check('version_full_name_on_hover', (await page.locator('#bible-version option', { hasText: 'KSV' }).getAttribute('title')) === 'Khmer Standard Version');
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
    const preview = (sel) => page.locator('#bible-preview ' + sel);
    await page.selectOption('#bible-per-slide', '1');
    await page.locator('.bb-verse[data-n="18"]').click({ modifiers: ['Shift'] });
    check('range_chosen', await waitFor(async () => (await text('#bible-ref')) === 'John 3:16–18 (ESV)' && (await text('#bible-count')) === '3 verses → 3 slides', 'range'));
    await page.selectOption('#bible-per-slide', '2');
    check('two_per_slide', await waitFor(async () => (await text('#bible-count')) === '3 verses → 2 slides' && (await page.locator('#bible-strip .bb-thumb').count()) === 2, 'per slide'));
    check('preview_shows_text', await waitFor(async () => (await preview('.al-en').innerText()).includes('John 3:16') && (await preview('.al-en').innerText()).includes('3:17'), 'preview'));
    check('preview_verse_numbers', (await preview('.al-n').count()) === 2);
    await page.locator('#bible-numbers').uncheck();
    check('numbers_off_in_preview', await waitFor(async () => (await preview('.al-n').count()) === 0, 'numbers off'));
    await page.locator('#bible-numbers').check();
    await page.selectOption('#bible-per-slide', '0');
    check('fit_to_screen_groups', await waitFor(async () => (await text('#bible-count')) === '3 verses → 1 slide', 'fit'));
    await page.selectOption('#bible-per-slide', '2');
    const fontOf = (sel) => page.locator(sel).first().evaluate((n) => getComputedStyle(n).fontFamily);
    check('english_in_inter', /Inter/.test(await fontOf('#bible-preview .al-en')));
    check('inter_loaded', await waitFor(() => page.evaluate(() => document.fonts.check('600 40px Inter')), 'inter'));
    await page.screenshot({ path: path.join(shotDir, 'bible-read.png') });
    check('no_null_text', !(await page.locator('#bible').innerText()).includes('null'));

    const before = await api('/api/sunday-prep/service');
    await page.locator('#bible-next').click();
    let added = null;
    check('added_after_live', await waitFor(async () => {
      const now = await api('/api/sunday-prep/service');
      added = now.find((i) => !before.some((b) => b.id === i.id));
      return !!added && added.kind === 'bible' && added.title === 'John 3:16–18 (ESV)';
    }, 'added'));
    result.notes.added = added;
    if (added) {
      const item = await api('/api/sunday-prep/item/' + added.id);
      result.notes.added_slides = item.slides.map((s) => s.text);
      check('two_verses_per_slide_in_openlp', item.slides.length === 2 && item.slides[0].text.includes('3:16') && item.slides[0].text.includes('3:17'));
      check('slides_in_bible_look', item.slides[0].html.includes('al-bible') && item.slides[0].html.includes('Inter'));
      check('uses_bible_theme', item.theme === 'Abundant Life Bible');
    }
    check('selection_cleared_after_add', await waitFor(async () => (await page.locator('.bb-verse.sel').count()) === 0 && await page.locator('#bible-next').isDisabled(), 'cleared'));

    // ----- English and Khmer side by side, the words edited, then Show now -----
    await page.locator('.bb-turn').nth(0).click();  // back to John 2
    check('previous_chapter', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 2', 'prev'));
    await page.keyboard.press('ArrowLeft');
    check('arrow_to_previous', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 1', 'arrow'));
    await page.locator('.bb-verse[data-n="1"]').click();
    await page.locator('.bb-verse[data-n="2"]').click();
    await page.selectOption('#bible-second', 'Khmer Standard Version');
    check('khmer_second_version', await waitFor(async () => (await preview('.al-km').count()) === 1 && (await text('#bible-ref')) === 'John 1:1–2 (ESV · KSV)', 'khmer'));
    check('khmer_font', /Kantumruy Pro/.test(await fontOf('#bible-preview .al-km')));
    check('khmer_numbers', (await preview('.al-km .al-n').first().innerText()).trim() === '១');
    await page.locator('#bible-layout button[data-layout="side"]').click();
    check('side_by_side_preview', await waitFor(async () => (await preview('.al-side').count()) === 1, 'side'));
    const boxes = await page.evaluate(() => ['.al-en', '.al-km'].map((s) => document.querySelector('#bible-preview ' + s).getBoundingClientRect()).map((r) => [Math.round(r.left), Math.round(r.top)]));
    check('side_by_side_columns', boxes[0][0] < boxes[1][0] && Math.abs(boxes[0][1] - boxes[1][1]) < 4 || boxes);
    await page.selectOption('#bible-order', 'km');
    check('khmer_first', await waitFor(async () => page.evaluate(() => document.querySelector('#bible-preview .al-side').firstElementChild.classList.contains('al-km')), 'order'));
    await page.selectOption('#bible-order', 'en');
    // edit the words of the slide
    await page.locator('#bible-edit-open').click();
    check('editor_opens', await waitFor(async () => await page.locator('#bible-edit').isVisible() && (await page.locator('.bp-slide').count()) === 1, 'editor'));
    const editor = page.locator('.bp-text[lang="en"]').first();
    await editor.click();
    await page.keyboard.press('End');
    await page.keyboard.press('Control+End');
    await page.keyboard.type(' Amen.');
    check('editor_keeps_numbers', (await page.locator('.bp-text[lang="en"] sup').count()) === 2);
    await page.locator('#bible-edit-done').click();
    check('edit_kept', await waitFor(async () => (await text('#bible-count')).includes('edited') && (await preview('.al-en').innerText()).includes('Amen.'), 'edited'));
    await page.screenshot({ path: path.join(shotDir, 'bible-side.png') });
    await page.locator('#bible-now').click();
    let liveId = null;
    check('show_now_live', await waitFor(async () => {
      const live = await api('/api/v2/controller/live-items');
      const html = (live.slides || [])[0] ? live.slides[0].html : '';
      liveId = live.id || null;
      return live.title === 'John 1:1–2 (ESV · KSV)' && live.slides.length === 1 && html.includes('al-side') && html.includes('Amen.') && html.includes('al-km');
    }, 'live'));
    check('window_closes_on_show_now', await waitFor(async () => !(await page.locator('#bible').isVisible()), 'closed'));
    check('live_screen_draws_bible', await waitFor(async () => (await page.locator('#live-text .al-km').count()) === 1 && (await page.locator('#live-text .al-en').innerText()).includes('Amen.'), 'live screen'));
    check('live_screen_not_capitals', await page.locator('#live-text .al-en').evaluate((n) => getComputedStyle(n).textTransform) === 'none');
    // the confidence monitor: the English and the Khmer each on their own line, no verse numbers
    const conf = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    conf.on('pageerror', (e) => result.page_errors.push('confidence: ' + String(e)));
    await conf.goto(new URL('confidence.html', page.url()).href);
    check('confidence_bible_lines', await waitFor(async () => {
      const lines = await conf.locator('#current .now .ln').allInnerTexts();
      result.notes.confidence_lines = lines;
      return lines.length === 2 && /AMEN\./i.test(lines[0]) && /ព្រះបន្ទូល/.test(lines[1]) && !/^1 /.test(lines[0]);
    }, 'confidence'));
    await conf.screenshot({ path: path.join(shotDir, 'bible-confidence.png') });
    await conf.close();
    check('confidence_box_in_live_screen', await waitFor(async () => (await page.locator('#conf-frame').getAttribute('src')) === 'confidence.html', 'conf frame'));
    check('back_next_plain', (await text('#next')) === 'NEXT' && (await text('#back')) === 'BACK');
    check('live_edit_button', await page.locator('#live-edit').isVisible());
    await page.screenshot({ path: path.join(shotDir, 'bible-live.png') });

    // ----- edit the passage that is on the projector: back to stacked -----
    await page.locator('#live-edit').click();
    check('item_editor_opens', await waitFor(async () => await page.locator('#bible-edit').isVisible() && (await page.locator('.bp-text').count()) === 2, 'item editor'));
    await page.locator('#bible-edit-note select').first().selectOption('stacked');
    await page.locator('#bible-edit-done').click();
    check('item_edited', await waitFor(async () => {
      const live = await api('/api/v2/controller/live-items');
      const html = (live.slides || [])[0] ? live.slides[0].html : '';
      return html.includes('al-stack') && html.includes('Amen.');
    }, 'item edited'));

    // ----- Look…: fonts, caps, size and a version's short name -----
    await page.keyboard.press(process.platform === 'darwin' ? 'Meta+b' : 'Control+b');
    await waitFor(async () => await page.locator('#bible').isVisible(), 'reopen');
    await page.locator('.bb-book', { hasText: 'John' }).first().click().catch(() => {});
    await page.fill('#bible-search', 'John 1:1');
    await page.keyboard.press('Enter');
    await waitFor(async () => await page.locator('#bible-look-open').isVisible(), 'look button');
    await page.locator('#bible-look-open').click();
    check('look_opens', await waitFor(async () => await page.locator('#bible-look').isVisible() && (await page.locator('#look-preview .al-bible').count()) === 1, 'look'));
    await page.selectOption('#look-controls [data-look="km_font"]', 'Hanuman');
    await page.locator('#look-controls [data-look="caps"]').check();
    await page.locator('#look-controls [data-look="size"]').fill('70');
    check('look_preview_follows', await waitFor(async () => /Hanuman/.test(await fontOf('#look-preview .al-km')) && await page.locator('#look-preview .al-en').evaluate((n) => getComputedStyle(n).textTransform) === 'uppercase', 'look preview'));
    await page.locator('#look-abbrs input[data-version="KJV"]').fill('AV');
    await page.screenshot({ path: path.join(shotDir, 'bible-look.png') });
    await page.locator('#look-save').click();
    check('look_saved', await waitFor(async () => {
      const look = await api('/api/sunday-prep/bible/look');
      return look.look.km_font === 'Hanuman' && look.look.caps === true && look.look.size === 70;
    }, 'look saved'));
    check('abbreviation_saved', await waitFor(async () => (await api('/api/sunday-prep/bible/versions')).versions.find((v) => v.name === 'KJV').abbr === 'AV', 'abbr'));
    check('live_item_redrawn', await waitFor(async () => {
      const live = await api('/api/v2/controller/live-items');
      const html = (live.slides || [])[0] ? live.slides[0].html : '';
      return html.includes('Hanuman') && html.includes('uppercase');
    }, 'redrawn'));
    result.notes.live_id = liveId;
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');

    // ----- the library keeps recent passages; one click reopens it with the verses chosen -----
    if (await page.locator('#bible').isVisible()) await page.locator('#bible-close').click();
    await page.locator('.tab[data-tab="bibles"]').click();
    if (await page.locator('#bible').isVisible()) await page.locator('#bible-close').click();
    check('recent_passages', await waitFor(async () => (await page.locator('.bb-recent').allInnerTexts()).join('\n').includes('John 3:16–18 (ESV)'), 'recent'));
    await page.locator('.bb-recent', { hasText: 'John 3:16–18' }).click();
    check('recent_reopens', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 3' && (await page.locator('.bb-verse.sel').count()) === 3, 'reopen'));

    // ----- another version: the same chapter in KJV -----
    await page.selectOption('#bible-version', 'KJV');
    check('version_switch_keeps_place', await waitFor(async () => (await text('.bb-chapter-title')) === 'John 3' && (await text('.bb-verse[data-n="1"]')).includes('Verily'), 'kjv'));
    check('kjv_short_name_used', await waitFor(async () => (await text('#bible-ref')).startsWith('John 3:16–18 (AV'), 'av'));
    result.notes.kjv_ref = await text('#bible-ref');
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

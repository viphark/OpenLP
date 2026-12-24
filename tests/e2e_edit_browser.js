// Changing everything from the Live screen: the service flow, songs and Bible passages (a phase of e2e_live.py,
// or by itself with E2E_ONLY=edit). A last argument, or E2E_PART (flow, songs, bible or mc), runs only that part.
const { chromium, devices } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, shotDir, only = process.env.E2E_PART] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [], console_errors: [] };
const check = (name, ok) => { result.checks[name] = ok === true ? true : ok === undefined || ok === false ? false : ok; };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  page.on('pageerror', (e) => result.page_errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') result.console_errors.push(m.text().slice(0, 200)); });
  const waitFor = async (fn, ms = 8000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) { try { last = await fn(); if (last) return true; } catch (e) { last = String(e); } await page.waitForTimeout(100); }
    return false;
  };
  const api = (p) => page.evaluate((p) => window.AbundantLife.api(p), p);
  const post = (p, body) => page.evaluate(([p, b]) => window.AbundantLife.post(p, b), [p, body]);
  const service = () => api('/api/sunday-prep/service');
  const titles = async () => (await service()).map((i) => i.title);
  const row = (text) => page.locator('#flow .flow-item', { hasText: text.replace(/^Sunday Prep: /, '') }).first();  // as the list shows it
  const head = (text) => page.locator('#flow .flow-head', { hasText: text }).first();
  const menu = async (text) => { await page.locator('#menu .menu-item', { hasText: text }).first().click(); };
  const shot = (name) => page.screenshot({ path: path.join(shotDir, 'edit-' + name + '.png') });
  // a drag with the mouse, by hand: flow.js uses pointer events
  const drag = async (from, to, place) => {
    const box = async (at) => { for (let i = 0; i < 20; i += 1) { const r = await at.boundingBox(); if (r) return r; await page.waitForTimeout(100); } return null; };  // the list may be drawing
    await page.waitForTimeout(400);
    const a = await box(from);
    const b = await box(to);
    await page.mouse.move(a.x + 60, a.y + a.height / 2);
    await page.mouse.down();
    await page.mouse.move(a.x + 70, a.y + a.height / 2 + 8, { steps: 3 });
    await page.mouse.move(b.x + 60, b.y + (place === 'after' ? b.height - 3 : 3), { steps: 6 });
    await page.mouse.up();
  };

  const parts = {
    async flow() {
      await page.setViewportSize({ width: 1440, height: 1500 });  // every row in sight, so that drags reach them
      await post('/api/sunday-prep/sections', { breaks: [] });
      const start = await titles();
      result.notes.start = start;
      const [a, b, c, d] = start;
      // duplicate titles would make the checks unclear
      check('flow_enough', start.length >= 5);
      // picking with Ctrl, and Shift for a range
      await row(b).locator('.go').click({ modifiers: ['Control'] });
      await row(d).locator('.go').click({ modifiers: ['Shift'] });
      check('pick_range', (await page.locator('.fb-count').innerText()) === '3 picked');
      await shot('picked');
      // dragging one of them moves all three, in order
      await drag(row(c), row(a), 'before');
      check('drag_several', await waitFor(async () => JSON.stringify((await titles()).slice(0, 4)) === JSON.stringify([b, c, d, a])) || await titles());
      check('drag_did_not_preview', !(await page.locator('#flow .flow-item.selected').count()));
      await page.keyboard.press('Escape');
      check('escape_unpicks', (await page.locator('#flow .flow-item.picked').count()) === 0);
      // undo and redo with the keys
      await page.keyboard.press('Control+z');
      check('undo_move', await waitFor(async () => JSON.stringify(await titles()) === JSON.stringify(start)) || await titles());
      await page.keyboard.press('Control+y');
      check('redo_move', await waitFor(async () => (await titles())[0] === b));
      await waitFor(async () => page.locator('.fb-undo').isEnabled());
      await page.locator('.fb-undo').click();
      check('undo_button', await waitFor(async () => JSON.stringify(await titles()) === JSON.stringify(start)));

      // a part without slides
      await page.locator('.fb', { hasText: '+ Part' }).click();
      await page.fill('#it-name', 'Opening prayer');
      await page.fill('#it-minutes', '4');
      await page.fill('#it-notes', 'Pastor leads');
      await page.click('#it-save');
      check('part_added', await waitFor(async () => (await service()).some((i) => i.kind === 'cue' && i.title === 'Opening prayer' && i.minutes === 4 && i.notes === 'Pastor leads')));
      check('part_row', await waitFor(async () => (await row('Opening prayer').innerText()).includes('4 min')));
      check('part_dialog_closed', await page.locator('#item-dialog').isHidden());
      // things go where the marker is
      await row(a).click({ button: 'right' });
      await menu('Add things after this');
      check('marker_shown', await page.locator('.add-here').isVisible());
      await page.locator('.fb', { hasText: '+ Part' }).click();
      await page.fill('#it-name', 'Greeting');
      await page.click('#it-save');
      check('added_at_marker', await waitFor(async () => (await titles())[1] === 'Greeting') || await titles());
      await page.locator('.add-here button').click();

      // rename, notes, minutes on any item
      await row(c).click({ button: 'right' });
      await shot('menu');
      await menu('Name, notes and words');
      await page.fill('#it-name', 'Song before the message');
      await page.fill('#it-minutes', '5');
      await page.click('#it-save');
      check('renamed', await waitFor(async () => (await service()).some((i) => i.title === 'Song before the message' && i.renamed && i.minutes === 5)));
      // duplicate, then remove with an undo in the message
      await row('Greeting').click({ button: 'right' });
      await menu('Duplicate');
      check('duplicated', await waitFor(async () => (await titles()).filter((t) => t === 'Greeting').length === 2));
      const before = await titles();
      await waitFor(async () => (await page.locator('#flow .flow-item').count()) === before.length);
      await row('Greeting').hover();
      await row('Greeting').locator('.del').click();
      await row('Greeting').locator('.del').click();
      check('removed', await waitFor(async () => (await titles()).length === before.length - 1));
      await page.locator('.toast-do').click();
      check('undo_in_message', await waitFor(async () => JSON.stringify(await titles()) === JSON.stringify(before)));

      // sections: name two, move one with its items, by the menu and by dragging the heading
      const now = await service();
      await post('/api/sunday-prep/sections', { breaks: [{ id: now[0].id, title: 'Gathering' }, { id: now[3].id, title: 'Worship' }, { id: now[5].id, title: 'Message' }] });
      await waitFor(async () => head('MESSAGE').isVisible() || head('Message').isVisible());
      const order = async () => (await service()).filter((i) => i.section_break).map((i) => i.section_break.title).join();
      await head('Worship').click({ button: 'right' });
      await shot('section-menu');
      await menu('Move section down');
      check('section_moved_menu', await waitFor(async () => (await order()) === 'Gathering,Message,Worship') || await order());
      await drag(head('Worship'), head('Gathering'), 'before');
      check('section_moved_drag', await waitFor(async () => (await order()) === 'Worship,Gathering,Message') || await order());
      check('section_items_along', JSON.stringify((await titles()).slice(0, 2)) === JSON.stringify(now.slice(3, 5).map((i) => i.title)));
      check('no_fold_after_drag', !(await page.locator('.flow-head.folded').count()));
      await head('Worship').click({ button: 'right' });
      await menu('Remove the section');
      check('section_removed', await waitFor(async () => (await order()) === 'Gathering,Message' && (await titles()).length === now.length - 2) || await order());
      await page.keyboard.press('Control+z');
      check('section_back', await waitFor(async () => (await order()) === 'Worship,Gathering,Message') || await order());
      await shot('flow');

      // copy from another service
      for (const name of ['Copy test A', 'Copy test B']) await post('/api/sunday-prep/service-file/save', { name, replace: true });
      await page.locator('.fb', { hasText: 'Copy from' }).click();
      if (await page.locator('#copy-dialog').isVisible({ timeout: 3000 }).catch(() => false) || await waitFor(() => page.locator('#copy-dialog').isVisible(), 3000)) {
        check('copy_lists', await waitFor(async () => (await page.locator('#cp-list input').count()) > 0));
        await page.locator('#cp-list input').first().check();
        await shot('copy');
        const count = (await titles()).length;
        await page.click('#cp-end');
        check('copied', await waitFor(async () => (await titles()).length === count + 1));
      } else check('copy_lists', await page.locator('#toast').innerText());

      // touch: a finger on the grip drags, on the row it doesn't
      const phone = await browser.newContext(Object.assign({}, devices['iPad (gen 7)']));
      const pad = await phone.newPage();
      pad.on('pageerror', (e) => result.page_errors.push('touch: ' + e));
      await pad.goto(base);
      await pad.waitForSelector('#flow .flow-item');
      const list = await titles();
      const cdp = await phone.newCDPSession(pad);
      const boxes = await pad.evaluate(() => [...document.querySelectorAll('#flow .flow-item')].slice(0, 2).map((r) => { const g = r.querySelector('.grip').getBoundingClientRect(); const b = r.getBoundingClientRect(); return { x: g.left + g.width / 2, y: g.top + g.height / 2, bottom: b.bottom }; }));
      const touch = (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
      await touch('touchStart', boxes[0].x, boxes[0].y);
      for (let i = 1; i <= 6; i += 1) await touch('touchMove', boxes[0].x, boxes[0].y + ((boxes[1].bottom - 2 - boxes[0].y) * i) / 6);
      await pad.screenshot({ path: path.join(shotDir, 'edit-touch.png') });
      await touch('touchEnd');
      check('touch_drag', await waitFor(async () => { const t = await titles(); return t[0] === list[1] && t[1] === list[0]; }) || await titles());
      await phone.close();
      while ((await api('/api/sunday-prep/flow')).history.undo) await post('/api/sunday-prep/flow', { action: 'undo' });
    },

    async songs() {
      await page.click('#lib-new');
      await page.click('#se-paste-open');
      await page.fill('#se-paste-text', 'River Song\n\nVerse 1\nRiver of life\nFlow over me\n\nChorus\nSing hallelujah\nSing it again\n\nVerse 2\nMercy and peace\nCarry me home\n\nChorus');
      await page.click('#se-paste-go');
      check('paste_cut', await waitFor(async () => (await page.locator('.se-section').count()) === 3 && (await page.inputValue('#se-order')) === 'v1 c1 v2 c1') || await page.inputValue('#se-order'));
      check('paste_title', (await page.inputValue('#se-name')) === 'River Song' || await page.inputValue('#se-name'));
      await page.fill('#se-name', 'River Song ' + Date.now() % 100000);
      const name = await page.inputValue('#se-name');
      // the order follows a new name, and a section that is removed
      await page.locator('.se-section').nth(1).locator('select').selectOption('b');
      check('order_renamed', (await page.inputValue('#se-order')) === 'v1 b1 v2 b1' || await page.inputValue('#se-order'));
      await page.locator('.se-section').nth(1).locator('select').selectOption('c');
      await page.locator('.se-section').nth(2).locator('.se-tool', { hasText: 'Remove' }).click();
      check('order_removed', (await page.inputValue('#se-order')) === 'v1 c1 c1' || await page.inputValue('#se-order'));
      await page.locator('#se-status button', { hasText: 'Put it back' }).click();
      check('section_put_back', (await page.locator('.se-section').count()) === 3 && (await page.inputValue('#se-order')) === 'v1 c1 v2 c1');
      // a slide break where the cursor is, and words in bold
      const verse = page.locator('.se-section').nth(0).locator('textarea');
      await verse.evaluate((n) => { n.focus(); n.setSelectionRange(14, 14); });
      await page.locator('.se-section').nth(0).locator('.se-tool', { hasText: 'Slide break' }).click();
      check('break_put', (await verse.inputValue()) === 'River of life\n--- new slide ---\nFlow over me' || await verse.inputValue());
      await verse.evaluate((n) => n.setSelectionRange(0, 5));
      await page.locator('.se-section').nth(0).locator('.se-st').click();
      check('bold_put', (await verse.inputValue()).startsWith('{st}River{/st} of life') || await verse.inputValue());
      await page.locator('.se-chip').nth(3).focus();
      await page.keyboard.press('ArrowLeft');
      check('order_arrow', (await page.inputValue('#se-order')) === 'v1 c1 c1 v2');
      await page.keyboard.press('ArrowRight');
      check('slides_shown', await waitFor(async () => (await page.locator('.se-slide').count()) === 5) || await page.locator('#se-preview').innerText());
      await shot('song');
      // Escape asks before losing it
      await page.keyboard.press('Escape');
      check('asks_before_closing', await page.locator('#song-editor .leave-bar').isVisible() && await page.locator('#song-editor').isVisible());
      await shot('song-leave');
      await page.locator('.leave-bar button', { hasText: 'Keep editing' }).click();
      await page.click('#se-save-add');
      check('song_added', await waitFor(async () => (await titles()).includes(name)) || await page.locator('#se-status').innerText());
      check('song_closed', await waitFor(() => page.locator('#song-editor').isHidden()));
      const item = (await service()).find((i) => i.title === name);
      const words = async () => JSON.stringify((await api('/api/sunday-prep/item/' + (await service()).find((i) => i.title === name).id)).slides.map((s) => s.text));
      check('break_in_service', item && item.slides === 5 || (item && item.slides));

      // the same title again is asked about
      await page.click('#lib-new');
      await page.fill('#se-name', name);
      await page.locator('.se-section textarea').first().fill('Other words');
      await page.click('#se-save');
      check('same_title_asked', await waitFor(async () => (await page.locator('#se-status').innerText()).includes('already a song')));
      await page.click('#se-close');
      await page.locator('.leave-bar button', { hasText: 'Close without saving' }).click();
      check('closed_without_saving', await page.locator('#song-editor').isHidden());

      // words for this service only, then the library's again
      await row(name).click({ button: 'right' });
      await menu('Change the words for this service only');
      await waitFor(async () => (await page.locator('.se-section').count()) === 3);
      check('here_scope', await page.locator('input[name="se-scope"][value="here"]').isChecked() && await page.locator('#se-details').isHidden());
      await page.locator('.se-section textarea').nth(1).fill('Only this Sunday');
      await shot('song-here');
      await page.click('#se-save');
      check('here_saved', await waitFor(async () => (await words()).includes('Only this Sunday')) || await words());
      check('here_marked', await waitFor(async () => (await row(name).innerText()).includes('own words')));
      check('library_untouched', (await api('/api/sunday-prep/song-edit/' + item.edit_id)).sections[1].text.includes('hallelujah'));
      await row(name).click({ button: 'right' });
      await menu('own words');
      await page.locator('#se-library-words').click();
      check('library_words_back', await waitFor(async () => (await words()).includes('hallelujah')) || await words());

      // an edit in the library reaches the service; the version before it can be brought back
      await row(name).click({ button: 'right' });
      await menu('Edit song…');
      await waitFor(async () => (await page.locator('.se-section').count()) === 3);
      await page.waitForTimeout(200);
      await page.locator('.se-section textarea').nth(2).fill('Mercy and joy');
      await page.click('#se-save');
      check('library_edit', await waitFor(async () => (await words()).includes('Mercy and joy')) || await words());
      await row(name).click({ button: 'right' });
      await menu('Edit song…');
      await waitFor(async () => (await page.locator('.se-section').count()) === 3 && !(await page.locator('#se-status').innerText()));
      await page.click('#se-more');
      await menu('Earlier versions');
      await waitFor(async () => (await page.locator('#menu .menu-item .note').count()) >= 1);
      await page.locator('#menu .menu-item').first().click();
      check('version_loaded', await waitFor(async () => (await page.locator('.se-section textarea').nth(2).inputValue()).includes('peace')));
      await page.click('#se-save');
      await waitFor(() => page.locator('#song-editor').isHidden());
      // delete and undo
      await row(name).click({ button: 'right' });
      await menu('Edit song…');
      await waitFor(async () => (await page.locator('.se-section').count()) === 3 && !(await page.locator('#se-status').innerText()));
      await page.click('#se-more');
      await menu('Delete this song');
      await page.waitForTimeout(100);
      await menu('Delete the song');
      const inLibrary = async () => (await api('/api/sunday-prep/songs')).songs.some((s) => s.title === name);
      check('song_deleted', await waitFor(async () => !(await inLibrary())));
      await page.locator('.toast-do').click();
      check('song_restored', await waitFor(inLibrary));

      // custom slides: made, then changed
      await page.click('#custom-open');
      await page.fill('#cs-name', 'Welcome card');
      await page.fill('#cs-text', 'Welcome\n\nWe are glad you are here');
      await page.click('#cs-next');
      check('custom_added', await waitFor(async () => (await titles()).includes('Welcome card')));
      await row('Welcome card').click({ button: 'right' });
      await menu('Edit slides');
      check('custom_loaded', await waitFor(async () => (await page.inputValue('#cs-text')) === 'Welcome\n\nWe are glad you are here'));
      await page.fill('#cs-text', 'Welcome\n\nWe are glad you are here\n\nPlease stay for lunch');
      await page.click('#cs-next');
      check('custom_changed', await waitFor(async () => (await service()).find((i) => i.title === 'Welcome card').slides === 3));
    },

    async bible() {
      const text = async (sel) => (await page.locator(sel).first().innerText()).trim();
      const count = (n) => waitFor(async () => (await text('#bible-count')).startsWith(n));
      const added = async (before) => { let item; await waitFor(async () => { item = (await service()).find((i) => !before.some((b) => b.id === i.id)); return item; }); return item; };
      await page.evaluate(() => { localStorage.removeItem('al-bible-options'); localStorage.removeItem('al-bible-version'); });
      await page.reload();
      await page.waitForSelector('#flow .flow-item');
      const versions = (await api('/api/sunday-prep/bible/versions')).versions.map((v) => v.name);
      check('three_bibles', versions.length >= 3 || versions);
      await page.keyboard.press('Control+b');
      await page.selectOption('#bible-version', 'ESV').catch(() => {});
      // a typed reference with several parts
      await page.fill('#bible-search', 'John 1:1-2; Psalm 23:1');
      await page.keyboard.press('Enter');
      check('typed_parts', await waitFor(async () => (await text('#bible-ref')) === 'John 1:1–2; Psalms 23:1 (ESV)') || await text('#bible-ref'));
      check('parts_shown', (await page.locator('.bb-part').count()) === 2);
      await page.locator('.bb-part button[aria-label^="Take out Psalms"]').click();
      check('part_taken_out', await waitFor(async () => (await text('#bible-ref')) === 'John 1:1–2 (ESV)'));
      // add from another chapter by clicking
      await page.click('#bible-keep');
      await page.locator('.bb-ch').nth(1).click();
      await page.waitForSelector('.bb-chapter-title');
      await waitFor(async () => (await text('.bb-chapter-title')) === 'John 2');
      await page.locator('.bb-verse[data-n="1"]').click();
      check('kept_across_chapters', await waitFor(async () => (await text('#bible-ref')) === 'John 1:1–2; 2:1 (ESV)') || await text('#bible-ref'));
      // three versions, each verse on a line of its own, the operator's own reference
      await page.selectOption('#bible-second', 'Khmer Standard Version');
      await page.selectOption('#bible-third', 'KJV');
      check('three_versions', await waitFor(async () => (await page.locator('#bible-preview .al-en').count()) === 2 && (await page.locator('#bible-preview .al-km').count()) === 1) || await text('#bible-ref'));
      await page.selectOption('#bible-third', '');
      await page.selectOption('#bible-per-slide', '2');
      await page.locator('#bible-lines').check();
      check('verse_lines', await waitFor(async () => (await page.locator('#bible-preview .al-en br').count()) === 1));
      await page.fill('#bible-ref-text', 'Reading: John 1 and 2');
      await shot('bible');
      // the slide editor: split at the cursor, bold, a line break, an empty slide, undo
      await count('3 verses → 2 slides');
      await page.click('#bible-edit-open');
      await waitFor(async () => (await page.locator('.bp-slide').count()) === 2);
      await page.locator('.bp-text[lang="en"]').first().evaluate((n) => { const at = n.querySelectorAll('sup')[1]; n.focus(); const r = document.createRange(); r.setStartBefore(at); r.collapse(true); const s = getSelection(); s.removeAllRanges(); s.addRange(r); });
      await page.click('#bible-edit-split');
      check('split_both_languages', await waitFor(async () => (await page.locator('.bp-slide').count()) === 3 && (await page.locator('.bp-slide').nth(1).locator('.bp-text sup').count()) === 2) || await text('#bible-edit-list'));
      await page.locator('.bp-text[lang="en"]').first().evaluate((n) => { n.focus(); const t = [...n.childNodes].find((c) => c.nodeType === 3 && c.nodeValue.trim().length > 6); const r = document.createRange(); const from = t.nodeValue.search(/\S/); r.setStart(t, from); r.setEnd(t, from + 4); const s = getSelection(); s.removeAllRanges(); s.addRange(r); });
      await page.locator('[data-format="b"]').click();
      await page.locator('[data-format="hl"]').click();
      check('formats_in_picture', await waitFor(async () => (await page.locator('.bp-thumb').first().locator('strong').count()) === 1 && (await page.locator('.bp-thumb').first().locator('.al-hl').count()) === 1) || await page.locator('.bp-text').first().innerHTML());
      await page.click('#bible-edit-add');
      check('empty_slide', (await page.locator('.bp-slide').count()) === 4);
      await page.click('#bible-edit-undo');
      check('editor_undo', (await page.locator('.bp-slide').count()) === 3);
      await shot('bible-edit');
      await page.keyboard.press('Escape');
      check('editor_asks', await page.locator('#bible-edit .leave-bar').isVisible());
      await page.locator('#bible-edit .leave-bar button', { hasText: 'Save' }).last().click();
      check('editor_kept', await waitFor(async () => (await text('#bible-count')).includes('3 slides · edited')) || await text('#bible-count'));
      let before = await service();
      await page.click('#bible-next');
      const item = await added(before);
      check('passage_added', item && item.title === 'John 1:1–2; 2:1 (ESV · KSV)' || (item && item.title));
      const got = await api('/api/sunday-prep/item/' + item.id);
      check('passage_slides', got.slides.length === 3 && got.slides[0].html.includes('<strong') && got.slides[0].html.includes('al-hl') || got.slides[0].html);
      result.notes.slide = got.slides[0].html;
      check('own_reference', got.data.sunday_prep_bible.reference === 'Reading: John 1 and 2' || got.data.sunday_prep_bible.reference);

      // words
      await page.fill('#bible-search', '"John 3:16"');
      check('words_found', await waitFor(async () => (await page.locator('.bb-hit').count()) >= 1 && (await page.locator('.bb-hit mark').count()) >= 1) || await text('#bible-body'));
      await shot('bible-words');
      await page.locator('.bb-hit').first().click();
      check('word_opens_verse', await waitFor(async () => (await page.locator('.bb-verse.sel').count()) === 1));

      // a look of its own for some passages
      await page.click('#bible-look-open');
      await page.selectOption('#look-controls [data-look="background"]', 'color');
      await page.locator('#look-controls [data-look="bg_color"]').fill('#203050');
      await page.selectOption('#look-controls [data-look="ref_place"]', 'above');
      await page.selectOption('#look-controls [data-look="align"]', 'left');
      await page.click('#look-save-as');
      await page.fill('#menu .menu-input', 'Psalm reading');
      await page.locator('#menu button[type="submit"]').click();
      check('look_saved', await waitFor(async () => (await page.inputValue('#look-name')) === 'Psalm reading') || await page.inputValue('#look-name'));
      await shot('bible-look');
      await page.click('#look-cancel');
      check('look_no_question', await waitFor(() => page.locator('#bible-look').isHidden()));
      await page.selectOption('#bible-look-pick', 'Psalm reading');
      await page.selectOption('#bible-reference', 'slide');
      check('look_in_preview', await waitFor(async () => (await page.locator('#bible-preview .al-frame').evaluate((n) => n.style.background)).includes('32, 48, 80')));
      before = await service();
      await page.click('#bible-next');
      const psalm = await added(before);
      const look = await api('/api/sunday-prep/item/' + psalm.id);
      check('look_on_item', look.theme === 'Abundant Life Bible - Psalm reading' && look.data.sunday_prep_bible.look_name === 'Psalm reading' || look.theme);
      check('reference_above', look.slides[0].html.indexOf('al-ref') < look.slides[0].html.indexOf('al-en'));
      const other = await api('/api/sunday-prep/item/' + item.id);
      check('others_keep_look', other.theme === 'Abundant Life Bible');
      await page.click('#bible-close');

      // other verses for a passage in the service: same place, name and notes
      await post('/api/sunday-prep/flow', { action: 'change', id: psalm.id, fields: { notes: 'Read by two people', minutes: 3 } });
      await waitFor(async () => (await row(psalm.title).innerText()).includes('3 min'));
      const at = (await service()).findIndex((i) => i.id === psalm.id);
      await row(psalm.title).click({ button: 'right' });
      await menu('Change verses or version');
      check('repick_opens', await waitFor(async () => await page.locator('#bible-replacing').isVisible() && (await page.locator('.bb-verse.sel').count()) === 1));
      await page.locator('.bb-verse[data-n="17"]').click();
      await page.selectOption('#bible-version', 'KJV');
      await waitFor(async () => (await text('#bible-ref')).includes('KJV'));
      await shot('bible-repick');
      await page.click('#bible-next');
      check('repicked', await waitFor(async () => { const i = (await service())[at]; return i.id === psalm.id && i.title.startsWith('John 3:16–17 (KJV') && i.notes === 'Read by two people' && i.minutes === 3; }) || (await service())[at]);
      check('window_closed', await waitFor(() => page.locator('#bible').isHidden()));
      // changing one passage leaves the usual settings alone, and a new name doesn't stop the reference following the verses
      check('usual_version_kept', (await page.evaluate(() => localStorage.getItem('al-bible-version'))) === 'ESV');
      check('reference_follows', (await api('/api/sunday-prep/item/' + psalm.id)).data.sunday_prep_bible.reference.startsWith('John 3:16–17 (KJV'));
      // on the projector: the look's colour, and the words
      await post('/api/sunday-prep/go', { id: psalm.id, slide: 0 });
      check('live_in_its_look', await waitFor(async () => (await page.locator('#live-text .al-frame').evaluate((n) => n.style.background)).includes('32, 48, 80')));
      await shot('bible-live');
      // Quick Find adds a typed reference in the version used last
      await page.keyboard.press('Control+f');
      await page.fill('#find-input', 'Genesis 1:1-2');
      check('find_reference', await waitFor(async () => (await page.locator('#find-results').innerText()).includes('Genesis 1:1–2')) || await page.locator('#find').innerText());
      before = await service();
      await page.keyboard.press('Enter');
      const found = await added(before);
      check('find_added', !!found && found.kind === 'bible' && found.our_bible && found.title.startsWith('Genesis 1:1–2'));
      // a picture from OpenLP's Images behind the words
      await page.evaluate(async () => {
        const c = document.createElement('canvas'); c.width = 960; c.height = 540;
        const x = c.getContext('2d'); const g = x.createLinearGradient(0, 0, 960, 540); g.addColorStop(0, '#0B3D2E'); g.addColorStop(1, '#5A189A'); x.fillStyle = g; x.fillRect(0, 0, 960, 540);
        const form = new FormData(); form.append('plugin', 'images'); form.append('file', await new Promise((r) => c.toBlob(r, 'image/png')), 'Hills.png');
        await fetch('/api/sunday-prep/library/upload', { method: 'POST', body: form });
      });
      const look0 = await api('/api/sunday-prep/bible/look');
      if (look0.pictures.length) {
        const saved = look0.saved.find((l) => l.name === 'Psalm reading');
        await post('/api/sunday-prep/bible/looks', { name: 'Psalm reading', look: { ...saved.look, background: 'image', bg_image: look0.pictures[0].id } });
        await page.reload();
        check('picture_behind_words', await waitFor(async () => (await page.locator('#live-text .al-frame').evaluate((n) => n.style.background)).includes('library-picture')));
        await shot('bible-picture');
      }
      check('pictures_listed', look0.pictures.length > 0);
      // a saved look can go away again
      await post('/api/sunday-prep/bible/looks', { name: 'Psalm reading', delete: true });
      check('look_deleted', (await api('/api/sunday-prep/item/' + psalm.id)).theme === 'Abundant Life Bible');
    },

    // the MC screen (the order of service and the words to say), and speaker notes on the stage screen
    async mc() {
      await page.setViewportSize({ width: 1440, height: 1500 });
      const fillPoints = async (points) => {
        for (const [i, [topic, words]] of points.entries()) {
          if (i) await page.click('#it-add-point');
          await page.locator('.pt-topic').nth(i).fill(topic);
          await page.locator('.pt-words').nth(i).fill(words);
        }
      };
      const addPart = async (name, minutes, words, notes) => {
        await page.locator('.fb', { hasText: '+ Part' }).click();
        await page.fill('#it-name', name);
        await page.fill('#it-minutes', String(minutes));
        await fillPoints(words);
        await page.fill('#it-notes', notes || '');
        await page.click('#it-save');
        await waitFor(async () => (await service()).some((i) => i.title === name));
      };
      const pray = 'Let us pray together before the first song.';
      const greet = 'Good morning, and welcome to church!\nសូមស្វាគមន៍មកកាន់ព្រះវិហារ!';
      const visitors = 'If this is your first time with us, please say hello at the welcome desk after the service.';
      const welcome = '# Good morning\n' + greet + '\n\n# First-time visitors\n' + visitors + '\n\n#\n' + pray;
      const giving = Array.from({ length: 30 }, (_, i) => 'Line ' + (i + 1) + ': thank you for giving today, whether you give here in the room or online during the week.').join('\n');
      const item = async (title) => (await service()).find((i) => i.title === title);
      const go = async (id, slide) => post('/api/sunday-prep/go', { id, slide: slide || 0 });
      const song = (await service()).find((i) => i.kind === 'song');
      const pictures = (await service()).find((i) => i.kind === 'images');
      check('mc_has_song_and_pictures', !!song && !!pictures);
      await addPart('MC welcome', 3, [['Good morning', greet], ['First-time visitors', visitors], ['', pray]], 'Handheld mic');
      await addPart('MC offering', 4, [['', giving]]);
      const w = await item('MC welcome');
      const g = await item('MC offering');
      check('mc_words_saved', (w.speaker === welcome && w.notes === 'Handheld mic' && g.speaker === giving) || [w.speaker, g.speaker]);
      check('mc_words_mark', await row('MC welcome').locator('.say-mark').isVisible());
      for (const id of [song.id, w.id, pictures.id, g.id]) await post('/api/sunday-prep/flow', { action: 'move', ids: [id], before: null });
      check('mc_order_set', await waitFor(async () => JSON.stringify((await service()).slice(-4).map((i) => i.id)) === JSON.stringify([song.id, w.id, pictures.id, g.id])));
      await post('/api/sunday-prep/sections', { breaks: [{ id: w.id, title: 'Welcome', time: '10:20 AM', who: 'Sample MC' }] });

      const open = async (name, size) => {
        const p = await ctx.newPage();
        p.on('pageerror', (e) => result.page_errors.push(name + ': ' + String(e)));
        await p.setViewportSize(size || { width: 1920, height: 1080 });
        await p.goto(new URL(name, page.url()).href);
        return p;
      };
      const mc = await open('mc.html');
      const stage = await open('confidence.html');
      const text = (p, at) => p.locator(at).innerText();
      const inside = (p, at) => p.evaluate((at) => { const b = document.querySelector(at); const i = b.firstElementChild; return i.scrollHeight <= b.clientHeight + 1; }, at);

      await go(song.id);
      check('mc_next_part', await waitFor(async () => (await text(mc, '#state')).startsWith('Your next part') && (await text(mc, '#part')) === 'MC welcome' && (await text(mc, '#words')).includes('welcome desk') && await mc.locator('.order').isVisible()) || await text(mc, '.main'));
      check('mc_next_part_topics', (await mc.locator('#words .topic').allInnerTexts()).join('|') === 'Good morning|First-time visitors' && !(await text(mc, '#words')).includes('#'));
      check('mc_who', (await text(mc, '#state')).includes('Sample MC'));
      check('stage_song_has_no_notes', await stage.locator('#notes').isHidden());
      await mc.screenshot({ path: path.join(shotDir, 'mc-next.png') });

      await go(w.id);
      check('mc_now', await waitFor(async () => (await text(mc, '#topicsOf')) === 'MC welcome' && (await text(mc, '#topicsWho')) === 'Sample MC' && (await text(mc, '#words')).includes('សូមស្វាគមន៍')) || await text(mc, '.main'));
      check('mc_now_row', (await text(mc, '.topic-row.now .t')) === 'Good morning' && await mc.locator('.order').isHidden());
      check('mc_topics', (await mc.locator('.topic-row .t').allInnerTexts()).join('|') === 'Good morning|First-time visitors|' + pray);
      check('mc_one_point_only', !(await text(mc, '#words')).includes('welcome desk'));
      check('mc_then', (await text(mc, '#next')).startsWith('Then:'));
      check('mc_time_left', await waitFor(async () => /^2:5\d left$/.test(await text(mc, '#left'))) || await text(mc, '#left'));
      check('mc_team_notes_stay_out', !(await text(mc, 'body')).includes('Handheld mic'));
      check('mc_words_fit', await inside(mc, '#words'));
      check('stage_notes', await waitFor(async () => (await text(stage, '#notesWords')).includes('welcome desk')));
      check('stage_notes_fit', await inside(stage, '#notesWords'));
      await mc.screenshot({ path: path.join(shotDir, 'mc-now.png') });
      // point by point: with a clicker, from ALLive, and with a tap on a topic
      const at = async (n, words) => waitFor(async () => (await mc.locator('.topic-row.now .n').innerText()) === String(n) && (await text(mc, '#words')).includes(words));
      await page.locator('#conf-mc').click();
      check('point_pager', await waitFor(async () => (await page.locator('#conf-page').innerText()) === 'Point 1 of 3' && await page.locator('#conf-back').isDisabled()) || await page.locator('#conf-pages').innerText());
      await mc.keyboard.press('PageDown');
      check('point_clicker', await at(2, 'welcome desk') && (await mc.locator('.topic-row.done').allInnerTexts()).join('').includes('✓'));
      await mc.screenshot({ path: path.join(shotDir, 'mc-point-2.png') });
      check('point_in_allive', await waitFor(async () => (await page.locator('#conf-page').innerText()) === 'Point 2 of 3'));
      await page.locator('#conf-more').click();
      check('point_from_allive', await at(3, 'Let us pray') && await waitFor(async () => page.locator('#conf-more').isDisabled()));
      await mc.keyboard.press('PageDown');
      await mc.waitForTimeout(900);
      check('point_last_stops', await at(3, 'Let us pray'));
      await mc.locator('.topic-row').nth(1).click();
      check('point_tap', await at(2, 'welcome desk'));
      await mc.waitForTimeout(5000);
      check('point_stays', await at(2, 'welcome desk'));
      // gone through again (after a rehearsal): from the first point
      await go(song.id);
      await mc.locator('.order').waitFor();
      await go(w.id);
      check('point_starts_again', await at(1, 'សូមស្វាគមន៍'));
      await stage.screenshot({ path: path.join(shotDir, 'stage-part.png') });

      // long words: pages, turned from ALLive on every copy of the screen
      await go(g.id);
      check('mc_pages', await waitFor(async () => (await text(mc, '#pages')).startsWith('Page 1 of ')) || await text(mc, '#pages'));
      const seen = async () => mc.evaluate(() => { const b = document.getElementById('words').getBoundingClientRect(); return [...document.querySelectorAll('#words p')].filter((p) => [...p.getClientRects()].some((r) => r.left >= b.left - 2 && r.left < b.right && r.top >= b.top - 2 && r.bottom <= b.bottom + 2)).map((p) => Number(/^Line (\d+)/.exec(p.textContent)[1])); });
      const all = new Set(await seen());
      const total = Number(/of (\d+)/.exec(await text(mc, '#pages'))[1]);
      check('live_pager', await waitFor(async () => (await page.locator('#conf-page').innerText()) === 'Words 1 of ' + total) || await page.locator('#conf-pages').innerText());
      for (let n = 2; n <= total; n += 1) {
        await page.locator('#conf-more').click();
        check('mc_page_' + n, await waitFor(async () => (await text(mc, '#pages')).startsWith('Page ' + n + ' of ')) || await text(mc, '#pages'));
        (await seen()).forEach((line) => all.add(line));
      }
      check('mc_every_line_shown', all.size === 30 || [...all]);
      check('mc_last_page_stops', await page.locator('#conf-more').isDisabled());
      await page.locator('#outputs').screenshot({ path: path.join(shotDir, 'mc-pager.png') });
      await mc.keyboard.press('PageUp');
      check('mc_clicker', await waitFor(async () => (await page.locator('#conf-page').innerText()) === 'Words ' + (total - 1) + ' of ' + total));
      await page.waitForTimeout(5000);
      check('mc_page_stays', (await text(mc, '#pages')).startsWith('Page ' + (total - 1) + ' of '));

      // pictures with words: beside each other on the stage screen, until the switch is off
      await post('/api/sunday-prep/flow', { action: 'change', id: pictures.id, fields: { speaker: 'Youth camp: sign up by Friday.' } });
      await go(pictures.id);
      check('stage_beside', await waitFor(async () => (await text(stage, '#notesWords')).includes('Youth camp') && await stage.locator('#currentBox').isVisible()));
      await stage.waitForTimeout(800);
      check('stage_not_overlapping', await stage.evaluate(() => document.getElementById('currentBox').getBoundingClientRect().right <= document.getElementById('notes').getBoundingClientRect().left));
      await stage.screenshot({ path: path.join(shotDir, 'stage-beside.png') });
      await post('/api/sunday-prep/settings', { name: 'stage_notes', value: false });
      check('stage_switch_off', await waitFor(async () => stage.locator('#notes').isHidden()));
      check('mc_not_switched_off', (await text(mc, '#words')).includes('Youth camp'));
      await post('/api/sunday-prep/settings', { name: 'stage_notes', value: true });

      // a PDF sermon with speaker notes
      const sermon = (await service()).find((i) => i.kind === 'presentation');
      await post('/api/sunday-prep/flow', { action: 'change', id: sermon.id, fields: { speaker: 'Start with the lighthouse story.' } });
      await go(sermon.id);
      check('stage_sermon_notes', await waitFor(async () => (await text(stage, '#notesWords')).includes('lighthouse') && await stage.locator('#currentBox').isVisible()) || (await api('/api/sunday-prep/speaker')).live);
      check('mc_sermon_words', await waitFor(async () => (await text(mc, '#topicsOf')).includes('Hope') && (await text(mc, '#words')).includes('lighthouse')) || await text(mc, '.main'));
      await post('/api/sunday-prep/flow', { action: 'change', id: sermon.id, fields: { speaker: 'Changed while live.' } });
      check('words_change_while_live', await waitFor(async () => (await text(stage, '#notesWords')).includes('Changed while live') && (await text(mc, '#words')).includes('Changed while live')));
      await go(pictures.id);

      // held upright on an iPad
      const ipad = await open('mc.html', { width: 820, height: 1180 });
      check('mc_upright', await waitFor(async () => (await text(ipad, '#words')).includes('Youth camp') && await ipad.locator('.topics').isVisible()));
      await ipad.screenshot({ path: path.join(shotDir, 'mc-upright.png') });
      await go(w.id);
      await waitFor(async () => (await ipad.locator('.topic-row').count()) === 3);
      await ipad.screenshot({ path: path.join(shotDir, 'mc-upright-points.png') });
      // the words are in the service file: undo and duplicate know them too
      await post('/api/sunday-prep/flow', { action: 'duplicate', ids: [w.id] });
      check('words_duplicated', await waitFor(async () => (await service()).filter((i) => i.speaker === welcome).length === 2));
      await row('MC welcome').click({ button: 'right' });
      await menu('Name, notes and words');
      check('dialog_shows_words', JSON.stringify(await page.evaluate(() => [...document.querySelectorAll('.pt')].map((r) => [r.querySelector('.pt-topic').value, r.querySelector('.pt-words').value]))) === JSON.stringify([['Good morning', greet], ['First-time visitors', visitors], ['', pray]]));
      await shot('words-dialog');
      // a point moved up, one removed, and a script pasted into an empty one
      await page.locator('.pt-up').nth(2).click();
      await page.locator('.pt-del').nth(2).click();
      await page.click('#it-add-point');
      await page.locator('.pt-words').nth(2).evaluate((box) => {
        const data = new DataTransfer();
        data.setData('text/plain', 'Pasted one.\n\nPasted two.');
        box.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
      });
      check('points_pasted', await page.locator('.pt').count() === 4);
      await page.click('#it-save');
      const edited = '# Good morning\n' + greet + '\n\n#\n' + pray + '\n\n#\nPasted one.\n\n#\nPasted two.';
      check('points_edited', await waitFor(async () => (await service()).some((i) => i.speaker === edited)) || (await service()).map((i) => i.speaker));
      await page.locator('#conf-stage').click();
      await Promise.all([mc.close(), stage.close(), ipad.close()]);
    },
  };

  try {
    await page.goto(base);
    await page.waitForSelector('#flow .flow-item', { timeout: 20000 });
    await page.waitForTimeout(500);
    for (const name of Object.keys(parts)) {
      if (only && only !== name) continue;
      try { await parts[name](); } catch (e) { result.checks[name + '_finished'] = String(e).slice(0, 600); await shot('failed-' + name); await page.reload(); await page.waitForSelector('#flow .flow-item'); }
    }
  } catch (e) { result.error = String(e && e.stack || e); }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
})();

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
  page.on('pageerror', (e) => result.page_errors.push(String(e) + ' @ ' + String(e.stack || '').slice(0, 600)));
  page.on('console', (m) => { if (m.type() === 'error') result.console_errors.push(m.text()); });
  const api = (p) => page.evaluate(async (p) => (await fetch(p, { cache: 'no-store' })).json(), p);
  const post = (p, body) => page.evaluate(async ([p, body]) => (await fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).status, [p, body]);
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
    // ready to be its own app (Safari: File → Add to Dock; Chrome/Edge: Install): name, icon and start page
    result.notes.app = await page.evaluate(async () => {
      const link = document.querySelector('link[rel="manifest"]');
      const manifest = await (await fetch(link.href)).json();
      const icons = await Promise.all([...manifest.icons.map((i) => new URL(i.src, link.href).href),
        new URL(document.querySelector('link[rel="apple-touch-icon"]').getAttribute('href'), location.href).href]
        .map(async (src) => { const r = await fetch(src); return r.ok && (r.headers.get('content-type') || '').startsWith('image/png'); }));
      return { name: manifest.name, display: manifest.display, start: new URL(manifest.start_url, link.href).pathname,
        here: location.pathname, icons };
    });
    check('installable_app', result.notes.app.name === 'Abundant Life Live' && result.notes.app.display === 'standalone'
      && result.notes.app.start === result.notes.app.here && result.notes.app.icons.every(Boolean) || result.notes.app);
    check('connected', await waitFor(async () => (await page.locator('#conn').getAttribute('class')).includes('ok') && (await page.locator('#conn').innerText()).startsWith('Projector'), 'conn'));
    const heads = await page.locator('#flow .flow-head .fh-title').allInnerTexts();
    check('sections', ['PRE-SERVICE', 'WORSHIP', 'GIVING & COMMUNION', 'MESSAGE'].every((h) => heads.includes(h)) || heads);
    check('preroll_tiles', (await page.locator('#preroll-grid .tile').count()) === 4 || await page.locator('#preroll-grid .tile').count());

    // Nothing live yet: a guide with a START button instead of an empty black LIVE box
    check('guide_when_idle', await waitFor(async () => await page.locator('#guide').isVisible() && !(await page.locator('.live-row').isVisible()), 'guide'));
    check('next_plain_label', (await page.locator('#next').innerText()) === 'NEXT' && (await page.locator('#back').innerText()) === 'BACK');
    check('find_key_for_platform', ['⌘F', 'Ctrl F'].includes(await page.locator('.find-field kbd').innerText()));
    check('no_mac_wording', !(await page.content()).includes('Mac desktop'));
    await page.screenshot({ path: path.join(shotDir, 'live-idle.png') });
    // Bible tab says when no Bible is installed (the test OpenLP has none)
    const status = await api('/api/sunday-prep/status');
    check('bible_count_reported', status.bibles === 0 || status.bibles);
    await page.locator('.tab[data-tab="bibles"]').click();
    await page.fill('#lib-search', 'John 3:16');
    // with no Bible yet, the tab opens the Bible window, which offers to add one
    check('no_bible_offers_adding', await waitFor(async () => (await page.locator('#bible-body').innerText()).includes('no Bible on this computer yet') && await page.locator('#bible-body button', { hasText: 'Add a Bible' }).isVisible(), 'no bible'));
    await page.locator('#bible-close').click();
    await page.fill('#lib-search', '');
    await page.locator('.tab[data-tab="songs"]').click();

    // Click a song in the service flow
    await page.locator('#flow .flow-item', { hasText: 'Way Maker' }).dblclick();
    check('song_live_in_openlp', await waitFor(async () => (await liveSlide()).title === 'Way Maker' || await liveSlide(), 'openlp live'));
    check('song_live_on_screen', await waitFor(async () => (await page.locator('#live-title').innerText()) === 'Way Maker', 'title'));
    check('flow_highlight', await waitFor(async () => (await page.locator('#flow .flow-item.live').innerText()).includes('Way Maker'), 'highlight'));
    check('strip', await waitFor(async () => (await page.locator('#strip .tile').count()) >= 4, 'strip'));
    check('section_label', (await page.locator('#live-section').innerText()) === 'WORSHIP' || await page.locator('#live-section').innerText());
    check('live_text', await waitFor(async () => (await page.locator('#live-text').innerText()).length > 5, 'live text'));
    // the small Projector box: a light copy of the projector page (no screenshots: those are unreliable on a Mac)
    check('projector_preview', await waitFor(async () => await page.locator('#proj-screen').evaluate((b) => b.classList.contains('mirrored'))
      && ((await page.locator('#proj-mirror').getAttribute('src')) || '').includes('lite=1'), 'projector preview', 15000));
    // a slide change moves the marks in the strip without rebuilding it
    await page.evaluate(() => { document.querySelector('#strip .tile').dataset.kept = '1'; });

    // NEXT button, arrow key, clicking a slide in the strip
    await page.locator('#next').click();
    check('next_button', await waitFor(async () => (await liveSlide()).index === 1, 'next'));
    check('strip_kept_on_slide_change', await waitFor(async () => await page.evaluate(() => {
      const tiles = document.querySelectorAll('#strip .tile');
      return tiles[0].dataset.kept === '1' && tiles[1].classList.contains('live') && !tiles[0].classList.contains('live');
    }), 'strip kept'));
    check('next_on_screen', await waitFor(async () => (await page.locator('#live-pos').innerText()).includes('slide 2 of'), 'pos'));
    await page.keyboard.press('ArrowRight');
    check('arrow_key', await waitFor(async () => (await liveSlide()).index === 2, 'arrow'));
    await page.locator('#back').click();
    check('back_button', await waitFor(async () => (await liveSlide()).index === 1, 'back'));
    await page.locator('#strip .tile').nth(3).click();
    check('strip_click', await waitFor(async () => (await liveSlide()).index === 3, 'strip click'));
    // Songs (layout P): readable lyric cards with the words, a scroll bar that always shows, a bigger Up Next
    check('song_lyric_cards', await page.evaluate(() => {
      const strip = document.getElementById('strip');
      const card = strip.querySelector('.tile.lyric .lyric-words');
      return strip.classList.contains('lyrics') && document.getElementById('app').classList.contains('song-mode')
        && !!card && card.textContent.trim().length > 10 && getComputedStyle(strip).overflowY === 'scroll';
    }));
    check('song_live_card_marked', await page.locator('#strip .tile.lyric.live').count() === 1);
    // the big Live screen is a copy of the projector itself (OpenLP's own drawing, theme fonts and all)
    const mirrorText = async () => {
      const f = page.frames().find((fr) => /projector-display\.html/.test(fr.url()));
      if (!f) return '(no mirror frame)';
      return f.evaluate(() => { const s = document.querySelector('.slides section.present section.present, .slides section.present'); return s ? s.innerText : '(none)'; });
    };
    const slideWords = await (async () => { const l = await api('/api/v2/controller/live-items'); const sl = (l.slides || []).find((x) => x.selected); return sl ? (sl.text || '').split('\n')[0] : ''; })();
    check('live_mirror_shown', await waitFor(async () => await page.locator('#live-screen').evaluate((b) => b.classList.contains('mirrored')), 'mirrored', 15000));
    check('live_mirror_matches', await waitFor(async () => {
      const t = (await mirrorText()).toLowerCase().replace(/\s+/g, ' ');
      const want = slideWords.toLowerCase().replace(/\s+/g, ' ').trim().slice(0, 12);
      return (!!want && t.includes(want)) || { t, want };
    }, 'mirror text'));
    check('mirror_not_a_projector', (await api('/api/sunday-prep/projector/status')).chrome_connected === false
      || 'mirror counted as projector');
    await page.screenshot({ path: path.join(shotDir, 'live-mirror.png') });
    check('up_next_text', ((await page.locator('#next-text').innerText()) + (await page.locator('#next-label').innerText())).length > 0);
    // the slide strip runs down to BACK / NEXT
    const gap = await page.evaluate(() => document.querySelector('.nav-buttons').getBoundingClientRect().top - document.getElementById('strip').getBoundingClientRect().bottom);
    result.notes.strip_gap = gap;
    check('strip_fills_space', gap >= 0 && gap <= 24 || gap);
    // big screens use the full-size picture, not OpenLP's 88px-tall thumbnail
    const pictures = (await api('/api/sunday-prep/service')).find((i) => i.kind === 'images');
    const sizes = await page.evaluate(async (id) => {
      const load = (src) => new Promise((done) => { const i = new Image(); i.onload = () => done([i.naturalWidth, i.naturalHeight]); i.onerror = () => done(null); i.src = src; });
      const item = await (await fetch('/api/sunday-prep/item/' + id)).json();
      return { thumb: await load(item.slides[0].img), full: await load('/api/sunday-prep/slide/' + id + '/0'), missing: await load('/api/sunday-prep/slide/' + id + '/99'),
        small: await load('/api/sunday-prep/slide/' + id + '/0?w=200'), big: await load('/api/sunday-prep/slide/' + id + '/0?w=1920') };
    }, pictures.id);
    result.notes.slide_sizes = sizes;
    check('full_size_slide', !!sizes.full && !!sizes.thumb && sizes.full[1] > sizes.thumb[1] && sizes.missing === null || sizes);
    // asked for a width: no wider than that (240 is the smallest size made), never bigger than the picture itself
    check('sized_slide', !!sizes.small && sizes.small[0] === Math.min(240, sizes.full[0]) && !!sizes.big && sizes.big[0] === Math.min(1920, sizes.full[0]) || sizes);
    check('preroll_tiles_sharp', await page.evaluate(() => Array.from(document.querySelectorAll('#preroll-grid .tile img')).every((i) => i.src.includes('w=480'))));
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
    // the Projector box catches up with what is on screen (the Youth camp picture), not the song before it
    const smallCopy = () => page.frames().find((f) => /projector-display\.html/.test(f.url()) && f.parentFrame() && /lite=1/.test(f.parentFrame().url()));
    check('projector_preview_current', await waitFor(async () => {
      const f = smallCopy();
      if (!f) return 'no small copy';
      const html = await f.evaluate(() => document.body.innerHTML);
      return /Youth(%20|%2520| )camp/.test(html) || html.slice(0, 200);
    }, 'preview current', 8000));
    await page.screenshot({ path: path.join(shotDir, 'live-preroll.png') });

    // no pre-roll in the service: the section stays, showing the Sunday folder's announcement pictures;
    // clicking one puts the loop back at the top of the service and starts it from that picture
    // take out every pre-service picture item (the announcements and the template's first Welcome slide)
    const preService = await api('/api/sunday-prep/service');
    const firstOther = preService.findIndex((i) => !/announce|welcome/i.test(i.title));
    for (const item of preService.slice(0, firstOther)) await post('/api/sunday-prep/remove', { id: item.id });
    check('preroll_stays', await waitFor(async () => await page.locator('#preroll').isVisible()
      && (await page.locator('#preroll-chip').innerText()) === 'Not in the service'
      && (await page.locator('#preroll-grid .tile').count()) === 4, 'folder preroll'));
    check('preroll_folder_pictures', await waitFor(async () => await page.locator('#preroll-grid .tile img').nth(0).evaluate((i) => i.complete && i.naturalWidth > 0 && i.src.includes('w=480')), 'folder picture'));
    await page.screenshot({ path: path.join(shotDir, 'live-preroll-folder.png') });
    await page.locator('#preroll-grid .tile').nth(2).click();
    check('preroll_started_from_folder', await waitFor(async () => {
      const service = await api('/api/sunday-prep/service');
      const l = await liveSlide();
      return service[0].title.includes('Announcements') && l.title.includes('Announcements') && l.index === 2;
    }, 'folder preroll started'));
    check('preroll_back_in_service', await waitFor(async () => (await page.locator('#preroll-chip').innerText()).includes('Loop')
      && (await page.locator('#preroll-grid .tile.live').count()) === 1, 'preroll back'));

    // Back to the song, then ⌘F quick find: add "Goodness" after it... it's already there, so use the library song
    await page.locator('#flow .flow-item', { hasText: 'Way Maker' }).dblclick();
    await waitFor(async () => (await liveSlide()).title === 'Way Maker', 'back to song');
    const before = (await api('/api/sunday-prep/service')).map((i) => i.title);
    await page.keyboard.press('Meta+f');
    check('find_opens', await page.locator('#find').isVisible());
    await page.keyboard.type('goodness');
    check('find_results', await waitFor(async () => (await page.locator('#find-results .result').count()) >= 1, 'results'));
    result.notes.find_first = await page.locator('#find-results .result').first().innerText();
    // C4: results say what they are (song, author, key), the page behind stays bright, Ask Claude is offered
    check('find_result_details', await waitFor(async () => (await page.locator('#find-results .result .t span').first().innerText()).startsWith('Song'), 'meta'));
    check('find_no_dimming', await page.evaluate(() => getComputedStyle(document.getElementById('find')).backgroundColor) === 'rgba(0, 0, 0, 0)');
    check('find_under_field', await page.evaluate(() => Math.abs(document.querySelector('#find .find-box').getBoundingClientRect().top - document.getElementById('find-open').getBoundingClientRect().bottom) < 12));
    check('find_ask_claude', await page.locator('#find-claude').isVisible());
    // a song without chords has no key to show (it used to read "Key C" from OpenLP's XML by mistake)
    check('live_meta_key', (await page.locator('#live-meta').innerText()).startsWith('Song') || await page.locator('#live-meta').innerText());
    check('confidence_section', (await page.locator('#conf-tag').innerText()).length > 0);
    // the confidence monitor keeps each lyric line on one line, as the projector does
    const conf = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    await conf.goto(new URL('confidence.html', page.url()).href);
    check('confidence_lines_like_projector', await waitFor(async () => conf.evaluate(() => {
      const lines = [...document.querySelectorAll('.lyrics .ln')].filter((l) => l.textContent.trim());
      return lines.length >= 2 && lines.every((l) => l.getBoundingClientRect().height < parseFloat(getComputedStyle(l).fontSize) * 1.6);
    }), 'confidence lines'));
    await conf.screenshot({ path: path.join(shotDir, 'confidence-song.png') });
    await conf.close();
    check('status_fits', await page.evaluate(() => { const c = document.getElementById('conn'); return c.scrollWidth <= c.clientWidth + 1 && c.textContent.startsWith('Projector'); }));
    await page.screenshot({ path: path.join(shotDir, 'live-find.png') });
    await page.keyboard.press('Enter');
    check('find_closes', !(await page.locator('#find').isVisible()));
    check('find_added_after_live', await waitFor(async () => {
      const after = (await api('/api/sunday-prep/service')).map((i) => i.title);
      const at = after.indexOf('Way Maker');
      return (after.length === before.length + 1 && after[at + 1] === 'Goodness Of God') || after;
    }, 'added'));

    // Library: songs listed; + adds after the live item
    check('library_songs', await waitFor(async () => (await page.locator('#lib-list .song-card').count()) >= 2, 'library'));
    check('song_card_words', (await page.locator('#lib-list .song-card .thumb').first().innerText()).trim().length > 5);

    // Song folders (OpenLP topics): make one, file a song with the right-click menu, open the folder
    await page.click('#lib-new-folder');
    await page.fill('#menu .menu-input', 'Christmas');
    await page.keyboard.press('Enter');
    check('folder_made', await waitFor(async () => (await api('/api/sunday-prep/songs')).folders.includes('Christmas'), 'folder'));
    check('folder_opened', await waitFor(async () => (await page.locator('#lib-crumb').innerText()).includes('Christmas'), 'opened'));
    await page.locator('#lib-crumb .crumb-link').click();
    await page.locator('.folder-row', { hasText: 'All songs' }).click();
    await page.locator('#lib-list .song-card', { hasText: 'Way Maker' }).click({ button: 'right' });
    await page.locator('#menu .menu-item', { hasText: 'Christmas' }).click();
    check('song_filed', await waitFor(async () => (await api('/api/sunday-prep/songs')).songs.find((x) => x.title === 'Way Maker').folders.includes('Christmas'), 'filed'));
    await page.locator('#lib-crumb .crumb-link').click();
    await page.locator('.folder-row', { hasText: 'Christmas' }).click();
    check('folder_shows_song', await waitFor(async () => (await page.locator('#lib-list .song-card .name').allInnerTexts()).join('|') === 'Way Maker' || (await page.locator('#lib-list .song-card .name').allInnerTexts()).join('|'), 'folder songs'));
    // a folder inside a folder, and a lyrics file added straight into it
    await page.click('#lib-new-folder');
    await page.fill('#menu .menu-input', 'Carols');
    await page.keyboard.press('Enter');
    check('song_subfolder_made', await waitFor(async () => (await api('/api/sunday-prep/songs')).folders.includes('Christmas / Carols'), 'subfolder'));
    check('song_subfolder_crumb', await waitFor(async () => /Christmas\s*›\s*Carols/.test(await page.locator('#lib-crumb').innerText()), 'sub crumb'));
    await page.setInputFiles('#lib-file', path.join(shotDir, 'Holy Holy Holy.txt'));
    await page.click('#sf-add');  // the import window shows what was found, with this folder chosen
    check('lyric_file_into_subfolder', await waitFor(async () => {
      const song = (await api('/api/sunday-prep/songs')).songs.find((x) => x.title === 'Holy Holy Holy');
      return (song && song.folders.includes('Christmas / Carols')) || song || 'not yet';
    }, 'lyric file', 15000));
    check('subfolder_shows_song', await waitFor(async () => (await page.locator('#lib-list .song-card .name').allInnerTexts()).includes('Holy Holy Holy'), 'sub song'));
    await page.locator('#lib-crumb .crumb-link', { hasText: 'Christmas' }).click();
    check('parent_lists_subfolder', await waitFor(async () => (await page.locator('#lib-list .folder-row', { hasText: 'Carols' }).count()) === 1
      && (await page.locator('#lib-list .song-card .name').allInnerTexts()).includes('Way Maker'), 'parent'));
    await page.locator('#lib-crumb .crumb-link', { hasText: 'Songs' }).click();
    check('top_hides_subfolder', await waitFor(async () => (await page.locator('#lib-list .folder-row', { hasText: 'Christmas' }).count()) === 1
      && (await page.locator('#lib-list .folder-row', { hasText: 'Carols' }).count()) === 0, 'top'));
    await page.locator('.folder-row', { hasText: 'All songs' }).click();

    // Drag a song from Libraries into a place in Service flow
    const order0 = (await api('/api/sunday-prep/service')).map((i) => i.title);
    await page.locator('#lib-list .song-card', { hasText: 'Way Maker' }).dragTo(page.locator('#flow .flow-item', { hasText: 'Communion' }), { targetPosition: { x: 60, y: 3 } });
    check('drag_song_into_flow', await waitFor(async () => {
      const now = (await api('/api/sunday-prep/service')).map((i) => i.title);
      return (now.length === order0.length + 1 && now[now.indexOf('Communion') - 1] === 'Way Maker') || now;
    }, 'dragged in'));
    const dropped = (await api('/api/sunday-prep/service')).filter((i) => i.title === 'Way Maker').pop();
    await post('/api/sunday-prep/remove', { id: dropped.id });

    // Service menu (Morning ▾) and the start time chip
    await page.click('#service-chip');
    check('service_menu', await waitFor(async () => (await page.locator('#menu').innerText()).includes('Switch service'), 'service menu'));
    result.notes.service_menu = await page.locator('#menu').innerText();
    await page.keyboard.press('Escape');
    await page.click('#start-chip');
    await page.fill('#menu .menu-input', '09:30');
    await page.keyboard.press('Enter');
    check('start_time_set', await waitFor(async () => /^(9:30 AM|09:30)$/.test(await page.locator('#start-chip').innerText()), 'start'));
    await page.locator('.tab[data-tab="media"]').click();
    check('library_media_tab', await waitFor(async () => (await page.locator('#lib-crumb').innerText()).includes('Media'), 'media tab'));
    await page.locator('.tab[data-tab="songs"]').click();

    // ----- Presentations tab: send a PDF from this computer, put it in the service, show it -----
    await page.locator('.tab[data-tab="presentations"]').click();
    check('presentations_tab', await waitFor(async () => (await page.locator('#lib-crumb').innerText()).includes('Presentations') && await page.locator('#lib-upload').isVisible(), 'tab'));
    await page.setInputFiles('#lib-file', path.join(shotDir, 'Guest speaker.pdf'));
    check('pdf_uploaded', await waitFor(async () => (await page.locator('#lib-list .lib-row', { hasText: 'Guest speaker.pdf' }).count()) === 1, 'uploaded', 15000));
    const listed = await api('/api/sunday-prep/search/presentations?text=Guest');
    result.notes.uploaded_to = listed;
    check('pdf_in_openlp_library', listed.length === 1 && /Presentations[\\/]Guest speaker\.pdf$/.test(listed[0][0]) || listed);
    // PowerPoint slide pictures come from OpenLP at 4:3; the page must draw them at the deck's own shape. Pretend
    // this deck is 2:1 (a real .pptx needs PowerPoint to make pictures) and measure what is drawn.
    await page.route('**/api/sunday-prep/item/**', async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      if (data && data.kind === 'presentation') data.aspect = 2;
      await route.fulfill({ response, json: data });
    });
    const serviceBefore = (await api('/api/sunday-prep/service')).length;
    await page.locator('#lib-list .lib-row', { hasText: 'Guest speaker.pdf' }).hover();
    await page.locator('#lib-list .lib-row', { hasText: 'Guest speaker.pdf' }).locator('.add').click();
    check('pdf_added_to_service', await waitFor(async () => (await api('/api/sunday-prep/service')).some((i) => i.kind === 'presentation' && i.title.includes('Guest speaker')), 'pdf in service'));
    const pdfItem = (await api('/api/sunday-prep/service')).find((i) => i.title.includes('Guest speaker'));
    await page.locator('#flow .flow-item', { hasText: 'Guest speaker' }).locator('.go').dblclick();
    check('pdf_live', await waitFor(async () => (await page.locator('#live-title').innerText()).includes('Guest speaker') && (await page.locator('#strip .tile').count()) === 2, 'pdf live', 15000));
    check('pdf_confidence_place', await waitFor(async () => (await page.locator('#conf-now').innerText()) === 'Slide 1 of 2' && (await page.locator('#conf-next').innerText()) === 'Next · Slide 2 of 2', 'conf'));
    const ratio = async (sel) => { const b = await page.locator(sel).first().boundingBox(); return b ? b.width / b.height : 0; };
    result.notes.drawn_shape = { live: await ratio('#live-image'), strip: await ratio('#strip .tile img') };
    check('live_uses_full_slide', await waitFor(async () => {
      const img = page.locator('#live-image');
      return ((await img.getAttribute('src')) || '').includes('/api/sunday-prep/slide/') && await img.evaluate((i) => i.complete && i.naturalWidth > 0);
    }, 'sharp live'));
    check('pptx_shape_kept', Math.abs(result.notes.drawn_shape.live - 2) < 0.05 && Math.abs(result.notes.drawn_shape.strip - 2) < 0.08);
    await page.unroute('**/api/sunday-prep/item/**');
    await page.screenshot({ path: path.join(shotDir, 'live-presentation.png') });
    await page.setInputFiles('#lib-file', path.join(shotDir, 'Old slides.pptx'));
    check('pptx_explained', await waitFor(async () => /can’t show “pptx”|PowerPoint|Presentations/.test(await page.locator('#toast').innerText()) && !(await api('/api/sunday-prep/search/presentations?text=Old')).length, 'pptx'));
    result.notes.pptx_toast = await page.locator('#toast').innerText();
    // Presentations: folders inside folders (OpenLP's own library folders); drag a file onto a folder
    const tree = (p) => api('/api/sunday-prep/library/' + p);
    await page.click('#lib-new-folder');
    await page.fill('#menu .menu-input', 'Guest speakers');
    await page.keyboard.press('Enter');
    check('pres_folder_made', await waitFor(async () => (await tree('presentations')).folders.some((f) => f.name === 'Guest speakers' && f.parent === null), 'pres folder'));
    await page.locator('#lib-list .folder-row', { hasText: 'Guest speakers' }).waitFor();
    await page.locator('#lib-list .lib-row', { hasText: 'Guest speaker.pdf' }).dragTo(page.locator('#lib-list .folder-row', { hasText: 'Guest speakers' }));
    check('pres_file_moved', await waitFor(async () => {
      const t = await tree('presentations');
      const folder = t.folders.find((f) => f.name === 'Guest speakers');
      const item = t.items.find((i) => i.name === 'Guest speaker.pdf');
      return (folder && item && item.folder === folder.id) || t;
    }, 'moved'));
    await page.locator('#lib-list .folder-row', { hasText: 'Guest speakers' }).click();
    check('pres_folder_opens', await waitFor(async () => (await page.locator('#lib-list .lib-row', { hasText: 'Guest speaker.pdf' }).count()) === 1
      && (await page.locator('#lib-crumb').innerText()).includes('Guest speakers'), 'opened'));
    await page.click('#lib-new-folder');
    await page.fill('#menu .menu-input', '2026');
    await page.keyboard.press('Enter');
    check('pres_nested_folder', await waitFor(async () => {
      const t = await tree('presentations');
      const parent = t.folders.find((f) => f.name === 'Guest speakers');
      return t.folders.some((f) => f.name === '2026' && parent && f.parent === parent.id) || t;
    }, 'nested'));
    await page.locator('#lib-list .folder-row', { hasText: '2026' }).click();
    check('pres_nested_crumb', await waitFor(async () => /Presentations\s*›\s*Guest speakers\s*›\s*2026/.test(await page.locator('#lib-crumb').innerText()), 'crumb'));
    await page.locator('#lib-crumb .crumb-link', { hasText: 'Presentations' }).click();
    // Media: several files at once (videos to Media, a picture to Pictures)
    await page.locator('.tab[data-tab="media"]').click();
    check('media_add_button', await waitFor(async () => (await page.locator('#lib-upload').innerText()).includes('videos') && await page.locator('#lib-file').evaluate((i) => i.multiple), 'media add'));
    await page.setInputFiles('#lib-file', ['Clip A.mp4', 'Clip B.mp4', 'Baptism photo.png'].map((f) => path.join(shotDir, f)));
    check('media_many_added', await waitFor(async () => {
      const media = await tree('media');
      const images = await tree('images');
      const names = media.items.map((i) => i.name).concat(images.items.map((i) => i.name));
      return ['Clip A.mp4', 'Clip B.mp4', 'Baptism photo.png'].every((n) => names.includes(n)) || names;
    }, 'many files', 20000));
    result.notes.media_toast = await page.locator('#toast').innerText();
    check('media_rows_listed', await waitFor(async () => (await page.locator('#lib-list .lib-row', { hasText: 'Clip A.mp4' }).count()) === 1
      && (await page.locator('#lib-list .folder-row', { hasText: 'Pictures' }).count()) === 1, 'media rows'));
    await page.locator('.tab[data-tab="presentations"]').click();
    await post('/api/sunday-prep/remove', { id: pdfItem.id });
    await waitFor(async () => (await api('/api/sunday-prep/service')).length === serviceBefore, 'pdf removed');
    await page.locator('#flow .flow-item', { hasText: 'Way Maker' }).dblclick();
    await waitFor(async () => (await liveSlide()).title === 'Way Maker', 'back to song');
    await page.locator('.tab[data-tab="songs"]').click();

    // NEXT at the end of a song stays on the song (another item goes live only by double-clicking it)
    const slides = await page.locator('#strip .tile').count();
    await page.locator('#strip .tile').nth(slides - 1).click();
    await waitFor(async () => (await liveSlide()).index === slides - 1, 'last slide');
    check('next_label_plain_at_end', (await page.locator('#next').innerText()) === 'NEXT' && (await page.locator('#back').innerText()) === 'BACK');
    check('next_disabled_at_end_of_item', await waitFor(async () => await page.locator('#next').isDisabled(), 'next disabled'));
    await page.keyboard.press('ArrowRight');
    await page.waitForTimeout(800);
    check('next_stays_in_item', (await liveSlide()).title === 'Way Maker' || await liveSlide());
    await page.locator('#strip .tile').nth(0).click();
    await waitFor(async () => (await liveSlide()).index === 0, 'first slide');
    check('back_disabled_at_start_of_item', await waitFor(async () => await page.locator('#back').isDisabled(), 'back disabled'));
    await page.keyboard.press('ArrowLeft');
    await page.waitForTimeout(800);
    check('back_stays_in_item', (await liveSlide()).title === 'Way Maker' || await liveSlide());
    // one click on another item: a preview only; the projector keeps the song
    await page.locator('#flow .flow-item', { hasText: 'Goodness Of God' }).first().locator('.go').click();
    check('preview_shown', await waitFor(async () => (await page.locator('#upnext-label').innerText()) === 'PREVIEW'
      && (await page.locator('#next-label').innerText()).includes('Goodness Of God')
      && (await page.locator('#preview-strip .tile').count()) >= 2, 'preview'));
    check('preview_strip_replaces_live_strip', await page.locator('#strip').isHidden() && await page.locator('#preview-strip').isVisible());
    await page.waitForTimeout(800);
    check('preview_not_live', (await liveSlide()).title === 'Way Maker' || await liveSlide());
    await page.locator('#preview-strip .tile').nth(1).click();
    check('preview_slide_pick', await waitFor(async () => (await page.locator('#next-label').innerText()).includes('slide 2 of')
      && (await page.locator('#preview-strip .tile.previewed').count()) === 1, 'preview slide'));
    await page.screenshot({ path: path.join(shotDir, 'live-preview.png') });
    await page.keyboard.press('Escape');
    check('preview_closes', await waitFor(async () => (await page.locator('#upnext-label').innerText()) === 'UP NEXT'
      && await page.locator('#strip').isVisible() && await page.locator('#preview-wrap').isHidden(), 'preview closed'));
    // Layout H: the live slide hugs the left, Up Next is about a third of the width
    const rowBox = await page.locator('.live-row').boundingBox();
    const liveBox = await page.locator('#live-screen').boundingBox();
    const nextBox = await page.locator('#next-screen').boundingBox();
    check('layout_live_left', Math.abs(liveBox.x - rowBox.x) < 4 || [liveBox.x, rowBox.x]);
    check('layout_upnext_big', nextBox.width >= rowBox.width * 0.3 || [nextBox.width, rowBox.width]);
    check('layout_no_gap', nextBox.x - (liveBox.x + liveBox.width) < 24 || [liveBox, nextBox]);
    // a wide screen like the church iMac's: still no empty gap, and Up Next no taller than Live
    await page.setViewportSize({ width: 2000, height: 1026 });
    await page.waitForTimeout(600);
    const wideLive = await page.locator('#live-screen').boundingBox();
    const wideNext = await page.locator('#next-screen').boundingBox();
    check('layout_wide_no_gap', wideNext.x - (wideLive.x + wideLive.width) < 24 && wideNext.height <= wideLive.height + 2 || [wideLive, wideNext]);
    await page.screenshot({ path: path.join(shotDir, 'live-wide.png') });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(400);
    // Loop timing from the Live screen: the pre-roll chip, this loop only
    const preId = await page.evaluate(() => window.AbundantLife.state.prerollId);
    await page.locator('#preroll-chip').click();
    await page.locator('#menu input[type="number"]').fill('6');
    await page.locator('#menu button[type="submit"]').click();
    check('loop_timing_changed', await waitFor(async () => (await api('/api/sunday-prep/service')).find((i) => i.id === preId).loop_seconds === 6
      && (await page.locator('#preroll-chip').innerText()).includes('6s'), 'loop timing'));
    // Full control: song editor (new song, a mistake explained, edit), quick slide, message, Save
    await page.evaluate(() => window.AbundantLife.control.editSong(null));
    check('song_editor_opens', await page.locator('#song-editor').isVisible() && (await page.locator('#se-sections .se-section').count()) === 2);
    await page.locator('#se-name').fill('ALLive Test Song');
    await page.locator('#se-sections .se-section').nth(0).locator('textarea').fill('First verse line one\nFirst verse line two');
    await page.locator('#se-sections .se-section').nth(1).locator('textarea').fill('Chorus line');
    await page.locator('#se-order').fill('v1 c1 b1');
    await page.locator('#se-save').click();
    check('song_editor_explains', await waitFor(async () => (await page.locator('#se-status').innerText()).includes('B1'), 'song error'));
    await page.locator('#se-order').fill('v1 c1 v1 c1');
    await page.locator('#se-authors').fill('Test Writer');
    await page.locator('#se-save').click();
    check('song_editor_saved', await waitFor(async () => await page.locator('#song-editor').isHidden()
      && (await api('/api/sunday-prep/setlist/songs')).songs.some((s) => s.title === 'ALLive Test Song'), 'song saved'));
    const newSong = (await api('/api/sunday-prep/setlist/songs')).songs.find((s) => s.title === 'ALLive Test Song');
    if (newSong) {
      await page.evaluate((id) => window.AbundantLife.control.editSong(id), newSong.id);
      check('song_editor_loads', await waitFor(async () => (await page.locator('#se-name').inputValue()) === 'ALLive Test Song'
        && (await page.locator('#se-order').inputValue()) === 'v1 c1 v1 c1' && (await page.locator('#se-authors').inputValue()) === 'Test Writer', 'song loads'));
      await page.locator('#se-copy').fill('2026 Test Publishing');
      await page.locator('#se-save').click();
      check('song_editor_edit', await waitFor(async () => (await api('/api/sunday-prep/song-edit/' + newSong.id)).copyright === '2026 Test Publishing', 'song edited')
        || await page.locator('#se-status').innerText());
      if (await page.locator('#song-editor').isVisible()) await page.locator('#se-close').click();
    }
    const countBefore = (await api('/api/sunday-prep/service')).length;
    await page.locator('#custom-open').click();
    await page.locator('#cs-name').fill('Phones off');
    await page.locator('#cs-text').fill('Please silence your phones\n\nThank you');
    await page.locator('#cs-end').click();
    check('custom_slide_added', await waitFor(async () => {
      const svc = await api('/api/sunday-prep/service');
      const added = svc.find((i) => i.title === 'Phones off');
      return svc.length === countBefore + 1 && !!added && added.slides === 2;
    }, 'custom slide'));
    const phones = (await api('/api/sunday-prep/service')).find((i) => i.title === 'Phones off');
    if (phones) await post('/api/sunday-prep/remove', { id: phones.id });
    const msg = await page.evaluate(async () => {
      const r = await fetch('/api/sunday-prep/message', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: 'Car ABC123, your lights are on' }) });
      return { status: r.status, body: await r.json() };
    });
    // shown when OpenLP's Alerts plugin is on; otherwise a plain reason (it is off in this test's OpenLP)
    check('message_shown', msg.status === 200 || (msg.status === 400 && /Alerts plugin/.test(msg.body.error)) || msg);
    await page.locator('#service-chip').click();
    check('service_menu_file', await waitFor(async () => (await page.locator('#menu').innerText()).includes('Save as'), 'file menu'));
    await page.keyboard.press('Escape');
    await page.keyboard.press(process.platform === 'darwin' ? 'Meta+s' : 'Control+s');
    check('service_saved', await waitFor(async () => (await api('/api/sunday-prep/service-file')).modified === false, 'saved'));
    // Theme editor: a new theme copied from the one in use, then edited
    const themesBefore = await api('/api/sunday-prep/themes');
    if (themesBefore.current) {
      await page.locator('#theme-open').click();
      await page.locator('#theme-copy').click();
      check('theme_editor_opens', await waitFor(async () => await page.locator('#theme-editor').isVisible()
        && (await page.locator('#te-font').inputValue()).length > 0, 'theme editor'));
      await page.locator('#te-newname').fill('ALLive Test Theme');
      await page.locator('#te-size').fill('64');
      await page.locator('#te-color').evaluate((n) => { n.value = '#ffd23f'; n.dispatchEvent(new Event('input')); });
      check('theme_preview_follows', (await page.locator('#te-sample').evaluate((n) => getComputedStyle(n).color)) === 'rgb(255, 210, 63)');
      await page.locator('#te-save').click();
      check('theme_copy_saved', await waitFor(async () => (await api('/api/sunday-prep/themes')).themes.some((x) => x.name === 'ALLive Test Theme')
        && await page.locator('#theme-editor').isHidden(), 'theme saved', 20000) || await page.locator('#te-status').innerText());
      const saved = await api('/api/sunday-prep/theme-edit/' + encodeURIComponent('ALLive Test Theme'));
      check('theme_copy_values', saved.size === 64 && String(saved.color).toUpperCase() === '#FFD23F' || saved);
      check('theme_in_use_unchanged', (await api('/api/sunday-prep/themes')).current === themesBefore.current);
    }
    // Settings: Sunday Prep switches (saved in OpenLP), screens, a wrong Claude key explained, this-computer options
    await page.locator('#settings-open').click();
    check('settings_opens', await waitFor(async () => (await page.locator('#st-switches .st-switch').count()) >= 6
      && (await page.locator('#st-screens .st-switch').count()) >= 1, 'settings'));
    const blackBefore = (await api('/api/sunday-prep/settings')).black_between;
    await page.locator('#st-black_between').click();
    check('settings_switch', await waitFor(async () => (await api('/api/sunday-prep/settings')).black_between === !blackBefore, 'switch'));
    await page.locator('#st-black_between').click();
    check('settings_switch_back', await waitFor(async () => (await api('/api/sunday-prep/settings')).black_between === blackBefore, 'switch back'));
    await page.locator('#st-claude').fill('not-a-key');
    await page.locator('#st-claude-save').click();
    check('settings_claude_checked', await waitFor(async () => (await page.locator('#st-status').innerText()).includes('sk-ant-'), 'claude key'));
    await page.locator('#st-al-colour-safe').click();
    check('settings_colour_safe', await page.evaluate(() => document.documentElement.classList.contains('al-colour-safe')
      && getComputedStyle(document.documentElement).getPropertyValue('--live').trim().toUpperCase() === '#F97316'));
    await page.locator('#st-al-colour-safe').click();
    await page.locator('#st-close').click();
    // Accessibility: shortcut sheet (?), number keys jump to a slide, the tour, roles and PINs
    await page.locator('body').click({ position: { x: 5, y: 5 } }).catch(() => {});
    await page.keyboard.press('Escape');
    await page.keyboard.press('?');
    check('keys_sheet', await waitFor(async () => await page.locator('#keys-sheet').isVisible() && (await page.locator('#ks-list dt').count()) >= 10, 'keys sheet'));
    await page.keyboard.press('Escape');
    check('keys_sheet_closes', await page.locator('#keys-sheet').isHidden());
    const liveNow = await page.evaluate(() => window.AbundantLife.state.live && window.AbundantLife.state.live.slides.length);
    if (liveNow >= 2) {
      await page.locator('#live-title').click();
      await page.keyboard.press('2');
      check('number_key_jumps', await waitFor(async () => (await liveSlide()).index === 1, 'number key'));
    }
    await page.evaluate(() => window.AbundantLife.a11y.startTour());
    check('tour_starts', await waitFor(async () => await page.locator('#tour').isVisible() && (await page.locator('#tour-text').innerText()).length > 20, 'tour'));
    await page.screenshot({ path: path.join(shotDir, 'live-tour.png') });
    for (let i = 0; i < 12 && await page.locator('#tour').isVisible(); i += 1) await page.locator('#tour-next').click();
    check('tour_finishes', await page.locator('#tour').isHidden());
    check('role_here_is_operator', (await api('/api/sunday-prep/role')).role === 'operator');
    check('pin_too_short', (await post('/api/sunday-prep/settings', { name: 'operator_pin', value: '12' })) === 400);
    check('pin_set', (await post('/api/sunday-prep/settings', { name: 'operator_pin', value: '2468' })) === 200
      && (await api('/api/sunday-prep/role')).pins === true && (await api('/api/sunday-prep/role')).role === 'operator');
    check('pin_removed', (await post('/api/sunday-prep/settings', { name: 'operator_pin', value: '' })) === 200
      && (await api('/api/sunday-prep/role')).pins === false);
    // Capability: rehearsal timings + Auto, run sheet, backup, songs report, livestream lyrics
    const songItem = (await api('/api/sunday-prep/service')).find((i) => i.kind === 'song' && i.slides >= 3);
    if (songItem) {
      await post('/api/sunday-prep/go', { id: songItem.id, slide: 0 });
      check('rec_shown', await waitFor(async () => await page.locator('#live-rec').isVisible(), 'rec chip'));
      await page.locator('#live-rec').click();
      await page.waitForTimeout(500);
      await post('/api/sunday-prep/go', { id: songItem.id, slide: 1 });
      await waitFor(async () => (await liveSlide()).index === 1, 'slide 1');
      await page.waitForTimeout(500);
      await post('/api/sunday-prep/go', { id: songItem.id, slide: 2 });
      await waitFor(async () => (await liveSlide()).index === 2, 'slide 2');
      await page.waitForTimeout(400);
      await page.locator('#live-rec').click();
      check('rec_saved', await waitFor(async () => {
        const songId = await page.evaluate(() => window.AbundantLife.state.live.song_id);
        return (await api('/api/sunday-prep/timings/' + songId)).steps.length >= 3;
      }, 'timings saved'));
      await post('/api/sunday-prep/go', { id: songItem.id, slide: 0 });
      check('auto_shown', await waitFor(async () => await page.locator('#live-auto').isVisible(), 'auto chip'));
      await page.locator('#live-auto').click();
      check('auto_plays', await waitFor(async () => (await liveSlide()).index === 2, 'auto played', 6000));
    }
    await page.locator('#run-open').click();
    await page.locator('#rs-rows input').first().fill('5');
    await page.locator('#rs-rows input').first().dispatchEvent('change');
    check('run_sheet', await waitFor(async () => (await page.locator('#rs-total').innerText()).includes('5 minutes'), 'run sheet'));
    await page.locator('#rs-close').click();
    check('run_status', (await page.locator('#run-status').innerText()) !== 'No run sheet yet');
    const backed = await page.evaluate(async () => (await (await fetch('/api/sunday-prep/backup', { method: 'POST' })).json()));
    check('backup_made', !!(backed.last && backed.last.count >= 1) || backed);
    await post('/api/sunday-prep/setlist/played', { title: 'Holy Holy Holy' });
    const report = await page.evaluate(async () => { const r = await fetch('/api/sunday-prep/report/songs?from=2020-01-01&to=2035-01-01'); return { status: r.status, text: await r.text() }; });
    check('songs_report', report.status === 200 && report.text.includes('CCLI song number') && report.text.includes('Holy Holy Holy') || report);
    if (songItem) {
      await post('/api/sunday-prep/go', { id: songItem.id, slide: 0 });
      const obs = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
      await obs.goto(new URL('obs.html', page.url()).href);
      check('obs_lyrics', await waitFor(async () => obs.evaluate(() => document.getElementById('box').className === ''
        && document.getElementById('words').textContent.length > 5 && getComputedStyle(document.body).backgroundColor === 'rgba(0, 0, 0, 0)'), 'obs'));
      await obs.screenshot({ path: path.join(shotDir, 'obs.png'), omitBackground: true });
      await obs.close();
    }
    // Crash recovery banner (nothing crashed here, so nothing is offered) and Simple mode
    check('recovery_nothing_offered', (await api('/api/sunday-prep/recovery')).offer === null && await page.locator('#recover').isHidden());
    await page.evaluate(() => window.AbundantLife.recovery.show({ items: 9, saved_at: Date.now() / 1000, live_title: 'Way Maker', live_slide: 2 }));
    check('recovery_banner', (await page.locator('#recover').isVisible()) && (await page.locator('#recover-detail').innerText()).includes('“Way Maker”, slide 3'));
    await page.evaluate(() => window.AbundantLife.recovery.show(null));
    await page.locator('#layout-open').click();
    await page.locator('#simple-mode').check();
    await page.keyboard.press('Escape');
    check('simple_mode', await waitFor(async () => (await page.locator('#app').getAttribute('class')).includes('simple')
      && await page.locator('#library').isHidden() && await page.locator('#simple-exit').isVisible()
      && (await page.locator('#next').boundingBox()).height >= 100, 'simple mode'));
    await page.screenshot({ path: path.join(shotDir, 'live-simple.png') });
    await page.locator('#simple-exit').click();
    check('simple_mode_off', await waitFor(async () => !(await page.locator('#app').getAttribute('class')).includes('simple')
      && await page.locator('#library').isVisible(), 'simple off'));
    // Sunday check panel: problems from the service, and the sound desk's tick-off list
    check('ready_panel', await page.locator('#ready').isVisible() && (await page.locator('#ready-list li').count()) >= 3);
    const found = await page.evaluate(() => ({
      empty: window.AbundantLife.ready.problems([]).map((p) => p.text),
      missing: window.AbundantLife.ready.problems([{ title: 'Clip A.mp4', valid: false, slides: 1 }, { title: 'Blank', valid: true, slides: 0 }]).map((p) => p.text),
      fine: window.AbundantLife.ready.problems([{ title: 'Song', valid: true, slides: 3 }]).length,
    }));
    check('ready_problems', found.empty.length === 1 && found.missing.length === 2 && found.missing[0].includes('Clip A') && found.fine === 0);
    await page.locator('#ready-new').fill('Lapel mic batteries');
    await page.locator('#ready-new').press('Enter');
    check('ready_add', await page.locator('#ready-list li', { hasText: 'Lapel mic batteries' }).count() === 1);
    await page.locator('#ready-list li', { hasText: 'Lapel mic batteries' }).locator('input').check();
    check('ready_tick', await waitFor(async () => (await page.locator('#ready-list li', { hasText: 'Lapel mic batteries' }).locator('input').isChecked()), 'ready tick'));
    await page.locator('#ready-reset').click();
    check('ready_untick_all', (await page.locator('#ready-list input:checked').count()) === 0);
    await page.locator('#ready-list li', { hasText: 'Lapel mic batteries' }).locator('button').click();
    check('ready_remove', await page.locator('#ready-list li', { hasText: 'Lapel mic batteries' }).count() === 0);
    // Set list builder: history, picking, pasting a chat list, ordering, adding to the service
    await page.evaluate(() => window.AbundantLife.post('/api/sunday-prep/setlist/played', { title: 'Holy Holy Holy' }));
    const flowCount = async () => page.locator('#flow .flow-item').count();
    const beforeFlow = await flowCount();
    await page.locator('#setlist-open').click();
    check('setlist_opens', await waitFor(async () => (await page.locator('#sl-songs .sl-song').count()) >= 2, 'setlist songs'));
    check('setlist_history', (await page.locator('#sl-songs .sl-song', { hasText: 'Holy Holy Holy' }).innerText()).includes('Played today')
      && (await page.locator('#sl-songs .sl-song', { hasText: 'Holy Holy Holy' }).first().getAttribute('class')).includes('recent'));
    await page.locator('#sl-songs .sl-song', { hasText: 'Holy Holy Holy' }).first().click();
    await page.locator('details.sl-paste-box summary').click();
    await page.locator('#sl-paste').fill('1. goodnes of god (G)\n2. Mystery Song\n3. holy holy holy');
    await page.locator('#sl-paste-go').click();
    check('setlist_paste', await waitFor(async () => (await page.locator('#sl-picked .sl-pick').count()) === 2
      && (await page.locator('#sl-misses').innerText()).includes('Mystery Song'), 'setlist paste'));
    await page.locator('#sl-picked .sl-pick').nth(1).locator('button[aria-label="Move up"]').click();
    check('setlist_order', (await page.locator('#sl-picked .sl-pick .sl-title').first().innerText()) === 'Goodness Of God');
    await page.screenshot({ path: path.join(shotDir, 'live-setlist.png') });
    await page.locator('#sl-add-end').click();
    check('setlist_added', await waitFor(async () => (await flowCount()) === beforeFlow + 2, 'setlist added'));
    check('setlist_closed', await page.locator('#setlist').isHidden());
    await page.evaluate(async () => {
      const AL = window.AbundantLife;
      const items = AL.state.service.slice(-2);
      for (const item of items) await AL.post('/api/sunday-prep/remove', { id: item.id });
    });
    check('setlist_cleanup', await waitFor(async () => (await flowCount()) === beforeFlow, 'setlist cleanup'));
    // double-click: live
    await page.locator('#flow .flow-item', { hasText: 'Goodness Of God' }).first().locator('.go').dblclick();
    check('next_item', await waitFor(async () => (await liveSlide()).title === 'Goodness Of God' || await liveSlide(), 'next item'));
    check('preview_gone_when_live', (await page.locator('#upnext-label').innerText()) === 'UP NEXT');
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(shotDir, 'live-final.png') });
    check('right_column_fills', await page.evaluate(() => Math.abs(document.querySelector('aside.right').getBoundingClientRect().left - document.querySelector('.gutter.r').getBoundingClientRect().right) < 2));
    result.notes.columns = await page.evaluate(() => Object.fromEntries(['aside.right', '#outputs', '#timers', 'main.middle', '.gutter.r'].map((sel) => { const b = document.querySelector(sel).getBoundingClientRect(); return [sel, [Math.round(b.left), Math.round(b.right)]]; }).concat([['grid', getComputedStyle(document.getElementById('app')).gridTemplateColumns], ['layout', localStorage.getItem('al-layout')]])));

    // ----- Projector theme picker (OpenLP's themes) -----
    check('theme_button', await waitFor(async () => await page.locator('#theme-open').isVisible(), 'theme button'));
    const themeBefore = await api('/api/v2/controller/theme');
    result.notes.theme_before = themeBefore;
    check('theme_button_names_current', (await page.locator('#theme-name').innerText()) === ((await api('/api/sunday-prep/themes')).current || 'OpenLP default'));
    await page.click('#theme-open');
    check('theme_cards', await waitFor(async () => (await page.locator('#theme-grid .theme-card').count()) >= 1, 'cards'));
    check('theme_thumbnail', (await page.locator('.theme-card[data-theme="Navy Worship"] img').count()) === 1);
    await page.screenshot({ path: path.join(shotDir, 'live-themes.png') });
    await page.click('.theme-card[data-theme="Navy Worship"]');
    check('theme_set_in_openlp', await waitFor(async () => (await api('/api/v2/controller/theme')) === 'Navy Worship', 'openlp theme'));
    check('theme_card_selected', await waitFor(async () => (await page.locator('.theme-card[data-theme="Navy Worship"]').getAttribute('aria-selected')) === 'true', 'selected'));
    check('theme_on_projector', await waitFor(async () => JSON.stringify(await api('/api/sunday-prep/projector/poll?after=0')).toLowerCase().includes('1e3a8a'), 'projector theme', 10000));
    await page.keyboard.press('Escape');
    check('theme_menu_closes', !(await page.locator('#themes').isVisible()));
    if (themeBefore) {
      await page.click('#theme-open');
      await page.click(`.theme-card[data-theme="${themeBefore}"]`);
      check('theme_back', await waitFor(async () => (await api('/api/v2/controller/theme')) === themeBefore, 'theme back'));
      await page.keyboard.press('Escape');
    }

    // ----- Layout: theme, hidden panels, drag edges, remembered after reload -----
    const width = async (sel) => Math.round((await page.locator(sel).boundingBox()).width);
    const shown = async (sel) => page.locator(sel).isVisible();
    const leftBefore = await width('.left');
    await page.click('#layout-open');
    check('layout_menu_opens', await shown('#layout'));
    await page.click('[data-theme-choice="light"]');
    check('light_theme', await page.evaluate(() => document.documentElement.dataset.theme) === 'light');
    check('light_panels', await page.evaluate(() => getComputedStyle(document.querySelector('.panel')).backgroundColor) === 'rgb(255, 255, 255)');
    check('slides_stay_black', await page.evaluate(() => getComputedStyle(document.getElementById('live-screen')).backgroundColor) === 'rgb(0, 0, 0)');
    for (const name of ['library', 'ready', 'timers', 'claude']) await page.click(`[data-panel="${name}"]`);
    check('library_hidden', !(await shown('#library')));
    check('flow_fills_column', Math.abs((await page.locator('.flow-panel').boundingBox()).height - (await page.locator('.left').boundingBox()).height) < 2);
    check('timers_hidden', !(await shown('#timers')) && !(await shown('#claude')) && await shown('#outputs'));
    await page.click('[data-panel="outputs"]');
    check('right_column_gone', !(await shown('aside.right')) && await width('.middle') > 1000);
    await page.screenshot({ path: path.join(shotDir, 'live-layout-light.png') });
    await page.keyboard.press('Escape');
    check('menu_closes', !(await shown('#layout')));
    // drag the left edge 120px wider
    const g = await page.locator('.gutter[data-drag="left"]').boundingBox();
    await page.mouse.move(g.x + 6, g.y + 300);
    await page.mouse.down();
    await page.mouse.move(g.x + 66, g.y + 300, { steps: 5 });
    await page.mouse.move(g.x + 126, g.y + 300, { steps: 5 });
    await page.mouse.up();
    // the big live slide keeps the projector's 16:9 shape however wide the middle gets
    const box = await page.locator('#live-screen').boundingBox();
    check('live_is_16_9', Math.abs(box.width / box.height - 16 / 9) < 0.03 || [box.width, box.height]);
    check('drag_resizes', Math.abs(await width('.left') - (leftBefore + 120)) <= 3 || [leftBefore, await width('.left')]);
    const live = await liveSlide();
    await page.reload();
    check('layout_remembered', await waitFor(async () => !(await shown('#library')) && !(await shown('aside.right'))
      && await page.evaluate(() => document.documentElement.dataset.theme) === 'light' && Math.abs(await width('.left') - (leftBefore + 120)) <= 3, 'remembered'));
    check('drag_did_not_change_slide', JSON.stringify(await liveSlide()) === JSON.stringify(live));
    await page.click('#layout-open');
    await page.click('#layout-reset');
    check('reset', await shown('#library') && await shown('aside.right') && await width('.left') === leftBefore
      && await page.evaluate(() => document.documentElement.dataset.theme) === 'dark');
    await page.click('[data-theme-choice="light"]');
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
    await page.screenshot({ path: path.join(shotDir, 'live-light.png') });
    await page.click('#layout-open');
    await page.click('#layout-reset');
    await page.keyboard.press('Escape');

    // ----- Editing the service from Service flow: move (keyboard + drag) and remove -----
    const titles = async () => (await api('/api/sunday-prep/service')).map((i) => i.title);
    const order = await titles();
    const ci = order.indexOf('Communion');
    await page.locator('#flow .flow-item', { hasText: 'Communion' }).locator('.go').focus();
    await page.keyboard.press('Alt+ArrowUp');
    check('move_up_keyboard', await waitFor(async () => (await titles()).indexOf('Communion') === ci - 1, 'moved up'));
    check('focus_kept_after_move', await waitFor(async () => await page.evaluate(() => document.activeElement && document.activeElement.closest('.flow-item') && document.activeElement.closest('.flow-item').innerText.includes('Communion')), 'focus'));
    const above = (await titles())[ci];  // the item Communion jumped over
    await page.locator('#flow .flow-item', { hasText: 'Communion' }).dragTo(page.locator('#flow .flow-item', { hasText: above }), { targetPosition: { x: 40, y: 20 } });
    check('move_by_drag', await waitFor(async () => JSON.stringify(await titles()) === JSON.stringify(order), 'dragged back'));
    if (result.checks.move_by_drag !== true) result.notes.move_by_drag_detail = { wanted: order, got: await titles(), above };
    const count = order.length;
    // Remove a plain slide (not the live item, and not the video the projector phase needs)
    const lastTitle = 'Tithes & Offerings';
    const last = page.locator('#flow .flow-item', { hasText: lastTitle });
    await last.hover();
    await last.locator('.del').click();
    check('remove_asks_first', (await last.locator('.del').innerText()) === 'Remove?' && (await titles()).length === count);
    await last.locator('.del').click();
    check('removed', await waitFor(async () => (await titles()).length === count - 1, 'removed'));
    check('removed_right_one', JSON.stringify((await titles())) === JSON.stringify(order.filter((t) => t !== lastTitle)) || [lastTitle, await titles()]);
    check('flow_updated', await waitFor(async () => (await page.locator('#flow .flow-item').count()) === count - 1, 'flow rows'));
    await page.screenshot({ path: path.join(shotDir, 'live-edit.png') });

    // Khmer for ALLive's own words (a draft), then back to English
    await page.evaluate(() => { const s = document.getElementById('st-lang'); s.value = 'km'; s.dispatchEvent(new Event('change')); });
    check('khmer_ui', await waitFor(async () => (await page.locator('.panel-title').first().innerText()).includes('លំដាប់')
      && (await page.locator('#next').innerText()).includes('បន្ទាប់'), 'khmer'));
    await page.screenshot({ path: path.join(shotDir, 'live-khmer.png') });
    await page.evaluate(() => { localStorage.setItem('al-lang', 'en'); });
    await page.reload();
    check('english_again', await waitFor(async () => (await page.locator('#next').innerText()) === 'NEXT', 'english'));

    // Band view: chord charts on any device, edited from there, and the take-home file
    await page.locator('#band-open').click();
    check('band_popup', (await page.locator('#band-link').innerText()).endsWith('band.html') && await page.locator('#band-pop').isVisible());
    await page.keyboard.press('Escape');
    const bandUrl = new URL('band.html', page.url()).href;
    const band = await browser.newPage();
    const bandErrors = [];
    band.on('pageerror', (e) => bandErrors.push(String(e && e.stack || e)));
    await band.setViewportSize({ width: 820, height: 1100 });
    await band.goto(bandUrl);
    const wayCard = band.locator('article.song', { hasText: 'Way Maker' }).first();
    check('band_songs', await waitFor(async () => (await band.locator('article.song').count()) >= 1 && await wayCard.count() === 1, 'band songs'));
    const original = await band.evaluate(() => {
      const card = [...document.querySelectorAll('article.song')].find((c) => c.innerText.includes('Way Maker'));
      return card ? card.querySelector('h2').firstChild.textContent : '';
    });
    await wayCard.locator('button', { hasText: 'Edit chart' }).click();
    check('band_editor', await band.locator('#editor').isVisible());
    const chartBefore = await band.locator('#ed-text').inputValue();
    const chart = 'Verse 1\nE                    B\nYou are here moving in our midst\nC#m          A\nI worship You I worship You\n\n'
      + 'Chorus\nE          B\nWay maker miracle worker\nC#m             A\nPromise keeper light in the darkness\n\nVerse 1\nChorus\n';
    await band.locator('#ed-text').fill(chart);
    check('band_preview', await waitFor(async () => (await band.locator('#ed-preview .ch', { hasText: 'C#m' }).count()) >= 1, 'band preview'));
    await band.locator('#ed-practice').fill('https://www.youtube.com/watch?v=example');
    await band.locator('#ed-save').click();
    const signIn = await band.locator('#ed-login').isVisible();
    check('band_saved', await waitFor(async () => await band.locator('#editor').isHidden(), 'band saved') || (signIn ? 'needs sign-in' : await band.locator('#ed-status').innerText()));
    const card = band.locator('article.song', { hasText: 'Way Maker' }).first();
    check('band_chords_shown', await waitFor(async () => (await card.locator('.ch', { hasText: 'C#m' }).count()) >= 2
      && (await card.locator('.key').innerText()) === 'Key E', 'band chords'));
    check('band_practice_link', (await card.locator('a', { hasText: 'Practice' }).getAttribute('href')) === 'https://www.youtube.com/watch?v=example');
    check('band_order', (await card.locator('.order').innerText()) === 'Order: V1 C V1 C');
    await card.locator('button[aria-label="Up a semitone"]').click();
    await card.locator('button[aria-label="Up a semitone"]').click();
    const up = band.locator('article.song', { hasText: 'Way Maker' }).first();
    check('band_transpose', (await up.locator('.key').innerText()) === 'Key F#' && (await up.locator('.ch', { hasText: 'D#m' }).count()) >= 1);
    await up.locator('select').selectOption('2');
    const capo = band.locator('article.song', { hasText: 'Way Maker' }).first();
    check('band_capo', (await capo.locator('.key').innerText()).includes('E shapes') && (await capo.locator('.ch', { hasText: 'C#m' }).count()) >= 1);
    check('band_logic', await band.evaluate(() => {
      const B = window.Band;
      return B.transpose('D/F#', 2, false) === 'E/G#' && B.transpose('Bb', 2, false) === 'C' && B.keyAfter('G', -2) === 'F'
        && B.transpose('Cmaj7', 1, true) === 'Dbmaj7' && B.keyAfter('Em', 1) === 'Fm';
    }));
    await band.locator('#chords-toggle').click();
    check('band_lyrics_only', await band.evaluate(() => getComputedStyle(document.querySelector('.seg .ch')).display === 'none'));
    await band.locator('#chords-toggle').click();
    await band.screenshot({ path: path.join(shotDir, 'band-view.png') });
    // the take-home file: everything inside one page that works without the church computer
    const pack = await band.request.get(new URL('/api/sunday-prep/band/pack', bandUrl).href);
    const packHtml = await pack.text();
    check('band_pack_download', pack.ok() && (pack.headers()['content-disposition'] || '').includes('attachment')
      && packHtml.includes('window.BAND_PACK') && packHtml.includes('C#m') && !packHtml.includes('src="band.js"'));
    const home = await browser.newPage();
    home.on('pageerror', (e) => bandErrors.push('pack: ' + String(e && e.stack || e)));
    await home.route('**/*', (route) => (route.request().url().startsWith('data:') ? route.continue() : route.abort()));
    await home.setContent(packHtml);
    check('band_pack_offline', await waitFor(async () => (await home.locator('article.song', { hasText: 'Way Maker' }).count()) === 1, 'pack songs')
      && (await home.locator('button', { hasText: 'Edit chart' }).count()) === 0
      && (await home.locator('#when').innerText()).startsWith('Band pack'));
    await home.screenshot({ path: path.join(shotDir, 'band-pack.png') });
    await home.close();
    // put Way Maker back as it was, for the later tests
    const songId = await band.evaluate(async () => (await (await fetch('/api/sunday-prep/band/set')).json()).items.find((i) => i.title === 'Way Maker').id);
    await page.evaluate(async ([id, text]) => {
      await window.AbundantLife.post('/api/sunday-prep/band/chart', { song_id: id, text });
      await window.AbundantLife.post('/api/sunday-prep/band/practice', { song_id: id, url: '' });
    }, [songId, chartBefore]);
    check('band_no_errors', bandErrors.length === 0 || bandErrors.slice(0, 3));
    result.notes.band_title = original;
    await band.close();

    // ----- Sections: the operator's own headings in Service flow (name, time, who), folding, kept in the service -----
    await page.bringToFront();
    const svcBefore = await page.evaluate(async () => (await fetch('/api/sunday-prep/service')).json());
    check('sections_auto_at_first', svcBefore.every((i) => !i.section_break));
    await page.click('#sections-chip');
    check('sections_dialog', await waitFor(async () => await page.locator('#sections-dialog').isVisible(), 'sections dialog'));
    // the guessed sections are there to start from
    const guessed = await page.locator('#sx-list .sx-break .sx-title').count();
    check('sections_prefilled', guessed >= 2 || guessed);
    const firstTitle = page.locator('#sx-list .sx-break .sx-title').first();
    await firstTitle.fill('Welcoming');
    await page.locator('#sx-list .sx-break .sx-time').first().fill('11:00 AM');
    await page.locator('#sx-list .sx-break .sx-who').first().fill('Pastor Makara & Sennea');
    // a new break above the third item, and remove the last guessed one
    await page.locator('#sx-list .sx-row').nth(2).locator('.sx-add').click().catch(() => {});
    const third = page.locator('#sx-list .sx-row').nth(2).locator('.sx-title');
    await third.fill('Christmas Performance');
    await page.locator('#sx-list .sx-row').nth(2).locator('.sx-time').fill('11:40 AM');
    await page.screenshot({ path: path.join(shotDir, 'sections-dialog.png') });
    await page.click('#sx-save');
    check('sections_saved', await waitFor(async () => await page.locator('#sections-dialog').isHidden(), 'sections saved'));
    const sxHeads = async () => page.locator('#flow .flow-head .fh-title').allInnerTexts();
    check('sections_in_flow', await waitFor(async () => { const h = await sxHeads(); return h[0] === 'WELCOMING' && h.includes('CHRISTMAS PERFORMANCE'); }, 'heads'));
    check('section_time_who', (await page.locator('#flow .flow-head').first().locator('.fh-time').innerText()) === '11:00 AM'
      && (await page.locator('#flow .flow-head').first().locator('.fh-who').innerText()) === 'Pastor Makara & Sennea');
    const svcAfter = await page.evaluate(async () => (await fetch('/api/sunday-prep/service')).json());
    check('sections_kept_in_openlp', svcAfter[0].section_break && svcAfter[0].section_break.title === 'Welcoming'
      && svcAfter[2].section_break && svcAfter[2].section_break.time === '11:40 AM' || svcAfter.map((i) => i.section_break));
    check('section_notes_clean', svcAfter[0].notes === '' || svcAfter[0].notes);
    // fold the section holding the third item (unless it is live), then unfold
    const perf = page.locator('#flow .flow-head', { hasText: 'CHRISTMAS PERFORMANCE' });
    const rowsBefore = await page.locator('#flow .flow-item').count();
    await perf.click();
    const folded = await perf.getAttribute('class');
    const rowsFolded = await page.locator('#flow .flow-item').count();
    check('section_folds', folded.includes('has-live') || (folded.includes('folded') && rowsFolded < rowsBefore) || { folded, rowsBefore, rowsFolded });
    await page.locator('#flow .flow-head', { hasText: 'CHRISTMAS PERFORMANCE' }).click();
    check('section_unfolds', (await page.locator('#flow .flow-item').count()) === rowsBefore);
    // the item menu has words in it, and offers a new section
    await page.locator('#flow .flow-item').nth(1).click({ button: 'right' });
    const menuText = await page.locator('#menu').innerText();
    check('flow_menu_labels', menuText.includes('Show now') && /New section here|Edit this section/.test(menuText) || menuText);
    await page.keyboard.press('Escape');
    await page.mouse.click(5, 5);
    // a live item in a section with a due time on the next heading shows time left or over
    await page.evaluate(async (id) => window.AbundantLife.post('/api/sunday-prep/go', { id, slide: 0 }), svcAfter[0].id);
    check('section_time_left', await waitFor(async () => /min (left|over)$/.test(await page.locator('#flow .flow-head').first().locator('.fh-status').innerText()), 'time left', 5000));
    await page.screenshot({ path: path.join(shotDir, 'sections-flow.png') });
    // back to automatic
    await page.click('#sections-chip');
    await page.click('#sx-auto');
    check('sections_back_to_auto', await waitFor(async () => (await page.evaluate(async () => (await fetch('/api/sunday-prep/service')).json())).every((i) => !i.section_break), 'auto'));
    check('sections_auto_heads', await waitFor(async () => (await sxHeads()).length >= 2 && !(await sxHeads()).includes('WELCOMING'), 'auto heads'));
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

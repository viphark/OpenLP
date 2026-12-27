// Songs from and to other programs, and double songs (a phase of e2e_live.py after the editing checks, or by itself
// with E2E_ONLY=songfiles).
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, shotDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [], console_errors: [] };
const check = (name, ok) => { result.checks[name] = ok === true ? true : ok === undefined || ok === false ? false : ok; };
const file = (name, text) => ({ name, mimeType: 'application/octet-stream', buffer: Buffer.from(text, 'utf-8') });
const KHMER = 'ព្រះអង្គបើកផ្លូវ';
const usr = (n, title, words) => `[S A${n}]\nTitle=${title}\nAuthor=Okoro, Osinachi\nCopyright=2016 Integrity\nFields=Verse 1/tChorus 1\nWords=${words}\n`;

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, acceptDownloads: true });
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  page.on('pageerror', (e) => result.page_errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') result.console_errors.push(m.text().slice(0, 200)); });
  const waitFor = async (fn, ms = 10000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await page.waitForTimeout(100); }
    return false;
  };
  const api = (p) => page.evaluate((p) => window.AbundantLife.api(p), p);
  const post = (p, body) => page.evaluate(([p, b]) => window.AbundantLife.post(p, b), [p, body]);
  const songs = async () => (await api('/api/sunday-prep/songs')).songs;
  const shot = (name) => page.screenshot({ path: path.join(shotDir, 'songs-' + name + '.png') });
  const more = async (label) => { await page.click('#lib-more'); await page.locator('#menu .menu-item', { hasText: label }).click(); };
  const row = (title) => page.locator('.sf-row', { hasText: title }).first();

  try {
    await page.goto(base);
    await page.waitForSelector('#flow .flow-item', { timeout: 20000 });
    await page.locator('.tab[data-tab="songs"]').click();
    await page.locator('#lib-list .folder-row', { hasText: 'All songs' }).click();
    check('songs_listed', await waitFor(async () => (await page.locator('#lib-list .song-card').count()) > 0));
    const before = (await songs()).length;

    // the way in, and files that hold no songs
    await more('Import songs');
    check('says_how', (await page.locator('.sf-how li').count()) === 6);
    await shot('import-how');
    await page.setInputFiles('#sf-file', file('notes.xml', '<html/>'));
    check('not_songs', await waitFor(async () => /notes\.xml: no songs/.test(await page.innerText('#sf-say'))));
    await page.keyboard.press('Escape');
    check('escape_closes', await page.locator('#song-files').isHidden());

    // several files at once: new ones, one the library has, one that is there twice
    const have = (await songs()).find((s) => s.title === 'Way Maker');
    const known = await api('/api/sunday-prep/song-edit/' + have.id);
    const words = known.sections.map((s) => '<verse name="' + s.tag + '"><lines>' + s.text.split('\n').join('<br/>') + '</lines></verse>').join('');
    const first = usr(7115744, 'Mercy Song', 'Mercy like a river/nFlowing down to me/tSing of mercy/nEvery morning new');
    await page.setInputFiles('#lib-file', [file('mercy.usr', first), file('mercy again.usr', first),
      file('khmer.xml', '<song xmlns="http://openlyrics.info/namespace/2009/song"><properties><titles><title>' + KHMER + '</title></titles><themes><theme>From the other computer</theme></themes></properties><lyrics><verse name="v1"><lines>' + KHMER + '<br/>ព្រះអង្គគង់នៅទីនេះ</lines></verse></lyrics></song>'),
      file('way.xml', '<song xmlns="http://openlyrics.info/namespace/2009/song"><properties><titles><title>Way Maker (Live)</title></titles></properties><lyrics>' + words + '</lyrics></song>')]);
    check('found', await waitFor(async () => (await page.innerText('#sf-found')).includes('Found 4 songs')));
    check('new_ticked', await row('Mercy Song').locator('input').isChecked() && await row(KHMER).locator('input').isChecked());
    check('known_not_ticked', !(await row('Way Maker (Live)').locator('input').isChecked()) && (await row('Way Maker (Live)').innerText()).includes('Already here'));
    check('twice_not_ticked', !(await page.locator('.sf-row', { hasText: 'Twice in these files' }).locator('input').isChecked()));
    await row('Mercy Song').locator('.link-btn').click();
    check('words_shown', await waitFor(async () => (await row('Mercy Song').innerText()).includes('Every morning new')));
    check('button_counts', (await page.innerText('#sf-add')) === 'Add 2 songs');
    check('nothing_added_yet', (await songs()).length === before);
    check('no_stray_words', !/\b(null|undefined)\b/.test(await page.innerText('#song-files')));
    await shot('import-check');
    await page.check('#sf-own');
    await page.click('#sf-add');
    check('added', await waitFor(async () => (await songs()).length === before + 2));
    check('window_closed', await waitFor(() => page.locator('#song-files').isHidden()));
    const khmer = (await songs()).find((s) => s.title === KHMER);
    check('own_folder', khmer && khmer.folders.includes('From the other computer') && khmer.language === 'khmer');
    check('list_shows_it', await waitFor(async () => (await page.locator('#lib-list .song-card .name').allInnerTexts()).includes('Mercy Song')));

    // a double song, added on purpose, is found and tidied up
    await page.setInputFiles('#lib-file', [file('mercy.usr', first)]);
    await waitFor(() => page.locator('#sf-found').isVisible());
    check('now_known', (await row('Mercy Song').innerText()).includes('Already here'));
    await row('Mercy Song').locator('input').check();
    await page.click('#sf-add');
    check('double_added', await waitFor(async () => (await songs()).filter((s) => s.title === 'Mercy Song').length === 2));
    const [one, two] = (await songs()).filter((s) => s.title === 'Mercy Song').map((s) => s.id).sort((a, b) => a - b);
    await post('/api/sunday-prep/file-song', { id: two, folder: 'From the other computer', add: true });
    await waitFor(() => page.locator('#song-files').isHidden());
    await more('Find double songs');
    const group = page.locator('.sf-group', { hasText: 'Mercy Song' });
    check('double_found', await waitFor(async () => (await group.innerText()).includes('The same words')));
    await shot('double');
    await group.locator('.sf-tools .chip', { hasText: 'Keep the chosen one' }).click();
    check('one_left', await waitFor(async () => { const left = (await songs()).filter((s) => s.title === 'Mercy Song'); return left.length === 1 && left[0].id === one && left[0].folders.includes('From the other computer'); }));
    check('group_gone', await waitFor(async () => (await page.locator('.sf-group', { hasText: 'Mercy Song' }).count()) === 0));
    await page.click('#sf-close');
    await more('Bring back a deleted song');
    await page.locator('#menu .menu-item', { hasText: 'Mercy Song' }).first().click();
    check('brought_back', await waitFor(async () => (await songs()).filter((s) => s.title === 'Mercy Song').length === 2));
    await more('Find double songs');
    await waitFor(() => group.isVisible());
    await group.locator('.sf-tools .chip', { hasText: 'different' }).click();
    await waitFor(async () => (await group.count()) === 0);
    const groups = (await api('/api/sunday-prep/song-duplicates')).groups;
    check('different_remembered', !groups.some((g) => g.songs.some((s) => s.title === 'Mercy Song')));
    await page.click('#sf-close');

    // out, and in again: nothing is new
    await more('Export songs');
    await shot('export');
    const [zip] = await Promise.all([page.waitForEvent('download'), page.click('#sf-export')]);
    check('zip_name', zip.suggestedFilename() === 'All songs.zip' || zip.suggestedFilename());
    const saved = path.join(shotDir, 'All songs.zip');
    await zip.saveAs(saved);
    await page.click('#sf-close');
    await page.setInputFiles('#lib-file', saved);
    const total = (await songs()).length;
    check('all_come_back', await waitFor(async () => (await page.innerText('#sf-found')).includes('Found ' + total + ' songs')));
    check('all_known', (await page.locator('.sf-row input:checked').count()) === 0 || await page.locator('.sf-row:has(input:checked)').allInnerTexts());
    await page.click('#sf-close');
    const card = page.locator('#lib-list .song-card', { hasText: KHMER }).first();
    await card.click({ button: 'right' });
    await page.locator('#menu .menu-item', { hasText: 'Export song' }).click();
    await page.locator('.sf-choice', { hasText: 'plain text' }).click();
    const [text] = await Promise.all([page.waitForEvent('download'), page.click('#sf-export')]);
    await text.saveAs(path.join(shotDir, 'one.txt'));
    check('one_as_text', text.suggestedFilename() === KHMER + '.txt' && fs.readFileSync(path.join(shotDir, 'one.txt'), 'utf-8').includes('Verse 1'));
    await page.click('#sf-close');

    // a phone
    await page.setViewportSize({ width: 390, height: 800 });
    await page.evaluate(() => window.AbundantLife.control.importSongs([new File(['Phone Song\n\nVerse 1\nA very long line of words that goes on and on\n'], 'p.txt')]));
    await waitFor(() => page.locator('#sf-add').isVisible());
    check('fits_a_phone', await page.evaluate(() => { const b = document.querySelector('#song-files .find-box'); return b.scrollWidth <= b.clientWidth + 1 && b.getBoundingClientRect().right <= innerWidth; }));
    await shot('phone');
  } catch (e) { result.error = String((e && e.stack) || e); await shot('failed').catch(() => {}); }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
})();

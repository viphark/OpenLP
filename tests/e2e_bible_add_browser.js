// Bible window → Add a Bible… (run by e2e_live.py): a free Bible from a stand-in for eBible.org, one from a file, a file
// that isn't a Bible, a download that fails, and taking a Bible out.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, workDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [] };
const check = (name, ok) => { result.checks[name] = ok === true ? true : (ok || false); };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  page.on('pageerror', (e) => result.page_errors.push(String(e)));
  const waitFor = async (fn, what, ms = 20000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { try { const v = await fn(); if (v === true) return true; } catch (e) { /* again */ } await page.waitForTimeout(150); }
    result.notes['timeout_' + what] = true;
    return false;
  };
  const text = async (sel) => (await page.locator(sel).first().innerText()).trim();
  const has = (sel) => page.locator(sel).first().isVisible();
  const names = () => page.locator('#bible-version option').evaluateAll((all) => all.map((o) => o.value));
  const shot = (name) => page.screenshot({ path: path.join(workDir, name) });
  try {
    await page.goto(base);
    await waitFor(async () => (await page.locator('#conn').getAttribute('class')).includes('ok'), 'connected');
    await page.locator('.tab[data-tab="bibles"]').click();
    await waitFor(() => has('.bb-testament'), 'open');
    await page.locator('#bible-manage').click();
    check('list_shown', await waitFor(async () => (await page.locator('.bf-free').count()) === 4 && (await page.locator('.bf-have').count()) === 3, 'lists'));
    await shot('bible-add-list.png');

    // a download that fails says so, and the list stays
    await page.locator('.bf-free', { hasText: 'American Standard' }).locator('button').click();
    check('failed_download_explained', await waitFor(async () => (await text('#bf-say')).includes('HTTP 404') && await has('.bf-free'), 'failed'));

    // a free one: checked, then added and opened
    await page.locator('.bf-free', { hasText: 'Berean' }).locator('button').click();
    check('download_read', await waitFor(async () => (await text('#bf-found')).includes('the whole Old Testament and the whole New Testament: 31,680 verses'), 'read'));
    check('verse_shown', (await text('.bf-verse')).includes('John 3:16') && (await text('.bf-verse')).includes('Downloaded words'));
    check('filled_in', (await page.inputValue('#bf-name')) === 'Berean Standard Bible' && (await page.inputValue('#bf-copyright')) === 'Public domain');
    check('free_needs_no_tick', (await page.locator('#bf-allowed').count()) === 0 && await page.locator('#bf-add').isEnabled());
    await shot('bible-add-check.png');
    await page.locator('#bf-add').click();
    check('added_and_chosen', await waitFor(async () => (await page.inputValue('#bible-version')) === 'Berean Standard Bible' && !(await has('#bible-files')) && (await page.locator('.bb-book').count()) === 66, 'added'));
    await page.fill('#bible-search', 'Rom 8:28');
    await page.keyboard.press('Enter');
    check('verses_open', await waitFor(async () => (await text('.bb-verse.sel')).includes('Downloaded words of Romans 8 28.'), 'verse'));

    // from a file: something else first, then a Khmer one that needs its copyright line and the tick
    await page.locator('#bible-manage').click();
    check('free_one_marked_added', (await page.locator('.bf-free', { hasText: 'Berean' }).innerText()).includes('Added'));
    await page.setInputFiles('#bible-file', path.join(workDir, 'Not a Bible.txt'));
    check('not_a_bible_explained', await waitFor(async () => (await text('#bf-say')).length > 10 && await page.locator('#bf-say').evaluate((n) => n.classList.contains('bad')), 'not a bible'));
    await page.setInputFiles('#bible-file', path.join(workDir, 'Khmer test.xml'));
    check('file_read', await waitFor(async () => (await text('#bf-found')).includes('1 of 27 New Testament books: 1 verse.'), 'file') || await text('#bf-found'));
    check('needs_copyright_and_tick', await page.locator('#bf-add').isDisabled());
    await page.fill('#bf-copyright', 'Test text');
    check('still_needs_tick', await page.locator('#bf-add').isDisabled());
    await page.locator('#bf-allowed').check();
    await page.fill('#bf-name', 'kjv');  // the name of one already here
    await page.locator('#bf-add').click();
    check('same_name_refused', await waitFor(async () => (await text('#bf-say')).includes('already a Bible called'), 'same name'));
    check('typed_words_kept', (await page.inputValue('#bf-copyright')) === 'Test text' && await page.locator('#bf-allowed').isChecked());
    await page.fill('#bf-name', 'Khmer Test Bible');
    await page.locator('#bf-add').click();
    check('file_added', await waitFor(async () => (await page.inputValue('#bible-version')) === 'Khmer Test Bible', 'file added'));
    check('khmer_known', (await page.evaluate(async () => (await (await fetch('/api/sunday-prep/bible/versions')).json()).versions)).find((v) => v.name === 'Khmer Test Bible').lang === 'km');

    // taken out again: asked once more first
    await page.locator('#bible-manage').click();
    const row = page.locator('.bf-have', { hasText: 'Khmer Test Bible' });
    await row.locator('button').click();
    check('asks_first', (await row.innerText()).includes('Really remove it?') && (await names()).includes('Khmer Test Bible'));
    await row.locator('button').click();
    check('removed', await waitFor(async () => !(await names()).includes('Khmer Test Bible') && (await page.locator('.bf-have').count()) === 4, 'removed'));
    await page.keyboard.press('Escape');
    check('escape_back_to_bible', !(await has('#bible-files')) && await has('#bible'));
    await page.selectOption('#bible-version', 'ESV');
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator('#bible-manage').click();
    check('fits_a_phone', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await shot('bible-add-phone.png');
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

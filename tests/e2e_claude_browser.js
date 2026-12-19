// Drives the Ask Claude panel against a running OpenLP and a stand-in Claude API (see e2e_live.py).
// node e2e_claude_browser.js <base url> <result.json> <work folder>
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, workDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [], console_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => result.page_errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') result.console_errors.push(m.text()); });
  const api = (p) => page.evaluate(async (p) => (await fetch(p, { cache: 'no-store' })).json(), p);
  const waitFor = async (fn, what, ms = 10000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e); }
      await page.waitForTimeout(150);
    }
    return what + ': ' + JSON.stringify(last);
  };

  try {
    await page.goto(base);
    check('panel_on', await waitFor(async () => !(await page.locator('#claude').getAttribute('class')).includes('off'), 'panel on'));

    // Ask Claude
    await page.fill('#claude-input', 'How do I go back to the songs after the video?');
    await page.press('#claude-input', 'Enter');
    check('ask_answer', await waitFor(async () => (await page.locator('#claude-answer').innerText()).includes('BLANK') || await page.locator('#claude-answer').innerText(), 'answer'));
    await page.screenshot({ path: path.join(workDir, 'claude-ask.png') });

    // Set list -> service
    const before = (await api('/api/sunday-prep/service')).filter((i) => i.title === 'Way Maker').length;
    await page.click('[data-claude="setlist"]');
    await page.fill('#cd-text', 'way maker (E)\nOceans\nmade up');
    await page.click('#cd-primary');
    check('setlist_rows', await waitFor(async () => (await page.locator('#cd-result .cd-row').count()) === 3, 'rows'));
    check('setlist_unknown_id_dropped', (await page.locator('#cd-result input[data-id]').count()) === 1);
    check('setlist_button', (await page.locator('#cd-primary').innerText()).startsWith('ADD 1') || (await page.locator('#cd-primary').innerText()).startsWith('Add 1') || await page.locator('#cd-primary').innerText());
    await page.screenshot({ path: path.join(workDir, 'claude-setlist.png') });
    await page.click('#cd-primary');
    check('setlist_added', await waitFor(async () => (await api('/api/sunday-prep/service')).filter((i) => i.title === 'Way Maker').length === before + 1, 'added'));
    check('dialog_closed', await waitFor(async () => await page.locator('#claude-dialog').isHidden(), 'closed'));

    // Photo -> song
    await page.click('[data-claude="photo"]');
    await page.setInputFiles('#cd-file', path.join(workDir, 'template-images', 'Welcome to Sunday.png'));
    check('photo_text', await waitFor(async () => (await page.locator('#cd-text').inputValue()).includes('Amazing grace'), 'photo text'));
    await page.screenshot({ path: path.join(workDir, 'claude-photo.png') });
    await page.click('#cd-primary');
    check('photo_saved', await waitFor(async () => (await api('/api/sunday-prep/search/songs?text=Amazing')).length === 1, 'saved'));

    // Khmer draft
    await page.click('[data-claude="khmer"]');
    check('khmer_list', await waitFor(async () => (await page.locator('#cd-pick button', { hasText: 'Way Maker' }).count()) === 1, 'list'));
    await page.locator('#cd-pick button', { hasText: 'Way Maker' }).click();
    check('khmer_text', await waitFor(async () => (await page.locator('#cd-text').inputValue()).includes('ព្រះអង្គ'), 'khmer'));
    await page.screenshot({ path: path.join(workDir, 'claude-khmer.png') });
    await page.click('#cd-primary');
    check('khmer_saved', await waitFor(async () => await page.locator('#claude-dialog').isHidden(), 'khmer saved'));

    // Arrow keys don't change slides while the Claude window is open
    await page.click('[data-claude="setlist"]');
    const live = await api('/api/v2/controller/live-items');
    const index = (live.slides || []).findIndex((s) => s.selected);
    await page.locator('#cd-primary').focus();
    await page.keyboard.press('ArrowRight');
    await page.waitForTimeout(600);
    const after = await api('/api/v2/controller/live-items');
    check('keys_blocked_in_dialog', (after.slides || []).findIndex((s) => s.selected) === index);
    await page.keyboard.press('Escape');
    check('escape_closes', await page.locator('#claude-dialog').isHidden());
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();

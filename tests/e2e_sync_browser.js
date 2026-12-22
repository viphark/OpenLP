// The clicks of "Keep computers the same" (called by e2e_sync.py):
//   node e2e_sync_browser.js <live screen address> join <shared folder> <name> <services folder>
//   node e2e_sync_browser.js <live screen address> newer
const { chromium } = require('playwright');

(async () => {
  const [, , address, what, folder, name, services] = process.argv;
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  try {
    await page.goto(address);
    if (what === 'join') {
      await page.click('#settings-open');
      await page.click('#sync >> text=Set it up…');
      await page.click('#sync >> text=Another folder…');
      const parts = folder.split('/').filter(Boolean);
      const at = () => page.textContent('.sync-browse code');
      await page.waitForSelector('.sync-browse code');
      const step = async (selector) => {
        const before = await at();
        await page.click(selector);
        await page.waitForFunction((b) => document.querySelector('.sync-browse code').textContent !== b, before);
      };
      while (await at() !== '/') await step('.sync-browse >> text=↑ Up');
      for (const part of parts) await step(`.sync-folders button:text-is("${part}")`);
      await page.fill('[aria-label="This computer’s name"]', name);
      await page.fill('[aria-label="Folder for services on this computer"]', services);
      await page.click('.sync-go');
      await page.waitForSelector('#sync-state:has-text("In step")', { timeout: 30000 });
      await page.waitForSelector('#sync li:has-text("(this computer)")');
    } else {
      await page.click('#sync-chip:has-text("Newer version")');
      await page.click('text=Open the newer version');
      await page.waitForSelector('text=Opened the newer version');
      await page.waitForSelector('#flow >> text=Added at home');
    }
  } catch (e) {
    errors.push(e.message);
    await page.screenshot({ path: 'sync-browser-problem.png' }).catch(() => {});
  }
  console.log(JSON.stringify(errors));
  await browser.close();
  process.exit(errors.length ? 1 : 0);
})();

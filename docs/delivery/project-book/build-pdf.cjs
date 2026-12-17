// 在專案根目錄執行 node docs/delivery/project-book/build-pdf.cjs（先備妥 web 的依賴及 Playwright Chromium）。
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require(require.resolve('@playwright/test', {
  paths: [path.resolve(__dirname, '../../../web')],
}));

async function build() {
  const stem = path.join(__dirname, 'GraphVoice_專案介紹書');
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true });
    await page.emulateMedia({ media: 'print' });
    await page.goto(pathToFileURL(stem + '.html').href);
    await page.evaluate(() => document.fonts.ready);
    const errors = await page.evaluate(() => {
      const issues = [];
      document.querySelectorAll('article').forEach((sheet, index) => {
        const footer = sheet.querySelector('footer').getBoundingClientRect();
        const area = sheet.querySelector('main').getBoundingClientRect();
        for (const el of sheet.querySelectorAll('main > *, th, td, svg text')) {
          const box = el.getBoundingClientRect();
          if (box.bottom > footer.top - 4 || box.left < area.left - 1 || box.right > area.right + 1) {
            issues.push([index + 1, el.textContent.trim().slice(0, 30)]);
          }
        }
      });
      return issues;
    });
    if (errors.length) throw new Error('印刷版超出可用範圍 ' + JSON.stringify(errors));
    await page.pdf({ path: stem + '.pdf', printBackground: true, preferCSSPageSize: true,
      tagged: true, outline: true });
  } finally {
    await browser.close();
  }
}

build().catch(error => { console.error(error); process.exitCode = 1; });

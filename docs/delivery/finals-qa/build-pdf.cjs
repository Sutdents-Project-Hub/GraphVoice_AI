// Run from repo root: python3 docs/delivery/finals-qa/build.py && node docs/delivery/finals-qa/build-pdf.cjs
const path = require("path");
const { chromium } = require(path.join(__dirname, "../../../web/node_modules/@playwright/test"));
(async () => {
  const b = await chromium.launch(); const p = await b.newPage();
  await p.goto("file://" + path.join(__dirname, "GraphVoice_評審問答準備.html"));
  await p.pdf({ path: path.join(__dirname, "GraphVoice_評審問答準備.pdf"), format: "A4", printBackground: true, preferCSSPageSize: true,
    displayHeaderFooter: true, headerTemplate: "<span></span>",
    footerTemplate: '<div style="width:100%;text-align:center;font-size:8pt;color:#888"><span class="pageNumber"></span> / <span class="totalPages"></span></div>',
    margin: { top: "15mm", bottom: "16mm", left: "15mm", right: "15mm" } });
  await b.close();
})();

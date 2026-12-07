// Prints the user guide HTML to a Letter-size PDF in headless Chromium.
const { chromium } = require('playwright')
const path = require('path')
const [html, pdf] = process.argv.slice(2)
;(async () => {
  const browser = await chromium.launch()
  const page = await browser.newPage()
  await page.goto('file://' + path.resolve(html))
  await page.pdf({
    path: pdf, format: 'Letter', printBackground: true,
    margin: { top: '0.8in', bottom: '0.8in', left: '0.9in', right: '0.9in' },
    displayHeaderFooter: true, headerTemplate: '<span></span>',
    footerTemplate: '<div style="font-size:8pt;width:100%;text-align:center;color:#4d4a42;font-family:Georgia,serif">Bede setup and backup guide, page <span class="pageNumber"></span> of <span class="totalPages"></span></div>',
  })
  await browser.close()
})().catch((e) => { console.error(e); process.exit(1) })

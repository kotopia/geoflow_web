/* Synthetic template and mocked response: tests interaction, not tenant DB access. */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const assert = require('assert/strict');

(async () => {
  const browser = await chromium.launch({channel: process.env.CHROME_CHANNEL || undefined, headless: true, args: ['--no-sandbox']});
  const root = process.cwd(), fixture = path.join(root, 'artifacts/project-policy/design');
  try {
    for (const width of [1440, 390]) {
      const page = await browser.newPage({viewport: {width, height: 900}, acceptDownloads: true});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.route('**/*', async route => {
        const req = route.request(), url = new URL(req.url());
        if (url.hostname !== 'fixture.local') return route.abort();
        if (req.method() === 'POST') {
          const body = req.postData();
          if (body.includes('preview_gis_xlsx')) {
            return route.fulfill({status: 200, contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
              body: fs.readFileSync(path.join(fixture, 'design-estimate.xlsx'))});
          }
          assert(body.includes('design_data') && body.includes('preview_gis'));
          return route.fulfill({status: 200, contentType: 'application/json', body: fs.readFileSync(path.join(fixture,'result.json'))});
        }
        if (url.pathname === '/') return route.fulfill({status: 200, contentType: 'text/html; charset=utf-8', path: path.join(fixture,'index.html')});
        if (url.pathname.startsWith('/static/')) {
          const rel = url.pathname.slice(8), app = rel.split('/')[0], file = path.join(root, app, 'static', rel);
          if (fs.existsSync(file)) return route.fulfill({path: file});
        }
        return route.fulfill({status: 404, body: ''});
      });
      await page.goto('http://fixture.local/');
      await page.waitForSelector('#facilities select');
      await page.getByRole('button', {name:'산식 확인', exact:true}).click();
      await page.waitForFunction(() => document.getElementById('design-total').textContent.includes('11,000,000'));
      await page.getByRole('button', {name:'일위대가', exact:true}).click();
      await page.waitForSelector('#design-result-body table');
      await page.getByRole('button', {name:'설계 개요', exact:true}).click();
      assert.equal(await page.locator('[aria-label="시설물 종류"]').count(),3);
      assert.equal(await page.locator('[data-key=point_length]').inputValue(),'');
      assert.equal(await page.locator('[data-key^=review]').count(),0);
      await page.getByRole('button',{name:'작업 추가'}).first().click();
      assert.equal(await page.locator('[aria-label="작업 종류"]').count(),4);
      await page.getByRole('button',{name:'조사/탐사 삭제',exact:true}).click();
      assert.equal(await page.locator('[aria-label="작업 종류"]').count(),3);
      await page.locator('[data-tab=preview]').click();
      await page.getByRole('button', {name:'산식 확인', exact:true}).click();
      await page.waitForSelector('#design-result-body table');
      assert.equal(await page.locator('#design-result-body table').count(), 11);
      const downloaded = page.waitForEvent('download');
      await page.getByRole('button', {name:'Excel 출력', exact:true}).click();
      assert.equal((await downloaded).suggestedFilename(),'design-estimate.xlsx');
      await page.evaluate(() => { window.print = () => { window.testPrint = true; }; });
      await page.getByRole('button', {name:'인쇄 / PDF', exact:true}).click();
      await page.waitForFunction(() => window.testPrint);
      assert.equal(await page.locator('#design-print table').count(), 11);
      if (width === 1440) {
        await page.emulateMedia({media:'print'});
        await page.pdf({path:path.join(fixture,'print.pdf'),preferCSSPageSize:true});
        await page.emulateMedia({media:'screen'});
      }
      await page.locator('[data-tab=input]').click();
      await page.screenshot({path:path.join(fixture,width+'.png'),fullPage:true});
      const extent = await page.evaluate(() => ({width:innerWidth,scroll:document.documentElement.scrollWidth}));
      assert(extent.scroll <= extent.width + 2, JSON.stringify(extent));
      assert.equal(errors.length, 0, errors.join('\n'));
      console.log(width, extent, 'GIS design UI passed');
      await page.getByRole('button', {name:'시설물 추가'}).click();
      assert.equal(await page.locator('[aria-label="시설물 종류"]').count(),4);
      await page.getByRole('button',{name:'삭제',exact:true}).last().click();
      assert.equal(await page.locator('[aria-label="시설물 종류"]').count(),3);
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });

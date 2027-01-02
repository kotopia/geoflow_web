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
      await page.waitForFunction(() => document.getElementById('design-total').textContent.includes('11,100,000'));
      await page.getByRole('button', {name:'일위대가', exact:true}).click();
      await page.waitForSelector('#design-result-body table');
      await page.getByRole('button', {name:'설계 개요', exact:true}).click();
      assert.equal(await page.locator('#cut-unit').inputValue(), '100000');
      assert.deepEqual(await page.locator('#cut-unit option').evaluateAll(items => items.map(e => e.value)),
        ['1000','10000','100000','1000000']);
      const selected = page.locator('#facility-picker [aria-pressed=true]');
      assert.equal(await selected.count(),3);
      assert.equal(await page.locator('#point-land').isVisible(),false);
      await page.locator('[data-mode=auto]').click();
      assert.equal(await page.locator('#point-source').inputValue(),'road');
      await page.locator('[data-mode=manual]').click();
      await page.locator('#point-count').fill('7');
      assert.equal(await page.locator('#point-status').textContent(),'7점');
      await page.locator('[data-mode=none]').click();
      const terrain = page.locator('#map-terrain');
      await terrain.getByRole('button',{name:'교외지',exact:true}).click();
      await terrain.getByLabel('시가지 비율 입력',{exact:true}).fill('90.01');
      assert.match(await page.locator('#map-summary').textContent(),/9.99% 부족/);
      const slider = terrain.getByLabel('시가지 비율 조절',{exact:true});
      assert.equal(await slider.inputValue(),'90.01');
      await slider.press('ArrowRight');
      assert.equal(await terrain.getByLabel('시가지 비율 입력',{exact:true}).inputValue(),'90.02');
      await slider.press('ArrowLeft');
      await terrain.getByLabel('교외지 비율 입력',{exact:true}).fill('9.99');
      assert.match(await page.locator('#map-summary').textContent(),/100.00%/);
      assert.equal(await terrain.getByLabel('시가지 비율 입력',{exact:true}).inputValue(),'90.01');
      await terrain.getByRole('button',{name:'교외지',exact:true}).click();
      await terrain.getByLabel('시가지 비율 입력',{exact:true}).fill('100');
      assert.equal(await page.locator('[data-key^=review]').count(),0);
      await page.getByRole('button',{name:'작업 추가'}).first().click();
      assert.equal(await page.locator('[aria-label="작업 종류"]').count(),4);
      await page.getByRole('button',{name:'조사/탐사 삭제',exact:true}).click();
      assert.equal(await page.locator('[aria-label="작업 종류"]').count(),3);
      await page.locator('[data-tab=preview]').click();
      await page.getByRole('button', {name:'산식 확인', exact:true}).click();
      await page.waitForSelector('#design-result-body table');
      // Three facilities × (survey + two edits), plus one common map. No control points.
      assert.equal(await page.locator('#design-result-body .design-sheet').count(), 23);
      assert.equal(await page.locator('#design-result-body [data-section="일위대가"]').count(), 10);
      assert.equal(await page.locator('#design-result-body [data-section="basis"]').count(), 10);
      assert.equal(await page.locator('#design-result-body [data-section="일위대가"] tbody tr').count(), 160);
      assert.equal(await page.locator('#design-result-body table').count(), 28);
      assert.equal(await page.locator('#design-result-body [data-section="labor"] table').count(), 2);
      assert.equal(await page.locator('#design-result-body .reference').count(), 10);
      const downloaded = page.waitForEvent('download');
      await page.getByRole('button', {name:'Excel 출력', exact:true}).click();
      assert.equal((await downloaded).suggestedFilename(),'design-estimate.xlsx');
      await page.evaluate(() => { window.print = () => { window.testPrint = true; }; });
      await page.getByRole('button', {name:'인쇄 / PDF', exact:true}).click();
      await page.waitForFunction(() => window.testPrint);
      // Three facilities × (survey + two edits), plus one common map. No control points.
      assert.equal(await page.locator('#design-print .design-sheet').count(), 23);
      assert.equal(await page.locator('#design-print [data-section="일위대가"]').count(), 10);
      assert.equal(await page.locator('#design-print [data-section="basis"]').count(), 10);
      assert.equal(await page.locator('#design-print [data-section="일위대가"] tbody tr').count(), 160);
      assert.equal(await page.locator('#design-print table').count(), 28);
      assert.equal(await page.locator('#design-print [data-section="labor"] table').count(), 2);
      assert.equal(await page.locator('#design-print .reference').count(), 10);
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
      const gas=page.locator('#facility-picker').getByRole('button',{name:'가스'});
      await gas.click();
      assert.equal(await selected.count(),4);
      await gas.click();
      assert.equal(await selected.count(),3);
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { ChromeVisualBrowser, findChrome } from '../archify/bin/visual-check-browser.mjs';
import { createOwnedTempDirectory } from '../archify/renderers/shared/owned-temp-directory.mjs';
import { renderFile } from '../index.mjs';

const browserPath = findChrome();
const example = name => fileURLToPath(new URL('../examples/' + name, import.meta.url));

test('isolated Chromium: local HTML, no HTTP(S), Chinese labels, theme toggle and embedded table',
  { skip: !browserPath && 'No Chrome, Chromium or Edge detected' }, async () => {
    const tmp = createOwnedTempDirectory('archify-offline-test-');
    let browser;
    try {
      const diagram = path.join(tmp.path, 'only.html');
      fs.writeFileSync(diagram, (await renderFile(example('review.workflow.json'))).html);
      browser = new ChromeVisualBrowser(browserPath, { isolatedProcess: true });
      const session = await browser.sessionPromise;
      const send = (method, params = {}) => browser.cdp.send(method, params, session);
      const evaluate = async expression => {
        const response = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
        assert.equal(response.exceptionDetails, undefined);
        return response.result.value;
      };
      await send('Network.enable');
      await send('Network.setBlockedURLs', { urls: ['http://*', 'https://*'] });
      const metrics = await browser.inspect({ artifactPath: diagram, width: 1440, height: 900, theme: 'light' });
      assert.equal(metrics.diagramType, 'workflow');
      assert.equal(metrics.primaryLabelCheckStatus, 'checked');
      assert.deepEqual(metrics.primaryLabelCollisions, []);
      assert.equal(metrics.resolvedTheme, 'light');
      assert.equal(await evaluate('document.querySelector(".diagram-container svg").textContent.includes("核对网表")'), true);
      assert.equal(await evaluate('document.getElementById("btn-theme").click(); document.documentElement.dataset.theme'), 'dark');

      const page = path.join(tmp.path, 'guide.html');
      fs.writeFileSync(page, (await renderFile(example('review.archify.md'))).html);
      const loaded = browser.cdp.waitFor('Page.loadEventFired', session);
      await send('Page.navigate', { url: pathToFileURL(page).href });
      await loaded;
      assert.equal(await evaluate('document.querySelector("table").innerText.includes("违规清单")'), true);
      assert.equal(await evaluate('Array.from(document.querySelectorAll("svg")).some(s => s.textContent.includes("人工评审"))'), true);
    } finally {
      try { await browser?.close(); } finally { await tmp.cleanup(); }
    }
  });

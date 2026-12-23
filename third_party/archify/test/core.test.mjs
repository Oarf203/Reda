import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { render, renderFile, checkHtml, exportDiagram, types } from '../index.mjs';
import { generateViewer } from '../scripts/generate-viewer.mjs';
import { createOwnedTempDirectory } from '../archify/renderers/shared/owned-temp-directory.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const workflow = () => JSON.parse(read('examples/review.workflow.json'));

test('extracted source digests and viewer build match the snapshot', () => {
  const { files } = JSON.parse(read('UPSTREAM.json'));
  for (const [name, entry] of Object.entries(files)) {
    const bytes = fs.readFileSync(path.join(root, name));
    assert.equal(createHash('sha256').update(bytes).digest('hex'), entry.sha256, name);
  }
  generateViewer({ check: true });
});

test('all native schemas, compilers, layouts and output checks', async t => {
  const seen = new Set();
  const dir = path.join(root, 'archify/examples');
  for (const file of fs.readdirSync(dir).filter(f => f.endsWith('.json'))) {
    await t.test(file, async () => {
      const result = await renderFile(path.join(dir, file));
      seen.add(result.type);
      assert.equal(result.report.ok, true);
      if (result.type !== 'explainer') {
        assert.equal(result.layout.diagram_type, result.type);
        assert.match(result.html, /archify-software-notices/);
        assert.match(await exportDiagram(result, 'svg'), /<svg xmlns=/);
        assert.ok(JSON.parse(await exportDiagram(result, 'excalidraw')).elements.length > 0);
        assert.doesNotMatch(result.html, /<script\b[^>]*\bsrc\s*=/i);
      }
    });
  }
  assert.deepEqual(seen, new Set(types));
});

test('中文流程图可导出静态 SVG 和可编辑 Excalidraw，且不改写输入', async () => {
  const spec = workflow();
  const result = await render(spec);
  assert.deepEqual(spec, workflow());
  assert.equal(result.layout.nodes.length, spec.nodes.length);
  assert.equal(result.layout.edges.length, spec.edges.length);
  assert.match(result.html, /人工评审/);
  const svg = await exportDiagram(result, 'svg', { theme: 'dark' });
  assert.match(svg, /<svg xmlns="http:\/\/www.w3.org\/2000\/svg"/);
  assert.match(svg, /data-theme="dark"/);
  assert.doesNotMatch(svg, /<script\b/i);
  assert.match(svg, /核对网表/);
  const scene = JSON.parse(await exportDiagram(result, 'excalidraw'));
  assert.equal(scene.type, 'excalidraw');
  assert.ok(scene.elements.some(el => el.type === 'text' && el.text.includes('核对网表')));
});

test('Markdown 说明页保留表格和同目录引用的工作流', async () => {
  const result = await renderFile(path.join(root, 'examples/review.archify.md'));
  assert.equal(result.type, 'explainer');
  assert.match(result.html, /<table\b/);
  assert.match(result.html, /<svg\b/);
  assert.match(result.html, /检查连接差异/);
  await assert.rejects(exportDiagram(result, 'svg'), /native diagrams/);
});

test('reject unsupported type, schema errors, broken references, remote marks and invalid HTML', async () => {
  await assert.rejects(render({ diagram_type: '../shared' }), /Unsupported diagram_type/);
  for (const [code, mutate] of [
    ['schema/required', spec => delete spec.meta.title],
    ['workflow/unknown-edge-endpoint', spec => { spec.edges[1].to = 'missing'; }],
    ['workflow/duplicate-node-id', spec => { spec.nodes[1].id = 'draft'; }],
    ['brand/offline', spec => { spec.nodes[0].brand = { url: 'https://example.invalid/logo', sha256: 'a'.repeat(64) }; }],
  ]) {
    const input = workflow();
    mutate(input);
    await assert.rejects(render(input), error => error.archifyDiagnostics?.some(d => d.code === code));
  }
  assert.equal(checkHtml('<html><body>not a diagram</body></html>').ok, false);
});

test('overlapping invocations isolate layout and locale data', async () => {
  const specs = ['first-view', 'second-view'].map((title, i) => {
    const doc = workflow();
    doc.meta.title = title;
    doc.meta.locale = i ? 'zh-CN' : 'en';
    return doc;
  });
  const [first, second] = await Promise.all(specs.map(s => render(s)));
  assert.match(first.html, /first-view/);
  assert.doesNotMatch(first.html, /second-view/);
  assert.match(second.html, /second-view/);
  assert.doesNotMatch(second.html, /first-view/);
});

test('CLI works outside its own directory; failure never replaces an existing file', async () => {
  const tmp = createOwnedTempDirectory('archify-cli-test-');
  try {
    const run = () => spawnSync(process.execPath, [path.join(root, 'cli.mjs'), 'render', '草稿.json', '输出 1.html'],
      { cwd: tmp.path, encoding: 'utf8', windowsHide: true });
    const input = path.join(tmp.path, '草稿.json');
    const target = path.join(tmp.path, '输出 1.html');
    fs.writeFileSync(input, 'not-json');
    assert.notEqual(run().status, 0);
    assert.equal(fs.existsSync(target), false);
    fs.writeFileSync(input, '\uFEFF' + JSON.stringify(workflow()));
    const result = run();
    assert.equal(result.status, 0, result.stderr);
    assert.equal(JSON.parse(result.stdout).ok, true);
    assert.equal(checkHtml(fs.readFileSync(target, 'utf8')).ok, true);
    assert.equal(fs.existsSync(path.join(tmp.path, 'review.html')), false);
    fs.writeFileSync(target, 'keep-me');
    assert.notEqual(run().status, 0);
    assert.equal(fs.readFileSync(target, 'utf8'), 'keep-me');
  } finally { await tmp.cleanup(); }
});

test('headless analysis: real dependency cycles; Java and Kotlin source reads', async () => {
  const { analyze } = await import('../analysis.mjs');
  const cases = {
    py: { 'alpha.py': 'import beta\n', 'beta.py': 'import alpha\n' },
    ts: { 'alpha.ts': "import { b } from './beta'; export const a = () => b();",
          'beta.ts': "import { a } from './alpha'; export const b = () => a();" },
    java: { 'Hello.java': 'public class Hello { public void run() {} }' },
    kotlin: { 'hello.kt': 'package hello\nfun hello() = 1' },
  };
  for (const [language, files] of Object.entries(cases)) {
    const tmp = createOwnedTempDirectory('archify-analysis-test-');
    try {
      for (const [name, code] of Object.entries(files)) fs.writeFileSync(path.join(tmp.path, name), code);
      const { graph, findings, adapter } = analyze(tmp.path, { language });
      assert.equal(adapter, language);
      assert.equal(graph.modules.length, Object.keys(files).length);
      if (language === 'py' || language === 'ts') {
        assert.equal(graph.edges.length, 2);
        assert.ok(findings.diagnostics.some(d => d.code === 'coupling/import-cycle'));
      }
    } finally { await tmp.cleanup(); }
  }
});

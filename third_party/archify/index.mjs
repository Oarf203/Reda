// Local library boundary. The vendor renderers and their HTML checker run unchanged.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createOwnedTempDirectory } from './archify/renderers/shared/owned-temp-directory.mjs';
import { withRendererContext } from './archify/renderers/shared/renderer-context.mjs';
import { withIsolatedDiagnosticRecording } from './archify/renderers/shared/diagnostics.mjs';
import { checkRenderOutputHtml as checkHtml } from './archify/scripts/check-render-output.mjs';

export { checkHtml };
export const types = Object.freeze([
  'architecture', 'workflow', 'sequence', 'dataflow', 'lifecycle',
  'erd', 'class', 'tree', 'timeline', 'waterfall', 'explainer',
]);

// Never let a caller's process-wide Archify output paths or prepared bundles
// override this invocation. Each render owns its input, layout and HTML.
async function nativeDiagram(type, text, repoRoot) {
  const url = new URL('./archify/renderers/' + type + '/render-' + type + '.mjs', import.meta.url);
  const renderer = await import(url.href);
  const stage = createOwnedTempDirectory('archify-core-');
  try {
    const input = path.join(stage.path, 'input.json');
    const output = path.join(stage.path, 'output.html');
    const layoutPath = path.join(stage.path, 'layout.json');
    fs.writeFileSync(input, text, { flag: 'wx' });
    const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^ARCHIFY_/i.test(key)));
    env.ARCHIFY_DIAGNOSTIC_FORMAT = 'json';
    env.ARCHIFY_LAYOUT_REPORT_PATH = layoutPath;
    if (repoRoot) env.ARCHIFY_REPO_ROOT = repoRoot;
    const sink = { write() {} };
    const context = {
      argv: [process.execPath, fileURLToPath(url), input, output],
      env, cwd: () => stage.path, stdout: sink, stderr: sink,
    };
    await withRendererContext(context, () => renderer.renderFile());
    const layout = JSON.parse(fs.readFileSync(layoutPath, 'utf8'));
    if (layout.ok === false) {
      throw Object.assign(new Error('Layout rejected.'), { diagnostics: layout.diagnostics });
    }
    return { html: fs.readFileSync(output, 'utf8'), layout };
  } finally {
    await stage.cleanup();
  }
}

async function explainer(text, inputPath, repoRoot, pageDirectory) {
  const { prepareExplainer, assertPreparedDependencies } = await import('./archify/explainer/prepare.mjs');
  const { renderExplainer } = await import('./archify/explainer/render.mjs');
  const bundle = await prepareExplainer(text, { inputPath, repoRoot });
  const html = renderExplainer(bundle.document, { ...bundle, preparedBundle: bundle, pageDirectory });
  assertPreparedDependencies(bundle);
  return { html, layout: null, warnings: bundle.diagnostics };
}

async function build(text, type, inputPath, options) {
  // Whitelist before constructing an import URL from authored data.
  if (!types.includes(type)) throw new TypeError('Unsupported diagram_type. Expected: ' + types.join(', '));
  const repoRoot = options.repoRoot ? path.resolve(options.repoRoot) : undefined;
  const pageDirectory = path.resolve(options.pageDirectory ?? path.dirname(inputPath));
  const recorded = [];
  return withIsolatedDiagnosticRecording(async () => {
    const { html, layout, warnings } = type === 'explainer'
      ? await explainer(text, inputPath, repoRoot, pageDirectory)
      : await nativeDiagram(type, text, repoRoot);
    const report = checkHtml(html);
    if (!report.ok) {
      throw Object.assign(new Error('Generated HTML failed Archify checks.'), {
        report, diagnostics: report.diagnostics,
      });
    }
    const diagnostics = [...recorded, ...(warnings ?? []), ...(report.diagnostics ?? [])];
    return { type, html, layout, report, diagnostics };
  }, { capture: true, diagnostics: recorded });
}

// No public file is written. Object input is JSON, not executable JS or a path.
export function render(spec, options = {}) {
  const text = JSON.stringify(spec);
  return build(text, spec?.diagram_type, path.resolve(options.baseDir ?? '.', 'input.json'), options);
}

export async function renderFile(file, options = {}) {
  const input = path.resolve(file);
  const text = fs.readFileSync(input, 'utf8').replace(/^\uFEFF/, '');
  const type = /\.archify\.md$/i.test(input) ? 'explainer' : JSON.parse(text)?.diagram_type;
  return build(text, type, input, options);
}

// Convert the very same checked HTML; do not rerun a potentially different layout.
export async function exportDiagram({ type, html }, format, { theme = 'light' } = {}) {
  if (format === 'html') return html;
  if (!types.includes(type) || type === 'explainer') throw new TypeError('Only native diagrams support standalone graphics.');
  if (format === 'svg') {
    const { extractCanonicalSvg, bakeSvg, assertCamoSafeSvg } = await import('./archify/renderers/shared/svg-bake.mjs');
    const svg = bakeSvg(extractCanonicalSvg(html), { theme, diagramType: type });
    assertCamoSafeSvg(svg);
    return svg;
  }
  if (format === 'excalidraw') {
    const { svgToExcalidraw } = await import('./archify/renderers/shared/excalidraw-export.mjs');
    return JSON.stringify(svgToExcalidraw(html, { type, theme }), null, 2) + '\n';
  }
  throw new TypeError('Expected html, svg or excalidraw.');
}

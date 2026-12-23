#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { resolveOutputPath } from './archify/renderers/shared/output-path.mjs';
import { writeStoryOutput } from './archify/story/output.mjs';

const usage = `Archify 本地核心 · 不自动覆盖已有文件
  node cli.mjs render   <输入.json|输入.archify.md> <输出.html|输出.svg|输出.excalidraw> [light|dark]
  node cli.mjs validate <输入.json|输入.archify.md>
  node cli.mjs check    <已生成的页面.html>
  node cli.mjs analyze  <源码目录> <输出.json> [ts|py|java|kotlin|go|rust|c|cpp]`;

function publish(target, extension, content, inputPaths) {
  const guard = () => resolveOutputPath({ requestedOutput: target, requiredExtension: extension, inputPaths });
  const { outputPath } = guard();
  if (fs.existsSync(outputPath)) throw new Error('文件已存在，请换一个输出路径：' + outputPath);
  const { bytes, sha256 } = writeStoryOutput(outputPath, content, guard, {
    createOnly: true, codePrefix: 'core', outputLabel: 'Archify Core',
  });
  return { output: outputPath, bytes, sha256 };
}

async function main(args) {
  const [command, input, target, option] = args;
  if (!command || command === '--help' || command === '-h') return console.log(usage);
  if (!input || args.length > 4) throw new Error(usage);
  if (command === 'analyze') {
    if (!target || path.extname(target).toLowerCase() !== '.json') throw new Error(usage);
    const { analyze } = await import('./analysis.mjs');
    const result = analyze(input, { language: option });
    const facts = result.facts, scope = facts.languageScope ?? {};
    const coverage = {
      files: facts.files.length, parseErrors: facts.parse_errors?.length ?? 0,
      unparsedUnits: (scope.build?.units ?? []).filter(unit => unit.status !== 'parsed').length,
      excludedFiles: scope.excludedFiles?.length ?? 0, missingModules: scope.missingModules?.length ?? 0,
    };
    const partial = !coverage.files || coverage.parseErrors || coverage.unparsedUnits ||
      coverage.excludedFiles || coverage.missingModules;
    // Reda publishes a report, not a copy of the source tree. Paths and diagnostics
    // may still be sensitive. The in-memory analysis API retains full source facts.
    const report = { ...result, coverage, status: partial ? 'partial' : 'analyzed' };
    const output = publish(target, '.json', JSON.stringify(report,
      (key, value) => key === 'sourceText' ? undefined : value, 2) + '\n', []);
    return { ok: !partial, status: report.status, coverage, unresolved: facts.unresolved,
      adapter: result.adapter, modules: result.graph.modules.length,
      edges: result.graph.edges.length, findings: result.findings.summary, ...output };
  }
  const { renderFile, checkHtml, exportDiagram } = await import('./index.mjs');
  if (command === 'check' && args.length === 2) {
    const report = checkHtml(fs.readFileSync(input, 'utf8'), { file: path.resolve(input) });
    if (!report.ok) process.exitCode = 1;
    return report;
  }
  if (command === 'validate' && args.length === 2) {
    const { type, report, diagnostics } = await renderFile(input);
    return { ok: true, type, diagnostics, report };
  }
  if (command !== 'render' || !target) throw new Error(usage);
  const extension = path.extname(target).toLowerCase();
  if (!['.html', '.svg', '.excalidraw'].includes(extension)
      || (option !== undefined && (extension === '.html' || !['light', 'dark'].includes(option)))) {
    throw new Error(usage);
  }
  const result = await renderFile(input, { pageDirectory: path.dirname(path.resolve(target)) });
  const content = await exportDiagram(result, extension.slice(1), { theme: option });
  const output = publish(target, extension, content, [path.resolve(input)]);
  return { ok: true, type: result.type, diagnostics: result.diagnostics, ...output };
}

try {
  const receipt = await main(process.argv.slice(2));
  if (receipt) console.log(JSON.stringify(receipt, null, 2));
} catch (error) {
  const diagnostics = error.archifyDiagnostics ?? error.diagnostics;
  const failed = error.report?.checks?.filter(check => !check.ok);
  console.error(JSON.stringify({ ok: false, error: error.message, diagnostics, failed,
    issues: error.report?.composition?.issues }, null, 2));
  process.exitCode = 1;
}

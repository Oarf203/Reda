// Optional, headless analysis. No server or project code is launched here.
import path from 'node:path';
import { loadConfig, extractFacts, buildGraph, evaluateGraph } from './archify/modules/code-analysis/lib/analysis.mjs';

export function analyze(directory, { language, configFile } = {}) {
  const root = path.resolve(directory);
  const config = loadConfig(configFile ? path.resolve(configFile) : null);
  if (config.typescript?.sdk && config.typescript.sdk !== 'bundled') {
    throw new TypeError('Use the bundled TypeScript SDK in this local extraction.');
  }
  if (language === 'c' || language === 'cpp') {
    config.cpp = { compileCommands: 'compile_commands.json', ...config.cpp };
  }
  // The bundled Rust parser is a Cargo helper. Never fetch crates for a local check.
  config.rust = { ...config.rust, offline: true };
  const { adapter, facts, otherLanguages } = extractFacts(root, { language, config });
  const graph = buildGraph(facts, config);
  const findings = evaluateGraph(graph, config, facts, { root });
  return { adapter, otherLanguages, facts, graph, findings };
}

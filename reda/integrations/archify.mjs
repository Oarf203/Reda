// Desktop worker. No input paths, repository analysis, explainer or live WebView.
import {render, exportDiagram, checkHtml} from '../../third_party/archify/index.mjs';

try {
  let input = '';
  process.stdin.setEncoding('utf8');
  for await (const chunk of process.stdin) {
    input += chunk;
    if (input.length > 65536) throw Error('图解输入过大');
  }
  const {spec, format} = JSON.parse(input);
  if (!['architecture', 'workflow'].includes(spec.diagram_type)) throw Error('不支持该图解类型');
  const result = await render(spec);
  let output = await exportDiagram(result, format);
  if (format === 'html') {
    // Standalone export only. Keep the built-in viewer, not remote resources.
    const policy = "default-src 'none'; base-uri 'none'; form-action 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:";
    const head = '<head>';
    if (!output.includes(head)) throw Error('图解缺少页面头');
    output = output.replace(head, head + '<meta http-equiv="Content-Security-Policy" content="' + policy + '">');
    if (!checkHtml(output).ok) throw Error('导出页面未通过结构检查');
  }
  if (Buffer.byteLength(output) > 4 * 1024 * 1024) throw Error('图解超出 4 MiB，请拆分');
  process.stdout.write(output);
} catch (error) {
  const diagnostics = error.archifyDiagnostics ?? error.diagnostics ?? [];
  const detail = diagnostics.find(item => item.severity === 'error') ?? diagnostics[0];
  const message = [detail?.code, detail?.message || error.message].filter(Boolean).join(' · ');
  process.stderr.write(message.slice(0, 360));
  process.exitCode = 1;
}

// 在仓库根目录运行 node tests/ui/test-understanding.mjs。仅加载本地 UI，所有回执均在内存中合成。
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Script } from 'node:vm';

const html = readFileSync(new URL('../../ui/index.html', import.meta.url), 'utf8');
const script = new Script(readFileSync(new URL('../../ui/engineering/understanding.js', import.meta.url), 'utf8'),
  { filename: 'ui/engineering/understanding.js' });

// 只模拟本面板实际使用的 DOM。下拉框记录选中的节点，支持先插入 option 再赋值。
class Element {
  children = [];
  className = '';
  disabled = false;
  checked = false;
  hidden = false;
  open = false;
  #attrs = new Map();
  #text = '';
  #value = '';
  #selected;

  constructor(tag, namespaceURI) {
    this.tag = tag;
    this.namespaceURI = namespaceURI;
  }
  get textContent() { return this.#text + this.children.map(n => n.textContent).join(''); }
  set textContent(text) { this.replaceChildren(); this.#text = String(text); }
  set innerHTML(_) { assert.fail('来自资料的文本不应作为 HTML 解析'); }
  setAttribute(key, value) {
    if (key === 'class') this.className = String(value);
    else this.#attrs.set(key, String(value));
  }
  getAttribute(key) { return key === 'class' ? this.className : this.#attrs.get(key) ?? null; }
  get value() { return this.tag === 'select' ? this.#selected?.value ?? '' : this.#value; }
  set value(value) {
    if (this.tag === 'select') this.#selected = this.children.find(n => n.value === String(value));
    else this.#value = String(value);
  }
  append(node) {
    if (this.tag === 'select' && !this.children.length) this.#selected = node;
    this.children.push(node);
  }
  replaceChildren() {
    this.#text = '';
    this.#selected = undefined;
    this.children = [];
  }
  showModal() { this.open = true; }
  close() { this.open = false; this.onclose(); }
  click() { if (!this.disabled) return this.onclick(); }
  select(value) {
    assert.equal(this.hidden, false, '不能切换隐藏的下拉框');
    assert.ok(this.children.some(n => n.value === value), '缺少选项 ' + value);
    this.value = value;
    this.onchange?.();
  }
  input(value) { this.value = value; this.oninput(); }
}

function all(root, tag) {
  return root.children.flatMap(n => n.tag === tag ? [n, ...all(n, tag)] : all(n, tag));
}
function button(root, label) {
  const matches = all(root, 'button').filter(n => n.textContent === label);
  assert.equal(matches.length, 1, '应有唯一按钮 ' + label);
  return matches[0];
}
const values = select => select.children.map(n => n.value);
const focused = (root, tag) => all(root, tag).filter(n => n.className === 'focus');
const paths = root => all(root, 'path').map(n => n.getAttribute('d')).filter(Boolean);
const dots = root => all(root, 'circle').map(n => [n.getAttribute('cx'), n.getAttribute('cy')]);

function panel(t, ...replies) {
  // 从真实页面提取面板控件和静态选项，不加载其他脚本、样式或桌面文件选择器。
  const nodes = new Map();
  for (const match of html.matchAll(/<(\w+)\b[^>]*\sid="(open-understanding|understanding|uz-[\w-]+)"[^>]*>/g)) {
    const [start, tag, id] = match;
    const node = new Element(tag);
    assert.ok(!nodes.has(id), '控件 ID 重复 ' + id);
    nodes.set(id, node);
    if (tag !== 'select') continue;
    const body = html.slice(match.index + start.length, html.indexOf('</select>', match.index));
    for (const [, value] of body.matchAll(/<option\b[^>]*\svalue="([^"]*)"/g)) {
      const option = new Element('option');
      option.value = value;
      node.append(option);
    }
  }
  const document = {
    getElementById: id => nodes.get(id) ?? null,
    createElement: tag => new Element(tag),
    createElementNS: (ns, tag) => new Element(tag, ns),
  };
  const calls = [];
  async function invoke(action, project, stage, artifact) {
    const index = calls.length;
    calls.push({ action, project, stage, artifact });
    const reply = await replies[index];
    if (reply instanceof Error) throw reply;
    return JSON.parse(JSON.stringify(reply));
  }
  // 在 UI 的 try/catch 之外核对调用，避免把意外调用误认作预期的文件错误。
  t.after(() => {
    assert.equal(calls.length, replies.length, '每轮文件选择只能发出一次请求，本地操作不得调用宿主');
    for (const { action, project, stage, artifact } of calls) {
      assert.deepEqual([action, project, stage], ['understand', '', '']);
      assert.deepEqual(Object.keys(JSON.parse(artifact)).sort(), ['mode', 'ocr', 'query']);
    }
  });
  script.runInNewContext({ document, invoke }, { timeout: 1000 });
  const dialog = nodes.get('understanding'), open = nodes.get('open-understanding');
  assert.equal(dialog.open, false);
  open.click();
  assert.equal(dialog.open, true);
  assert.equal(calls.length, 0);
  const controls = [...nodes].filter(([id]) => id.startsWith('uz-'));
  return { dialog, open, calls, ...Object.fromEntries(controls.map(([id, n]) => [id.slice(3), n])) };
}

const source = (id, kind, name) => ({ id, kind, name, sha256: id.slice(1).repeat(64) });
// 与桌面回执一致，主来源图元仅在顶层出现，副来源独立保存在 observations 中。
function report(fields = {}) {
  return {
    sources: [source('s1', 'vector', '对照.svg'), source('s2', 'native', '主图.eprj3')],
    primary: ['s2'],
    parts: [
      { ref: 'U7', value: '驱动', page: 'A', x: 0, y: 2 },
      { ref: 'R9', value: '47k', page: 'B', x: 11, y: 12 },
    ],
    pins: [{ ref: 'U7', pin: '3', net: 'SIG' }, { ref: 'R9', pin: '1', net: 'SIG' }],
    segments: [
      { page: 'A', a: [0, 2], b: [5, 2], net: 'SIG' },
      { page: 'B', a: [11, 12], b: [21, 12], net: 'SIG' },
    ],
    observations: { s2: {}, s1: {
      parts: [{ ref: 'C6', value: '22n', page: 'B', x: 50, y: 60 }],
      pins: [{ ref: 'C6', pin: '2', net: 'AUX' }],
      segments: [{ page: 'B', a: [50, 60], b: [51, 60], net: 'AUX' }],
    } },
    tracks: [], blocks: [], semantic: { domains: [], review: [] },
    manual: null, comparisons: [], claims: [], issues: [], experiments: [],
    conflicts: { blockers: [] }, stats: { elapsed_ms: 17, external_calls: 0 },
    authorized: false, release: false, ...fields,
  };
}

test('文件选择只发送分析选项，等待时禁用重复请求，优先显示主来源', async t => {
  const pending = Promise.withResolvers();
  const ui = panel(t, pending.promise);
  const done = ui.choose.click();
  assert.equal(ui.choose.disabled, true);
  assert.match(ui.status.textContent, /请选择本地文件/);
  ui.choose.click();
  assert.equal(ui.calls.length, 1);
  assert.deepEqual(JSON.parse(ui.calls[0].artifact), { mode: 'schematic', ocr: false, query: '' });
  pending.resolve(report({ conflicts: { blockers: ['a', 'b'] } }));
  await done;
  assert.equal(ui.choose.disabled, false);
  assert.match(ui.status.textContent, /仅供复核.*2 项待处理.*17 ms.*外部调用 0 次/);
  assert.deepEqual(values(ui.source), ['s1', 's2']);
  assert.equal(ui.source.value, 's2');
  assert.match(ui.detail.textContent, /主图\.eprj3.*native.*SHA-256 2{64}/);
  assert.equal(ui.view.value, 'diagram');
  assert.deepEqual(values(ui.page), ['A', 'B']);
  assert.equal(ui.page.value, 'A');
  const [svg] = all(ui.content, 'svg');
  assert.equal(svg.namespaceURI, 'http://www.w3.org/2000/svg');
  assert.match(svg.getAttribute('aria-label'), /示意图/);
  assert.deepEqual(dots(ui.content), [['0', '2']]);
  assert.deepEqual(paths(ui.content), ['M0 2L5 2']);
});

test('同源筛选、点击图元和引脚联动，切页和切视图保留网络，取消选择解除高亮', async t => {
  const ui = panel(t, report());
  await ui.choose.click();
  ui.search.input('  sig  ');
  assert.deepEqual(all(ui.list, 'button').map(n => n.textContent), ['U7 · 3 · SIG', 'R9 · 1 · SIG']);
  ui.search.input('');
  all(ui.content, 'circle')[0].click();
  assert.match(ui.detail.textContent, /U7 · 驱动/);
  assert.equal(focused(ui.content, 'path')[0].getAttribute('d'), 'M0 2L5 2');
  button(ui.detail, 'U7 · 3 · SIG').click();
  assert.ok(focused(ui.list, 'button').includes(button(ui.list, 'R9 · 47k')));
  ui.page.select('B');
  assert.deepEqual(dots(ui.content), [['11', '12']]);
  assert.deepEqual(paths(ui.content), ['M11 12L21 12']);
  assert.equal(focused(ui.content, 'circle').length, 1);
  ui.view.select('proof');
  assert.equal(ui.page.hidden, true);
  assert.equal(all(ui.content, 'svg').length, 0);
  ui.view.select('diagram');
  assert.equal(ui.source.value, 's2');
  assert.equal(ui.page.value, 'B');
  assert.equal(focused(ui.content, 'path')[0].getAttribute('d'), 'M11 12L21 12');
  button(ui.detail, '取消选择').click();
  assert.equal(focused(ui.list, 'button').length, 0);
  // 允许保留空的 SVG 路径，但原有线段必须仍在，且已取消高亮。
  assert.deepEqual(paths(ui.content), ['M11 12L21 12']);
  assert.ok(focused(ui.content, 'path').every(n => !n.getAttribute('d')));
  assert.equal(focused(ui.content, 'circle').length, 0);
  assert.doesNotMatch(ui.detail.textContent, /取消选择/);
});

test('切换主副来源时仅绘制当前来源，重名图页不混用对象、线段或来源摘要', async t => {
  const ui = panel(t, report());
  await ui.choose.click();
  ui.source.select('s1');
  assert.deepEqual(values(ui.page), ['B']);
  assert.deepEqual(dots(ui.content), [['50', '60']]);
  assert.deepEqual(paths(ui.content), ['M50 60L51 60']);
  assert.match(ui.detail.textContent, /对照\.svg.*SHA-256 1{64}/);
  assert.doesNotMatch(ui.list.textContent + ui.detail.textContent, /U7|R9|SIG|主图/);
  button(ui.list, 'C6 · 2 · AUX').click();
  assert.equal(focused(ui.content, 'path')[0].getAttribute('d'), 'M50 60L51 60');
  button(ui.detail, '取消选择').click();
  ui.source.select('s2');
  assert.equal(ui.page.value, 'B');
  assert.deepEqual(dots(ui.content), [['11', '12']]);
  assert.deepEqual(paths(ui.content), ['M11 12L21 12']);
  assert.doesNotMatch(ui.list.textContent + ui.detail.textContent, /C6|AUX|对照\.svg/);
});

test('PCB 走线按层绘制，切回同源原理图不混入板上位置', async t => {
  const data = report({ tracks: [
    { layer: 'top', a: [1, 1], b: [4, 1], net: 'SIG' },
    { layer: 'bottom', a: [4, 1], b: [4, 9], net: 'GND' },
  ] });
  data.parts.push({ ref: 'J1', layer: 'bottom', x: 4, y: 9 });
  const ui = panel(t, data);
  await ui.choose.click();
  assert.equal(ui.view.value, 'pcb');
  assert.deepEqual(values(ui.page), ['top', 'bottom']);
  assert.deepEqual(paths(ui.content), ['M1 1L4 1']);
  assert.deepEqual(dots(ui.content), []);
  ui.page.select('bottom');
  assert.deepEqual(paths(ui.content), ['M4 1L4 9']);
  assert.deepEqual(dots(ui.content), [['4', '9']]);
  ui.view.select('diagram');
  assert.deepEqual(values(ui.page), ['A', 'B']);
  assert.deepEqual(dots(ui.content), [['0', '2']]);
});

test('多张 PCB 照片分别读取 point，丢弃非法坐标，无定位点时显示空态', async t => {
  const data = report({
    sources: ['s1', 's2', 's3'].map(id => source(id, 'raster', id + '.png')),
    primary: ['s1'], parts: [], pins: [], segments: [],
    observations: {
      s1: { mode: 'pcb', locations: [{ kind: 'pad', point: [0, 8] }] },
      s2: { mode: 'pcb', locations: [{ point: [12, 30] }, { point: ['3', 4] }, { point: [1] }] },
      s3: { mode: 'pcb', locations: [{ point: [null, 0] }, {}] },
    },
  });
  const ui = panel(t, data);
  ui.mode.select('pcb');
  ui.ocr.checked = true;
  await ui.choose.click();
  assert.deepEqual(JSON.parse(ui.calls[0].artifact), { mode: 'pcb', ocr: true, query: '' });
  assert.equal(ui.view.value, 'pcb');
  assert.deepEqual(dots(ui.content), [['0', '8']]);
  assert.match(ui.content.textContent, /非电气证明/);
  ui.source.select('s2');
  assert.deepEqual(dots(ui.content), [['12', '30']]);
  assert.deepEqual(paths(ui.content), []);
  ui.source.select('s3');
  assert.deepEqual(values(ui.page), []);
  assert.equal(all(ui.content, 'svg').length, 0);
  assert.match(ui.content.textContent, /没有可定位的图元/);
  ui.source.select('s1');
  assert.deepEqual(dots(ui.content), [['0', '8']]);
});

test('功能推断标明待核对，模块内位号可联动主来源图元', async t => {
  const ui = panel(t, report({
    semantic: {
      domains: [{ net: 'SIG', refs: ['U7', 'R9'], question: '核对信号来源' }],
      review: [{ title: '复核方向', reason: '未提供负载' }],
    },
    blocks: [{ kind: '驱动候选', refs: ['U7'], nets: ['SIG'], rules: ['方向检查'] }],
  }));
  await ui.choose.click();
  ui.view.select('blocks');
  assert.equal(ui.page.hidden, true);
  assert.match(ui.content.textContent, /主来源.*独立验证.*核对信号来源.*驱动候选.*方向检查.*未提供负载/);
  assert.equal(all(ui.content, 'section').filter(n => n.className === 'unknown').length, 2);
  button(ui.content, 'U7').click();
  assert.match(ui.detail.textContent, /U7 · 3 · SIG/);
  ui.view.select('diagram');
  assert.equal(focused(ui.content, 'path')[0].getAttribute('d'), 'M0 2L5 2');
});

test('仅选手册时回退到首个来源，检索词去除首尾空格，命中和特殊字符按待验文本显示', async t => {
  const literal = '<b>合成示意 & A</b>';
  const ui = panel(t, report({
    primary: [], sources: [source('s1', 'manual', '合成手册.pdf')],
    observations: {}, parts: [], pins: [], segments: [],
    manual: { hits: [{ page: 7, captions: [literal], text: ['输入范围'] }] },
  }));
  ui.query.value = '  端子 "A"  ';
  await ui.choose.click();
  assert.deepEqual(JSON.parse(ui.calls[0].artifact), { mode: 'schematic', ocr: false, query: '端子 "A"' });
  assert.equal(ui.source.value, 's1');
  assert.equal(ui.view.value, 'proof');
  assert.equal(ui.page.hidden, true);
  const [hit] = all(ui.content, 'section');
  assert.equal(hit.className, 'unknown');
  assert.match(hit.textContent, /手册 · 第 7 页/);
  assert.ok(hit.textContent.includes(literal + ' / 输入范围'));
  assert.equal(all(hit, 'b').length, 0);
  assert.equal(all(ui.list, 'button').length, 0);
});

test('证据区分异网交叉、同线与待复核，矛盾视图只排除已支持的主张', async t => {
  const comparison = { sources: ['s2', 's1'], alignment: { matched: 3, unique: true } };
  const junctions = [
    { point: [2, 4], reference: 'do_not_join', refs: [{ net: 'SIG' }, { net: 'AUX' }] },
    { point: [5, 6], reference: 'same_wire', refs: [{ net: 'SIG' }, { net: 'SIG' }] },
    { point: [8, 9], reference: 'unknown', refs: [{}, { net: 'AUX' }] },
  ];
  const claim = (id, subject, status) => ({
    id, subject, status, method: 'pin_map_diff', sources: comparison.sources, summary: '合成比对',
  });
  const ui = panel(t, report({
    comparisons: [{ ...comparison, overlay: { junctions, independent: false } }],
    claims: [claim('a1', '共同位号', 'supported'), claim('a2', '网络分歧', 'refuted'),
      claim('a3', '未绑定引脚', 'unknown')],
    issues: ['缺少原始标注'],
    experiments: [
      { schedule: 'suggested', kind: '核查引脚', reason: '网络不同', cost: 1 },
      { schedule: 'deferred', kind: '补充标注', reason: '超出预算', cost: 3 },
    ],
  }));
  await ui.choose.click();
  ui.view.select('proof');
  assert.match(ui.detail.textContent, /建议 · 核查引脚.*延期 · 补充标注.*超出预算.*相对成本 3/);
  assert.match(ui.content.textContent, /来源对照 · s2 ↔ s1/);
  assert.match(ui.content.textContent, /异网交叉 · 不合并 · 2, 4 · SIG \/ AUX/);
  assert.match(ui.content.textContent, /同一原生线组 · 5, 6.*待复核 · 8, 9 · 未命名 \/ AUX/);
  assert.deepEqual(JSON.parse(all(ui.content, 'pre')[0].textContent), comparison);
  const cards = () => all(ui.content, 'section').filter(n => all(n, 'small').length);
  assert.deepEqual(cards().map(n => n.className), ['supported', 'refuted', 'unknown']);
  assert.match(cards()[0].textContent, /共同位号 · 支持（限此范围）/);
  ui.view.select('issues');
  assert.deepEqual(cards().map(n => n.className), ['refuted', 'unknown']);
  assert.match(ui.content.textContent, /缺少原始标注.*网络分歧 · 有反例.*未绑定引脚 · 待验证.*a3 \/ pin_map_diff \/ s2、s1/);
  assert.doesNotMatch(ui.content.textContent, /来源对照|共同位号|支持|通过/);
});

test('列表、定位点、关联引脚和建议均有上限，截断后仍能按位号检索', async t => {
  const parts = Array.from({ length: 2001 }, (_, i) => ({ ref: 'X' + i, page: 'A', x: i, y: 1 }));
  const pins = Array.from({ length: 81 }, (_, i) => ({ ref: 'X0', pin: String(i + 1), net: 'N' + i }));
  const experiments = Array.from({ length: 16 }, (_, i) => ({
    kind: '核对' + i, reason: '缺少数据', schedule: 'deferred', cost: 1,
  }));
  const ui = panel(t, report({ parts, pins, experiments }));
  await ui.choose.click();
  assert.equal(all(ui.list, 'button').length, 250);
  assert.match(ui.list.textContent, /2082 个对象/);
  assert.equal(all(ui.content, 'circle').length, 2000);
  assert.match(ui.content.textContent, /仅显示前 2000 点/);
  assert.equal(all(ui.detail, 'section').filter(n => n.className === 'unknown').length, 15);
  button(ui.list, 'X0').click();
  assert.equal(all(ui.detail, 'button').filter(n => n.textContent.startsWith('X0 ·')).length, 80);
  ui.search.input('x2000');
  assert.deepEqual(all(ui.list, 'button').map(n => n.textContent), ['X2000']);
});

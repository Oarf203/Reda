"""Bounded, offline desktop diagrams. Only the separate local CLI accepts files."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from reda.core import security
from reda.core.jsonio import parse_json
from reda.core.locks import writer
from reda.pipeline.shared_drafts import checked_path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / 'third_party/archify'
WORKER = Path(__file__).with_suffix('.mjs')
FORMATS = ('svg', 'html', 'excalidraw')


def node():
    packaged = ROOT / 'runtime/node/node.exe'
    executable = os.environ.get('REDA_NODE') or (packaged if packaged.is_file() else shutil.which('node'))
    if not executable or not Path(executable).is_absolute() or not Path(executable).is_file():
        raise ValueError('图解需要 Node.js 18+，请安装后重启 Reda，或用 REDA_NODE 指定可执行文件的绝对路径')
    if not (CORE / 'index.mjs').is_file() or not WORKER.is_file():
        raise ValueError('缺少 Archify 图解组件，请检查 Reda 安装包')
    return str(executable)


def environment(*, analysis=False):
    # In particular, do not pass model credentials, NODE_OPTIONS or output overrides.
    keys = {'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR', 'SYSTEMDRIVE', 'COMSPEC'}
    if analysis:
        keys.update(('PATH', 'PATHEXT', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
                     'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432', 'CARGO_HOME',
                     'RUSTUP_HOME', 'JAVA_HOME', 'GOROOT', 'GOCACHE', 'GOPATH',
                     'ARCHIFY_CPP_PYTHON', 'ARCHIFY_LIBCLANG', 'ARCHIFY_CPP_SYSROOT',
                     'ARCHIFY_CARGO', 'ARCHIFY_RUSTC', 'ARCHIFY_GO', 'ARCHIFY_JAVA'))
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    if analysis:
        venv = ROOT / '.venv/archify' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        env.setdefault('ARCHIFY_CPP_PYTHON', str(venv if venv.is_file() else sys.executable))
        env.update(PYTHONUTF8='1', CARGO_NET_OFFLINE='true')
    return env


def _fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not set(required) <= obj.keys() <= set(required).union(optional):
        raise ValueError('图解需要字段 ' + '、'.join(required) +
                         ('；仅可选 ' + '、'.join(optional) if optional else '，不接受其他字段'))


def _text(value, field, limit):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or re.search(r'[<>\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069\ud800-\udfff]', value)):
        raise ValueError(f'{field} 应为 1–{limit} 字单行纯文本，不含尖括号或控制符')
    return value.strip()


def diagram(spec):
    """Project a small, closed vocabulary into native automatic layout schemas."""
    _fields(spec, ('type', 'title', 'nodes', 'edges'))
    kind = spec['type']
    if kind not in ('architecture', 'workflow'):
        raise ValueError('对话仅支持 architecture（架构图）和 workflow（流程图）')
    title = _text(spec['title'], '标题', 48)
    if not isinstance(spec['nodes'], list) or not 1 <= len(spec['nodes']) <= 32:
        raise ValueError('图解需要 1–32 个节点')
    if not isinstance(spec['edges'], list) or len(spec['edges']) > 64:
        raise ValueError('图解最多 64 条连线')
    ids, nodes, edges = {}, [], []
    for index, item in enumerate(spec['nodes'], 1):
        _fields(item, ('id', 'label'), ('note',))
        key = item['id']
        if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,31}', key)
                or key in ids):
            raise ValueError('节点 id 不可重复，限 32 位，字母开头，后接字母、数字、下划线或连字符')
        ids[key] = f'n{index}'
        block = dict(id=ids[key], type='backend', label=_text(item['label'], '节点名', 32))
        if 'note' in item:
            block['sublabel'] = _text(item['note'], '节点说明', 48)
        if kind == 'workflow':
            block['lane'] = 'flow'
        nodes.append(block)
    for index, item in enumerate(spec['edges'], 1):
        _fields(item, ('from', 'to'), ('label',))
        start, end = item['from'], item['to']
        if not all(isinstance(key, str) and key in ids for key in (start, end)):
            raise ValueError(f'第 {index} 条连线需要引用已有的节点 id')
        edge = {'id': f'e{index}', 'from': ids[start], 'to': ids[end]}
        if 'label' in item:
            edge['label'] = _text(item['label'], '连线标签', 24)
        edges.append(edge)
    workflow = kind == 'workflow'
    role = '流程步骤' if workflow else '功能模块'
    meta = dict(title=title, subtitle='Reda · 图解草稿，非电气验证或签核', locale='zh-CN',
                output='diagram.html', feedback_links=False, visual_preset='blueprint',
                legend={'entries': {'backend': {'label': role}}})
    data = dict(schema_version=2 if workflow else 1, diagram_type=kind, meta=meta,
                layout={'mode': 'auto'})
    if workflow:
        data.update(lanes=[dict(id='flow', label='流程')], nodes=nodes, edges=edges)
    else:
        data.update(components=nodes, connections=edges)
    return data


def render(data, fmt):
    request = json.dumps(dict(spec=data, format=fmt), ensure_ascii=False).encode()
    try:
        with tempfile.TemporaryDirectory(prefix='reda-diagram-') as folder:
            env = dict(environment(), TEMP=folder, TMP=folder, TMPDIR=folder)
            result = subprocess.run([node(), '--max-old-space-size=256', WORKER],
                                    cwd=folder, env=env, input=request, capture_output=True,
                                    timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as exc:
        raise ValueError('图解排版超时，请拆成更小的图') from exc
    if result.returncode or not result.stdout or len(result.stdout) > 4 * 1024 * 1024:
        message = result.stderr.decode('utf8', 'replace').strip()[:360]
        raise ValueError('图解未通过排版或导出检查，请缩短标签或拆图。' + message)
    return result.stdout


def desktop(project, actor, action, raw):
    if len(raw.encode('utf8')) > 65536:
        raise ValueError('图解请求超过 64 KiB')
    request = parse_json(raw)
    export = action == 'archify_export'
    _fields(request, ('spec', 'format') if export else ('spec',))
    fmt = request.get('format', 'svg')
    if fmt not in FORMATS:
        raise ValueError('请选择 SVG、HTML 或 Excalidraw')
    data = diagram(request['spec'])
    kind = data['diagram_type']
    reply = dict(type=kind, title=data['meta']['title'], status='draft', authorized=False)
    with security.guard(project, actor, security.classify(action), f'{action} · {fmt}', request) as epoch:
        content = render(data, fmt)
        if not export:
            return dict(reply, svg=content.decode('utf8'))
        # Never accept an output path from a message. Recheck policy after layout.
        name = f'diagrams/{kind}-{uuid4().hex}.{fmt}'
        with writer(project):
            security.ensure(epoch)
            checked_path(project, 'diagrams').mkdir(exist_ok=True)
            path = checked_path(project, name)
            with path.open('xb') as stream:
                stream.write(content)
        return dict(reply, path=name, bytes=len(content))

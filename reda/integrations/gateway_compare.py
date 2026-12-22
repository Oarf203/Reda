"""AB-16. Independently read an isolated native copy; do not mark the live board verified."""
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from reda.core import security
from reda.hardware_ir import inventory, read
from reda.integrations import lceda
from reda.ops import driver, workspace


def _same(ok):
    if not ok:
        raise ValueError('无法核实同一 PCB、工程快照或器件身份，请重新读取')


def _native(project, source, model):
    with TemporaryDirectory(prefix='reda-observe-') as tmp:
        folder = Path(tmp).resolve()/Path(source).stem
        path = workspace.copy_for_view(project, source, folder)
        files = inventory(folder)
        _same(files.get(model['pcb']) == model['files'][model['pcb']]
              and all(model['files'].get(k) == v for k,v in files.items()))
        security.checkpoint()
        with lceda.headless(driver.call, path) as sid:
            security.checkpoint()
            reply = driver.call('invoke', '--session', sid, '--code-file',
                                Path(__file__).with_name('gateway_compare.js'), '--args',
                                json.dumps({'uuid': model['pcb_id']}), '--timeout', '95000', timeout=105)
            _same(isinstance(reply, dict) and reply.get('uuid') == model['pcb_id'])
        _same(inventory(folder) == files)
        return reply['components']


def _layout(rows):
    _same(isinstance(rows, list) and 0 < len(rows) <= 200)
    points, ids = {}, set()
    for row in rows:
        ref, ident = row['ref'], row['primitiveId']
        _same(isinstance(ref,str) and ref and ref not in points and isinstance(ident,str)
              and ident and ident not in ids)
        ids.add(ident)
        x, y, angle = row['x'], row['y'], row['rotation']
        _same(all(type(n) in (int,float) and math.isfinite(n) for n in (x,y,angle)))
        points[ref] = (ident,x,y,angle % 360)
    return points


def _delta(a,b):
    return {ref for ref in a.keys() | b.keys() if a.get(ref) != b.get(ref)}


def compare(project, request, document, report):
    """Bounded, exact comparison in the editor's own units. No net or geometry claims."""
    source, snapshot = request['source'], request['snapshot']
    index = None
    if source.lower().endswith('.epcb2'):
        index = workspace.EngineeringSnapshot(project)
        info = index.drawing(source)[0]
        _same(info['snapshot'] == snapshot and info['manifest'])
        source = info['manifest']
    model = read(project, source)
    _same(model['pcb'] and document == model['pcb_id'])
    if index:
        _same((Path(source).parent/model['pcb']).as_posix() == request['source']
              and info['sha256'] == model['files'][model['pcb']])
        index.validate()
    else:
        _same(snapshot == model['snapshot'])
    summary = report['summary']
    summary.update(scope='仅位号、图元 ID、中心坐标和旋转角；不含网络、层别或制造验证',
                   revision=model['snapshot'], cliCompared=False)
    report['channel'] = 'Gateway + 文件'
    if not report['complete'] or not report['items'] or len(model['components']) > 200:
        report['issues'].append('缺少完整的同版器件列表，未启动 CLI')
    else:
        live = _layout(report['items'])
        disk = _layout([dict(ref=ref,primitiveId=p['object'],x=p['placement']['x'],
                             y=p['placement']['y'],rotation=p['placement']['angle'])
                        for ref,p in model['components'].items()])
        changed = _delta(live,disk)
        summary['fileDifferences'] = len(changed)
        if changed:
            report['issues'].append('实时布局与本地文件投影冲突，先核对未保存的更改')
        elif driver.cli_path():
            native = _layout(_native(project, source, model))
            report['channel'] = 'Gateway + 文件 + CLI'
            summary.update(cliCompared=True, cliDifferences=len(_delta(live,native)))
            changed = _delta(live,native)
            if changed:
                report['issues'].append('CLI 隔离副本与实时布局投影冲突')
        else:
            report['issues'].append('缺少本机 CLI，只完成文件核对')
        # Only return designators already projected by the Gateway sanitizer.
        for row in report['items']:
            row['different'] = row['ref'] in changed
    if index:
        index.validate()
    _same(inventory((project/source).parent) == model['files'])
    report['complete'] = not report['issues']

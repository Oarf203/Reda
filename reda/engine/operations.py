"""Project telemetry, diagnostics and resumable local checks."""
import json
import os
import re
import shutil
import sqlite3
from reda.core.arguments import reject_if, require
from reda.core.database import session as db_session
import sys

from reda.checks import drc, engineering, netlist
from reda.core import security
from reda.core.jsonio import load_json, store
from reda.core.locks import writer
from reda.pipeline import stages
from reda.model import providers, stage_tools, tool_registry
from reda.ops import driver, edit_journal, workspace
from reda.engine import schematic_eval


SAMPLES = ('pins.enet.json', 'intent.json', 'pcb-drc-pass.json', 'pcb-drc-fail.json')
_TURN_ACTIONS = ('reuse', 'redirect', 'stop', 'complete', 'refresh', 'suppress')


def _audit_detail(kind, detail):
    """Keep control decisions and reused receipts metadata-only, including on older databases."""
    if kind == 'tool_diagnostic':
        from reda.model.turn_guidance import safe_diagnostic
        return safe_diagnostic(detail)
    if kind == 'turn_control':
        if not isinstance(detail, dict):
            return {}
        safe = {}
        if detail.get('action') in _TURN_ACTIONS:
            safe['action'] = detail['action']
        signature = detail.get('signature')
        if isinstance(signature, str) and re.fullmatch('[0-9a-fA-F]{8,64}', signature):
            safe['signature'] = signature[:16]
        name, codes = 'tool', ('reason', 'kind')
        numbers = ('step', 'source', 'new_evidence', 'evidence_count', 'unresolved', 'stagnant', 'cycle_length')
    elif kind == 'tool' and isinstance(detail, dict) and detail.get('reused') is True:
        safe = dict(reused=True)
        if detail.get('parallel') is True:
            safe['parallel'] = True
        name, codes = 'name', ('status', 'code', 'reuse_reason')
        numbers = ('step', 'position', 'batch', 'ms', 'attempts', 'reused_from','reused_from_turn')
    else:
        return detail
    tool = detail.get(name)
    if isinstance(tool, str) and tool in tool_registry.TOOLS:
        safe[name] = tool
    for key in codes:
        value = detail.get(key)
        if isinstance(value, str) and re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,47}', value):
            safe[key] = value
    for key in numbers:
        value = detail.get(key)
        if type(value) is int and value >= 0:
            safe[key] = value
    return safe


def record(project, stage, kind, detail):
    path = project / '.pipeline/operations.db'
    if not path.parent.is_dir():
        return
    detail = _audit_detail(kind, detail)
    try:
        with db_session(path) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,
                       ts TEXT DEFAULT CURRENT_TIMESTAMP,stage TEXT,kind TEXT,body TEXT)''')
            db.execute('INSERT INTO events(stage,kind,body) VALUES(?,?,?)',
                       (stage, kind, json.dumps(detail, ensure_ascii=False)))
    except sqlite3.Error as exc:
        # A logging failure must not trigger a repeat API charge or board edit.
        print(f'时间线写入失败: {exc}', file=sys.stderr)


def record_request(project, stage, reply, rates, ms, kind='model'):
    usage = dict(reply.get('usage') or {})
    if (all(rates.get(k) is not None for k in ('input_price', 'output_price')) and
            all(usage.get(k) is not None for k in ('prompt', 'completion'))):
        usage['request_cost'] = (usage['prompt'] * rates['input_price'] +
                                 usage['completion'] * rates['output_price']) / 1_000_000
    detail = dict(provider=reply['provider'],model=reply['model'],ms=ms,usage=usage,
                  fallback=reply.get('fallback_from'))
    for field in ('fallback_reason','protocol','streamed','native','text','route_policy','routed_from'):
        if field in reply:
            detail[field] = reply[field]
    record(project, stage, kind, detail)


def timeline(project, scope='project'):
    path = project / '.pipeline/operations.db'
    recent, totals = [], {}
    if path.exists():
        sql = 'SELECT ts,stage,kind,body FROM events'
        params = ()
        if scope != 'project':
            sql += ' WHERE stage=?'
            params = (scope,)
        with db_session(path, readonly=True) as db:
            db.execute('BEGIN')
            recent = [dict(time=ts,stage=stage,kind=kind,detail=_audit_detail(kind, json.loads(body)))
                      for ts,stage,kind,body in db.execute(sql+' ORDER BY id DESC LIMIT 80',params)]
            usage_sql = "SELECT body FROM events WHERE kind IN ('model','probe')"
            if params:
                usage_sql += ' AND stage=?'
            for (body,) in db.execute(usage_sql+' ORDER BY id DESC',params):
                data = json.loads(body)
                usage = data.get('usage') or {}
                group = totals.setdefault((data['provider'], data['model']), dict(requests=0,
                    prompt=0, completion=0, cached=0, reported=0, unknown=0, cost=0, priced=0))
                group['requests'] += 1
                if usage.get('prompt') is None or usage.get('completion') is None:
                    group['unknown'] += 1
                group['prompt'] += usage.get('prompt') or 0
                group['completion'] += usage.get('completion') or 0
                if usage.get('cached') is not None and usage.get('prompt') is not None:
                    group['cached'] += usage['cached']
                    group['reported'] += usage['prompt']
                if usage.get('request_cost') is not None:
                    group['priced'] += 1
                    group['cost'] += usage['request_cost']
    return dict(events=edit_journal.pending(project, scope) + recent,
                totals=[dict(provider=p,model=m,**v) for (p,m),v in totals.items()])


def doctor(project):
    from reda.core.paths import engineering_files
    from reda.model.profiles import has_credential
    active = ''
    try:
        config = providers.settings()
        active = config.get('active', '')
        profile = providers.profile_fields(config['profiles'][active]) if active else {}
        model = f"{active} / {profile['protocol']}" if active else '请添加并激活模型配置'
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        profile, model = {}, '配置无效，请检查模型设置'
    root = stages.CARDS.parent / schematic_eval.R3_OFFLINE
    missing = [file for file in SAMPLES if not (root/file).is_file()]
    if not (stages.CARDS.parent/'examples'/schematic_eval.SAMPLE).is_file():
        missing.append(schematic_eval.SAMPLE)
    return {'Python':sys.version.split()[0], 'Git':shutil.which('git') or '未安装，无法使用快照',
            'EDA CLI':driver.cli_path() or '未找到 lceda-pro，检查 PATH',
            '默认模型':model, '模型凭据':'已设置' if has_credential(active, profile) else '未设置',
            '离线样例':'缺少 ' + '、'.join(missing) if missing else '齐全',
            '项目工序':len(stages.catalog.ids(project)),
            '工程清单':sorted(p.relative_to(project).as_posix() for p in engineering_files(project,'.eprj3')),
            '运行状态':'已停止' if security.control()[1] else '可运行'}


def evaluate():
    root = stages.CARDS.parent / schematic_eval.R3_OFFLINE
    results = []
    for name, expected, fn, files, counts in [
            ('netlist', 'pass', netlist.check, SAMPLES[:2], {'actual_pins':104, 'expected_pins':104}),
            ('drc-pass', 'pass', drc.check, SAMPLES[2:3], {'totalCount':0}),
            ('drc-fail', 'fail', drc.check, SAMPLES[3:], {'totalCount':1})]:
        try:
            report = fn(*(root/file for file in files))
            actual = report['status']
            ok = actual == expected and all(report.get(k) == v for k,v in counts.items())
        except (OSError, ValueError, KeyError, TypeError):
            actual, ok = 'unverified', False
        results.append(dict(case=name, expected=expected, actual=actual, ok=ok))
    schematic = schematic_eval.evaluate(stages.CARDS.parent / 'examples')
    return dict(ok=all(r['ok'] for r in results) and schematic['ok'], cases=results, schematic=schematic)


def resume(project):
    path = project / '.pipeline/checkpoints.json'
    with writer(project), security.session(project,'project'):
        try:
            previous = load_json(path) if path.exists() else {}
        except ValueError:
            previous = {}
        results, reused = {}, []
        changed = not isinstance(previous, dict)
        for stage, fn in engineering.REGISTRY.items():
            security.checkpoint()
            name = fn.__name__
            if stages.read_stage(project, stage)['status'] == 'skipped':
                changed = changed or name in previous
                continue
            source = security.safe_path(project, 'checks/'+name+'.json')
            tool = 'verify_' + name
            if tool not in stage_tools.catalog(stage,project)['tools']:
                raise ValueError('插件已停用：'+tool)
            cached = previous.get(name) if not changed else None
            if (isinstance(cached,dict) and cached.get('check') == name and name != 'fabrication'
                    and cached.get('status') == 'pass' and source.is_file()
                    and driver.sha(source) == cached.get('sha256')
                    and engineering.inputs_current(project, stage, cached)):
                security.authorize(project,stage,'analysis',tool,{})
                results[name] = cached
                reused.append(name)
            else:
                changed = True
                results[name] = stage_tools.execute(project,stage,tool,{})
            security.checkpoint()
            store(path,results)
            status = results[name]['status']
            record(project,stage,'check',dict(name=name,status=status,reused=name in reused))
            if status != 'pass':
                return dict(complete=False, blocked=name, reused=reused, results=results)
        return dict(complete=True, reused=reused, results=results)


def perform(project, stage, action, arg=''):
    require((project/'.pipeline/P0.json').is_file(), '请先初始化 Reda 项目')
    reject_if(stage != 'project' and stage not in stages.catalog.ids(project), '工序不存在')
    if action.startswith('reference_'):
        from reda.references.service import run
        if action in ('reference_search','reference_fetch') and isinstance(arg,str):
            from reda.core.jsonio import parse_json
            arg = parse_json(arg)
        if action in ('reference_search','reference_fetch') and isinstance(arg,dict) and arg.get('inline_approval') is True:
            security.deny_if(security.ACTIVE.get() is not None, '资料授权卡仅限桌面用户')
            require(action=='reference_fetch' or 'github' in arg, '仅支持公开检索词或固定版本下载')
            try:
                result = run(project,stage,action,{k:v for k,v in arg.items() if k!='inline_approval'})
            except security.ApprovalRequired as exc:
                if not exc.approval_id:
                    raise
                result = dict(external_status='pending',external_attempted=False,authorized=False,
                              approval=dict(id=exc.approval_id,resource=str(exc).removeprefix('待审批：cloud · ')))
        elif action=='reference_search' and isinstance(arg,dict) and 'auto' in arg:
            from reda.references.external_search import desktop
            result = desktop(project,stage,arg)
        else:
            result = run(project,stage,action,arg)
        record(project,stage,'tool',dict(name=action,status=result.get('external_status','completed')))
        return result
    if action == 'doctor':
        return doctor(project)
    if action == 'timeline':
        return timeline(project,stage)
    if action == 'project_index':
        if isinstance(arg,str) and arg.startswith('index:{'):
            from reda.core.jsonio import _unique_object
            arg = json.loads(arg[6:],object_pairs_hook=_unique_object)
        if isinstance(arg,dict):
            reject_if(set(arg) != {'query','board_file'}, '工程查询需要 query 和 board_file')
            return workspace.index(project, arg['query'], arg['board_file'])
        return workspace.index(project,arg)
    if action == 'resume_checks':
        return resume(project)
    if action == 'ack_edit':
        result = edit_journal.acknowledge(project,stage,arg)
    elif action == 'import_board':
        result = workspace.adopt(project,arg)
    elif action == 'evaluate':
        result = evaluate()
    else:
        raise ValueError('未知工程操作')
    record(project,stage,action,result)
    return result

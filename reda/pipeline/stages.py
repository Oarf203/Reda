"""Project-local stage records, shared rule cards and decision journal."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from reda.core.jsonio import load_json, store
from reda.pipeline.rules import evaluate

from reda.pipeline import catalog

IDS = catalog.BUILTINS
CARDS = Path(__file__).resolve().parents[2] / 'steps'


def init(project, skip=()):
    if set(skip) - set(IDS):
        raise ValueError('unknown skipped stage')
    root = project / '.pipeline'
    root.mkdir(parents=True, exist_ok=False)
    for stage in IDS:
        store(root / f'{stage}.json', {'id': stage, 'status': 'skipped' if stage in skip else 'pending'})
    (root / 'ledger.jsonl').touch()
    return {'stages': len(IDS), 'skipped': list(skip)}


def card_for(project, stage, root=None):
    if stage in IDS:
        card = load_json((root or CARDS) / f'{stage}.json')
    else:
        card = catalog.custom(project)[stage]
    if project is not None:
        order = catalog.ids(project)
        index = order.index(stage)
        card['requires'] = list(order[max(0,index-1):index])
    return card


def card_hash(project, stage, root):
    if stage in IDS:
        path = root / f'{stage}.json'
        if load_json(path)['requires'] == card_for(project,stage,root)['requires']:
            return hashlib.sha256(path.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(card_for(project, stage, root), sort_keys=True).encode()).hexdigest()


def read_stage(project, stage):
    if stage not in catalog.ids(project):
        raise ValueError('unknown stage')
    path = project / '.pipeline' / f'{stage}.json'
    if stage not in IDS and not path.exists():
        return {'id':stage,'status':'pending'}
    state = load_json(path)
    if state['status'] == 'passed' and (project/'.pipeline/shared.sqlite3').exists():
        from reda.pipeline.shared import inputs
        stamp, pending = inputs(project, stage)
        if pending or stamp != state.get('input_versions', {}):
            return {**state, 'status':'blocked', 'requires': pending or ['共享输入已变化，请重新检查']}
    return state


def decision(project, stage, kind, owner, reason, rule=None):
    read_stage(project, stage)
    if kind not in ('selection', 'waiver', 'revision') or not owner.strip() or not reason.strip():
        raise ValueError('decision requires kind, owner and reason')
    if kind == 'waiver' and not (rule and rule.strip()):
        raise ValueError('waiver requires rule id')
    record = dict(stage=stage, kind=kind, owner=owner, reason=reason, rule=rule,
                  time=datetime.now(timezone.utc).isoformat())
    with (project / '.pipeline/ledger.jsonl').open('a', encoding='utf8') as journal:
        journal.write(json.dumps(record, ensure_ascii=False) + '\n')
    return record


def recover_checks(project):
    from reda.core.locks import writer, Busy
    try:
        with writer(project):
            for key in catalog.ids(project):
                path = project / '.pipeline' / f'{key}.json'
                if not path.is_file():
                    continue
                state = load_json(path)
                if state.get('status') in ('running','checking'):
                    state.update(status='failed', evidence={'status':'unverified',
                                 'error':'检查进程已中断，请重新运行'})
                    store(path,state)
    except Busy:
        return


def run(project, stage, cards=None):
    from reda.core.locks import writer
    from reda.core.preferences import preferences
    with writer(project):
        if stage not in catalog.ids(project):
            raise ValueError('未知工序')
        tool = 'check_' + card_for(project,stage,cards)['rule']['kind']
        if tool in preferences(project,stage)['disabled']:
            raise ValueError('检查插件已停用，请先在插件库启用')
        return _run(project, stage, cards)


def _run(project, stage, cards=None):
    state = read_stage(project, stage)
    if state['status'] == 'skipped':
        return state
    root = project / '.pipeline'
    state_path = root / f'{stage}.json'
    card_root = cards or CARDS
    # Follow skipped stages through to their own prerequisites.
    def blockers(current, seen):
        if current in seen or current not in catalog.ids(project):
            raise ValueError('invalid template dependency')
        card = card_for(project,current,card_root)
        missing = []
        for dep in card['requires']:
            parent = read_stage(project, dep)
            if parent['status'] not in ('passed', 'skipped'):
                missing.append(dep)
            else:
                missing.extend(blockers(dep, seen | {current}))
                if parent['status'] == 'passed':
                    template_hash = card_hash(project,dep,card_root)
                    try:
                        artifacts_current = all(hashlib.sha256((project / name).read_bytes()).hexdigest() == digest
                                      for name, digest in parent['artifacts'].items())
                    except OSError:
                        artifacts_current = False
                    if not artifacts_current or parent['template_sha256'] != template_hash:
                        missing.append(dep)
        return missing
    from reda.pipeline.shared import inputs
    versions, unresolved = inputs(project, stage)
    missing = blockers(stage, set()) + unresolved
    if missing:
        state = {'id': stage, 'status': 'blocked', 'requires': missing}
        store(state_path, state)
        return state
    card = card_for(project,stage,card_root)
    state = {'id': stage, 'status': 'running', 'template_sha256': card_hash(project,stage,card_root)}
    store(state_path, state)
    state.update(status='checking', artifacts={})
    store(state_path, state)
    try:
        paths = []
        for name in card['rule']['files']:
            path = (project / name).resolve()
            if not path.is_relative_to(project.resolve()):
                raise ValueError('artifact outside project')
            state['artifacts'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
            paths.append(path)
        result = evaluate(card['rule'], paths)
    except (OSError, ValueError) as error:
        result = {'status': 'unverified', 'error': str(error)}
    current_versions, pending = inputs(project, stage)
    state.update(status='passed' if result['status'] == 'pass' else 'failed', evidence=result, input_versions=versions)
    if current_versions != versions or pending:
        state.update(status='blocked', requires=pending or ['共享输入已变化，请重新检查'])
    store(state_path, state)
    return state

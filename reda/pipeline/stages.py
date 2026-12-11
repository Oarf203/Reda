"""Project-local stage records, shared rule cards and decision journal."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from reda.core.jsonio import load_json, store
from reda.pipeline.rules import evaluate

IDS = tuple(f'P{i}' for i in range(13))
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


def read_stage(project, stage):
    if stage not in IDS:
        raise ValueError('unknown stage')
    state = load_json(project / '.pipeline' / f'{stage}.json')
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


def run(project, stage, cards=None):
    state = read_stage(project, stage)
    if state['status'] == 'skipped':
        return state
    root = project / '.pipeline'
    state_path = root / f'{stage}.json'
    card_root = cards or CARDS
    # Follow skipped stages through to their own prerequisites.
    def blockers(current, seen):
        if current in seen or current not in IDS:
            raise ValueError('invalid template dependency')
        card = load_json(card_root / f'{current}.json')
        missing = []
        for dep in card['requires']:
            parent = read_stage(project, dep)
            if parent['status'] not in ('passed', 'skipped'):
                missing.append(dep)
            else:
                missing.extend(blockers(dep, seen | {current}))
                if parent['status'] == 'passed':
                    template_hash = hashlib.sha256((card_root / f'{dep}.json').read_bytes()).hexdigest()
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
    card_path = card_root / f'{stage}.json'
    card = load_json(card_path)
    state = {'id': stage, 'status': 'running', 'template_sha256': hashlib.sha256(card_path.read_bytes()).hexdigest()}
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

"""Read projections for the desktop project tree and its decision journal."""
import json
import os

from reda.core.paths import engineering_files, linked
from reda.pipeline import stages


def decision_page(project, cursor):
    path = project/'.pipeline/ledger.jsonl'
    if path.resolve()!=path or linked(path):
        raise ValueError('台账路径无效')
    with path.open('rb') as stream:
        end = stream.seek(0, os.SEEK_END)
        if cursor:
            if not cursor.isascii() or not cursor.isdecimal() or not 0 < int(cursor) <= end:
                raise ValueError('请重新打开决策台账')
            end = int(cursor)
            stream.seek(end-1)
            if stream.read(1)!=b'\n':
                raise ValueError('台账已变化，请重新打开')
        # Byte boundaries stay stable when new decisions are appended between pages.
        rows, suffix, pos = [], b'', end
        while pos:
            size = min(16384, pos)
            pos -= size
            stream.seek(pos)
            block = stream.read(size) + suffix
            stop = len(block)
            while True:
                split = block.rfind(b'\n', 0, stop)
                if split < 0 and pos:
                    suffix = block[:stop]
                    break
                line = block[split+1:stop].strip()
                if line:
                    if len(rows)==50:
                        return dict(rows=rows, next=str(pos+stop+1))
                    rows.append(json.loads(line))
                if split < 0:
                    break
                stop = split
    return dict(rows=rows, next=None)


def native_projects(project):
    return sorted(str(p.relative_to(project)) for p in engineering_files(project,'.eprj3'))


def _registration(directory,state):
    """Describe a possible next check, without entering the editor or writing a stage."""
    from reda.core import security
    from reda.core.preferences import preferences
    from reda.schematic import draft, workflow
    revision = state['current_revision']
    if state['status']=='skipped' or security.denied_actions(directory,'P4',{'read'},include_approval=True):
        return dict(state='disabled')
    if (state['status']=='passed' and state.get('native_revision')==revision
            and state.get('scope')=='engineering_schematic'):
        return dict(state='registered',revision=revision)
    if ('check_netlist' in preferences(directory,'P4')['disabled']
            or security.denied_actions(directory,'P4',{'check'})):
        return dict(state='disabled')
    if state['status'] in ('running','checking'):
        return dict(state='checking')
    try:
        proof = workflow.inspect(directory)
        if (proof['level']=='L3' and proof['status']=='pass'
                and proof['artifacts'][workflow.POINTER]==revision):
            return dict(state='ready',revision=revision,**{k:proof[k] for k in ('pages','parts','nets','pins')})
    except draft.ERRORS:
        pass
    return dict(state='stale')


def overview(directory, *, known_revision=''):
    from reda.core.digest import policy_digest
    from reda.engine.files import deliverable_index
    from reda.pipeline.progress import reviewed_states
    cards = stages.card_snapshot(directory)
    states = reviewed_states(directory, cards=cards)
    labels = stages.catalog.directory(directory, cards=cards)
    for (number,(key,name)), state in zip(labels.items(), states, strict=True):
        card = cards[key]
        state['custom'] = key not in stages.IDS
        state['name'] = name
        state['number'] = number
        state['rule'] = card['rule']
        state['template'] = card.get('template') or stages.catalog.BUILTIN_KEYS.get(key,'review')
        if key=='P4':
            from reda.schematic.preflight import assess
            from reda.ops.driver import sha
            _, plan = assess(directory, cards=cards)
            state['drawing'] = plan
            state['can_draw'] = plan['can_draw']
            marker = directory/'native-schematic.json'
            if marker.resolve()==marker and marker.is_file():
                state['current_revision'] = sha(marker)
                state['registration'] = _registration(directory,state)
        if state.get('native_revision') and key in ('P4','P5'):
            files = ['design.json','native-schematic.json'] if key=='P4' else [
                next((k for k in state.get('artifacts',{}) if k.endswith('/parts.csv')),'parts.csv'),'reviews/P5.json']
            state['rule'] = dict(state['rule'], files=files)
    revision = policy_digest(states)
    from reda.pipeline.board_selection import resolve
    files = [p.relative_to(directory) for p in engineering_files(directory)]
    boards = [p.as_posix() for p in files if p.suffix.lower()=='.epcb2']
    result = dict(stage_revision=revision,deliverables=deliverable_index(directory,states=states),
                  files=sorted(str(p) for p in files if p.suffix.lower()=='.eprj3'),
                  board_selection=resolve(directory,boards,states=states))
    if revision != known_revision:
        result['stages'] = states
    return result

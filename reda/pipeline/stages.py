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


def card_hash(project, stage, root, *, card=None):
    if card is None:
        card = card_for(project, stage, root)
    if stage in IDS:
        path = root / f'{stage}.json'
        if load_json(path)['requires'] == card['requires']:
            return hashlib.sha256(path.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(card, sort_keys=True).encode()).hexdigest()


def card_snapshot(project):
    custom = catalog.custom(project)
    order = catalog.ordered(custom, catalog.overrides(project))
    cards = {}
    for i, key in enumerate(order):
        card = card_for(None, key) if key in IDS else custom[key]
        card['requires'] = list(order[max(0,i-1):i])
        cards[key] = card
    return cards


def _stored_stage(project,stage,cards):
    if stage not in (cards if cards is not None else catalog.ids(project)):
        raise ValueError('unknown stage')
    path = project / '.pipeline' / f'{stage}.json'
    if stage not in IDS and not path.exists():
        return {'id':stage,'status':'pending'}
    return load_json(path)


def is_skipped(project,stage,*,cards=None):
    """Inspect only the skip flag, never treat stored 'passed' as verification."""
    return _stored_stage(project,stage,cards)['status']=='skipped'


def read_stage(project, stage, *, cards=None):
    state = _stored_stage(project,stage,cards)
    if stage==catalog.RESEARCH and state['status']!='skipped':
        from reda.pipeline.evidence import research_state
        card = cards[stage] if cards is not None else card_for(project,stage)
        return research_state(project,card_hash(project,stage,CARDS,card=card))
    if stage=='P4' and state.get('generated_schematic'):
        state.setdefault('scope','logical_draft')
    if state['status']=='passed' and stage in IDS[4:]:
        pointer=project/'native-schematic.json'
        if pointer.exists() or state.get('native_revision'):
            try:
                if (pointer.resolve()!=project.resolve()/pointer.name or
                        hashlib.sha256(pointer.read_bytes()).hexdigest()!=state.get('native_revision')):
                    raise ValueError('工程版本已变化')
                if stage!='P4':
                    drawing=read_stage(project,'P4')
                    if drawing['status']!='passed' or drawing.get('native_revision')!=state['native_revision']:
                        raise ValueError('上游工程失效')
                if stage in IDS[6:]:
                    review=read_stage(project,'P5')
                    if review['status']!='passed' or review.get('native_revision')!=state['native_revision']:
                        raise ValueError('器件签认失效')
                if stage in ('P4','P5'):
                    for name,digest in state['artifacts'].items():
                        path=project.resolve()/name
                        if (path.resolve()!=path or not path.is_relative_to(project.resolve())
                                or hashlib.sha256(path.read_bytes()).hexdigest()!=digest):
                            raise ValueError('原生工程文件变化')
            except (OSError,ValueError):
                return {**state,'status':'blocked','requires':['原生工程版本变化，请重新验收']}
    if stage=='P4' and state['status']=='passed' and 'schematic-source.json' in state.get('artifacts',{}):
        try:
            if _generated_sources(project,state['artifacts']['schematic.net'])!=state['artifacts']:
                raise ValueError('原理图版本变化')
        except (ValueError,OSError):
            return {**state,'status':'blocked','requires':['原理图来源已改变，请重新导出并检查']}
    if state['status'] == 'passed' and (project/'.pipeline/shared.sqlite3').exists():
        from reda.pipeline.shared import inputs
        stamp, pending = inputs(project, stage)
        if pending or stamp != state.get('input_versions', {}):
            return {**state, 'status':'blocked', 'requires': pending or ['共享输入已变化，请重新检查']}
    return state


def _generated_sources(project,net_hash):
    """For generated drafts bind the page and manifest as well as the two legacy inputs."""
    from reda.core.jsonio import mapping
    import re
    root=project.resolve()
    record=root/'schematic-source.json'
    if record.resolve()!=record:
        raise ValueError('原理图记录路径无效')
    meta=mapping(load_json(record),'source')
    files=mapping(meta.get('files'),'files')
    manifest=meta.get('manifest')
    if not isinstance(manifest,str) or not re.fullmatch(r'engineering/(P5-[0-9a-f]{16})/\1\.eprj3',manifest):
        raise ValueError('原理图工程路径无效')
    base=manifest.rsplit('/',1)[0]
    export=base+'/export.net'
    expected={manifest,base+'/sch/Schematic1/P5.esch2',export,'schematic-parts.json','intent.json'}
    if set(files)!=expected or files[export]!=net_hash:
        raise ValueError('导出网表与原理图记录不一致')
    for relative,digest in {**files,'schematic.net':net_hash}.items():
        source=root/relative
        if source.resolve()!=source or hashlib.sha256(source.read_bytes()).hexdigest()!=digest:
            raise ValueError('原理图来源已改变 '+relative)
    return {**files,'schematic.net':net_hash,record.name:hashlib.sha256(record.read_bytes()).hexdigest()}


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


def run(project, stage, cards=None, *, expected_native_revision=None):
    from reda.core.locks import writer
    from reda.core.preferences import preferences
    with writer(project):
        if stage not in catalog.ids(project):
            raise ValueError('未知工序')
        tool = 'check_' + card_for(project,stage,cards)['rule']['kind']
        if tool in preferences(project,stage)['disabled']:
            raise ValueError('检查插件已停用，请先在「能力管理 → 插件」启用')
        if expected_native_revision is not None:
            from reda.core import security
            from reda.schematic import workflow, draft
            from reda.pipeline.progress import reviewed_states
            if (stage!='P4' or tool!='check_netlist' or not expected_native_revision
                    or security.denied_actions(project,stage,{'read'},include_approval=True)):
                raise ValueError('请在原理图工序核对当前版本和读取权限')
            current = reviewed_states(project,through=stage)[-1]
            if current['status'] in ('skipped','running','checking'):
                raise ValueError('工序已停用或正在检查')
            if current['status']=='passed' and current.get('native_revision')==expected_native_revision:
                raise ValueError('同版网表已登记，请刷新工序')
            try:
                proof = workflow.inspect(project)
                if (proof['artifacts'][workflow.POINTER]!=expected_native_revision
                        or proof['level']!='L3' or proof['status']!='pass'):
                    raise ValueError('需要当前版本的原生图')
            except draft.ERRORS as exc:
                raise ValueError('原理图或上游版本已变化，请刷新后再核对网表') from exc
        return _run(project, stage, cards, expected_native_revision=expected_native_revision)


def _run(project, stage, cards=None, *, expected_native_revision=None):
    state = read_stage(project, stage)
    if state['status'] == 'skipped' or stage==catalog.RESEARCH:
        return state
    root = project / '.pipeline'
    state_path = root / f'{stage}.json'
    card_root = cards or CARDS
    native=stage in IDS[4:] and (project/'native-schematic.json').exists()
    if expected_native_revision is not None and not native:
        raise ValueError('原生工程记录已丢失，请刷新')
    if not native and state.get('native_revision'):
        return dict(state,status='blocked',requires=['原生工程版本记录缺失'])
    from reda.pipeline import evidence
    parents, cache = [], {}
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
                if not missing and parent['status'] == 'passed':
                    descriptor = card_for(project, dep, card_root)
                    digest = card_hash(project,dep,card_root,card=descriptor)
                    checked = evidence.check_evidence(project, parent, descriptor, cache, parents, digest)
                    if checked['verification'] != 'PASS':
                        missing.append(dep)
                parents.append(parent)
        if not missing and (absent := catalog.missing_step(current,parents)):
            missing.append(catalog.restore_hint(absent))
        return missing
    from reda.pipeline.shared import inputs
    versions, unresolved = inputs(project, stage)
    missing = blockers(stage, set()) + unresolved
    if stage==catalog.REQUIREMENTS and not missing and not evidence.report_digest(parents):
        missing.append('请先完成调研和可行性分析')
    if stage in IDS[5:] and 'P4' in catalog.ids(project):
        drawing = read_stage(project,'P4')
        if drawing.get('scope')=='logical_draft' or (native and drawing.get('scope')!='engineering_schematic'):
            missing.append('P5 仅逻辑草案，允许器件预审，需实际器件原理图复验')
        if native and stage in IDS[6:] and read_stage(project,'P5')['status']!='passed':
            missing.append('原生工程需完成器件签认后再进入布局')
    if missing:
        state = {'id': stage, 'status': 'blocked', 'requires': missing}
        store(state_path, state)
        return state
    card = card_for(project,stage,card_root)
    generated = not native and stage=='P4' and card['rule']['kind']=='netlist' and (
        state.get('generated_schematic') or 'schematic-source.json' in state.get('artifacts',{})
        or (project/'schematic-source.json').exists())
    state = {'id': stage, 'status': 'running', 'template_sha256': card_hash(project,stage,card_root,card=card),
             'upstream_revision': evidence.upstream_revision(parents)}
    if generated:
        state['generated_schematic']=True
        state['scope']='logical_draft'
    store(state_path, state)
    state.update(status='checking', artifacts={})
    store(state_path, state)
    try:
        paths = []
        names=card['rule']['files']
        if native:
            from reda.schematic.workflow import inspect
            proof=inspect(project)
            artifacts=proof.pop('artifacts')
            state['native_revision']=artifacts['native-schematic.json']
            if expected_native_revision is not None and state['native_revision']!=expected_native_revision:
                raise ValueError('网表检查期间原生工程已变化')
            if stage in ('P4','P5'):
                state.update(scope=proof['scope'],artifacts=artifacts)
                names=[] if stage=='P4' else [proof['bom'],names[1]]
        for name in names:
            path = (project / name).resolve()
            if not path.is_relative_to(project.resolve()):
                raise ValueError('artifact outside project')
            if stage in IDS and card['rule']['kind']=='review' and not path.is_file():
                if name==names[1]:
                    raise ValueError(f'缺少 {name}：请在本工序点「人工评审」，核对 {names[0]} 并签认当前版本。')
                raise ValueError(f'缺少 {name}：请先准备本工序文档，再由评审人核对。')
            raw = path.read_bytes()
            if stage=='P11' and evidence.sample_on_hold(name,raw):
                raise ValueError(evidence.SAMPLE_HOLD)
            state['artifacts'][name] = hashlib.sha256(raw).hexdigest()
            paths.append(path)
        if generated:
            state['artifacts'].update(_generated_sources(project,state['artifacts']['schematic.net']))
        result = proof if native and stage=='P4' else evaluate(card['rule'], paths)
        attached = {}
        if stage in ('P6','P7','P8','P10') and result['status']=='pass':
            from reda.pipeline import board_evidence
            prior = {'P8':'P7','P10':'P8'}.get(stage)
            parent = next((p for p in parents if p['id']==prior),None)
            payload = paths[0].read_bytes()
            if hashlib.sha256(payload).hexdigest()!=state['artifacts'][names[0]]:
                raise ValueError('检查期间输入文件已变化')
            details, attached = board_evidence.verify(project,stage,payload.decode('utf-8-sig'),parent)
            state['artifacts'].update(attached)
            result.update(details)
        if stage in IDS and card['rule']['kind']=='review':
            review = load_json(paths[1])
            if 'upstream_revision' in review and review['upstream_revision'] != state['upstream_revision']:
                raise ValueError('上游验收版本已变化，请重新人工评审')
            from reda.core.digest import policy_digest
            if attached and review.get('attachments_revision')!=policy_digest(attached):
                raise ValueError('请重新签认当前 PCB 和附件版本')
            if 'inputs_revision' in review and review['inputs_revision']!=policy_digest(versions):
                raise ValueError('共享输入版本已变化，请重新人工评审')
            if 'native_revision' in review and review['native_revision']!=state.get('native_revision'):
                raise ValueError('原生工程版本已变化，请重新人工评审')
            if stage==catalog.REQUIREMENTS:
                result['research_sha256'] = evidence.check_joint_review(project,review,parents,versions)
        if native and stage=='P5':
            if load_json(paths[1]).get('native_revision')!=state['native_revision']:
                raise ValueError('物料签认需要绑定当前工程版本 native_revision')
            result.update(proof)
        if generated:
            result.update(scope='logical_draft',engineering='UNVERIFIED',release='BLOCKED')
    except (OSError, ValueError) as error:
        result = {'status': 'unverified', 'error': str(error)}
    current_versions, pending = inputs(project, stage)
    state.update(status='passed' if result['status'] == 'pass' else 'failed', evidence=result, input_versions=versions)
    if current_versions != versions or pending:
        state.update(status='blocked', requires=pending or ['共享输入已变化，请重新检查'])
    store(state_path, state)
    return state

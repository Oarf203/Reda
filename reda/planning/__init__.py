"""Read-only task planning over H-01, H-02 and the project stage directory."""
from reda.core.arguments import reject_if, require
from reda.core.digest import plan_digest
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from reda import acceptance
from reda.core.jsonio import load_json
from reda.core import security
from reda.pipeline import catalog, stages


WORK = {
    'P0': '汇总调研结果，询问用户、整理需求和验收标准，一次核对两份文档并签认',
    'P1': '调研和可行性分析，比较方案、来源、许可、风险和待确认项，报告直接交给需求确认',
    'P2': '确认设计方案、模块边界和接口',
    'P3': '核算各电源轨的工作区间与功耗余量',
    'P4': '在独立副本核对原理图、接线意图与网表',
    'P5': '核对器件型号、封装和引脚对应关系',
    'P6': '在副本核对布局、板框和去耦距离',
    'P7': '在副本复核走线与网络一致性',
    'P8': '核对电气检查结果和本版 DRC 报告',
    'P9': '审查制造约束与可采购性',
    'P10': '复核同版本制造文件和交付清单',
    'P11': '复核首件测试条件、测量记录与验收差异',
    'P12': '记录复盘结论、未解决问题与适用条件',
}
# Physical observations belong to first-article verification, not schematic review.
OWNERS = {
    'inverter':'P2', 'full_bridge':'P4', 'loss_budget':'P3', 'digital_pi':'P2', 'unipolar_spwm':'P2',
    'reuse':'P1', 'battery_v':'P3', 'lithium':'P3', 'cells':'P3', 'input_v':'P3',
    'usb_c':'P5', 'board_mm':'P6', 'cost_cny':'P9',
}


_digest = plan_digest


def _directory(project):
    if project is None:
        return [(key,f'P{i}',name,False) for i,(key,name) in enumerate(zip(catalog.BUILTINS,catalog.NAMES),1)]
    project = Path(project).resolve()
    root = project/'.pipeline'
    require((root/'P0.json').is_file(), '请选择已初始化的 Reda 项目')
    result = []
    for number,(key,name) in catalog.directory(project).items():
        path = root/(key+'.json')
        state = load_json(path) if path.exists() or key in stages.IDS else {'id':key,'status':'pending'}
        reject_if(state['id']!=key, '项目工序记录不匹配')
        result.append((key,number,name,state['status']=='skipped'))
    return result


def plan_revision(project):
    """Inputs to build() beyond the request: ordered stages, skips and output contracts."""
    return _digest([_directory(project), stages.card_snapshot(project)])


def schedule(tasks):
    """Assign dependency layers, propagating only concrete blockers, not estimated completion."""
    by_id = {t['id']:t for t in tasks}
    reject_if(len(by_id)!=len(tasks), '重复任务编号')
    edges = {k:t['requires'] for k,t in by_id.items()}
    for key,deps in edges.items():
        if len(set(deps))!=len(deps) or not set(deps)<=by_id.keys():
            raise ValueError(f'{key} 包含缺失或重复的依赖')
    graph = TopologicalSorter(edges)
    try:
        graph.prepare()
    except CycleError as exc:
        raise ValueError('循环依赖：'+' → '.join(exc.args[1])) from exc
    layers = []
    result = {}
    while graph.is_active():
        layer = sorted(graph.get_ready())
        layers.append(layer)
        for key in layer:
            task = by_id[key]
            blockers = set(task['gates'])
            for parent in task['requires']:
                blockers.update(result[parent]['blocked_by'])
            status = 'blocked' if blockers else 'waiting' if task['requires'] else 'ready'
            result[key] = dict(task,layer=len(layers),blocked_by=sorted(blockers),status=status)
        graph.done(*layer)
    return list(result.values()),layers


def build(requirements,criteria,*,project=None):
    expected = acceptance.build(requirements)
    reject_if(_digest(expected)!=_digest(criteria), '验收清单与需求版本或当前规则不一致，请重新生成 H2')
    if project is not None:
        project = Path(project).resolve()
    directory = _directory(project)
    cards = stages.card_snapshot(project) if project is not None else None
    reject_if(cards is not None and list(cards)!=[row[0] for row in directory], '工序目录已变化，请重新规划')
    owners = {key:dict(stage_key=key,number=number,name=name) for key,number,name,_ in directory}
    owners['project'] = dict(stage_key='project',number='P0',name='项目主代理')
    tasks = []
    gates = {'skip.'+key:f'{number} {name} 已跳过，需确认替代证据或恢复工序'
             for key,number,name,skipped in directory if skipped}

    def add(key,title,owner,kind,*,requires=(),guards=(),outputs=(),**detail):
        limits = list(guards)
        if 'skip.'+owner in gates:
            limits.append('skip.'+owner)
        tasks.append(dict(id=key,title=title,owner=owners[owner],kind=kind,requires=list(requires),
                          gates=limits,outputs=list(outputs),**detail))

    questions = {q['field']:q['question'] for q in criteria['questions']}
    if questions:
        gates['revise'] = '补齐待确认项，更新 H1、H2 并重新规划'
    gates['approval'] = '需独立审查修改计划、许可和回退方案，并取得本次副本操作授权'
    gates['sample'] = '需提供与本版设计对应的首件和实测记录'
    search = requirements['reference_search']
    if search:
        add('research','按项目想法预查本地参考设计','P1','research',outputs=['候选来源与版本'],
            params=dict(search),scope='local_only')

    by_stage = {key:[] for key in owners}
    for row in criteria['criteria']:
        key = OWNERS.get(row['field'],'P11')
        # Open requirements may depend on research, never the other way around.
        if key=='P1' and row['blocked_by']:
            key = 'P0'
        by_stage[key].append(row)
    previous = []
    for key,_,name,_ in directory:
        guards = []
        if key=='P0':
            for field,question in questions.items():
                add('ask.'+field,question,'P0','clarify',requires=previous,outputs=['确认答复'],field=field)
            previous.extend('ask.'+field for field in questions)
            if questions: guards.append('revise')
        if key=='P1' and search:
            previous.append('research')
        if key=='P4':
            add('review','独立复核差异、证据、许可与回退方案','project','review',
                requires=previous,outputs=['修改计划审查意见'])
            previous = ['review']
            guards.append('approval')
        if key=='P11': guards.append('sample')
        required = []
        for row in by_stage[key]:
            task_id = 'verify.'+row['field']
            deps = list(previous)
            direct = ['ask.'+q for q in row['blocked_by']]
            deps.extend(q for q in direct if q not in deps)
            add(task_id,'核验'+row['label'],key,'verify',requires=deps,guards=guards,
                outputs=[row['evidence_required']],criterion=row['id'],priority=row['priority'],
                target=row['target'],method=row['method'],questions=direct)
            if row['priority']=='required': required.append(task_id)
        card = cards[key] if cards is not None else stages.card_for(None,key)
        add('stage.'+key,WORK.get(key,'复核自定义工序：'+name),key,'stage',
            requires=previous+required,guards=guards,outputs=card['rule']['files'])
        previous = ['stage.'+key]
    reject_if(project is not None and directory!=_directory(project), '工序目录已变化，请重新规划')
    ordered,layers = schedule(tasks)
    ready = [t['id'] for t in ordered if t['status']=='ready']
    return dict(schema='reda.execution_plan.v1',mode='plan_only',requirements_sha256=criteria['requirements_sha256'],
                acceptance_sha256=_digest(criteria),directory_sha256=_digest(directory),tasks=ordered,layers=layers,
                ready=ready,gates=gates,source=criteria['source'],conflicts=criteria['conflicts'],unparsed=criteria['unparsed'])


def validate(plan,requirements,criteria,*,project=None):
    if _digest(plan)!=_digest(build(requirements,criteria,project=project)):
        raise ValueError('计划、需求、验收标准或工序目录已变化，请重新规划')


def ready_task(project, folder: str, task_id: str) -> tuple[dict, str]:
    """Resolve an analysis dispatch against the live plan, never the UI number."""
    project = Path(project).resolve()
    def read(name):
        file = security.safe_path(project,Path(folder)/(name+'.json'))
        reject_if(not folder or Path(folder).is_absolute() or file!=project/folder/(name+'.json'), '计划路径无效')
        return load_json(file)
    plan = read('execution_plan')
    validate(plan,read('requirements'),read('acceptance'),project=project)
    require(task_id in plan['ready'], '计划任务未就绪，请先核对依赖和审批')
    task = next(item for item in plan['tasks'] if item['id']==task_id)
    reject_if(task['owner']['stage_key']=='project' or task['kind']=='clarify', '需要主代理或人工处理')
    return task,plan_digest(plan)

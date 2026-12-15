"""Closed hardware operation vocabulary, keyed by permanent pipeline IDs."""
import math
import re
from pathlib import PurePosixPath

from reda.references.catalog import fingerprint


SKILLS = {
    'edit_schematic': ('P4', 'file net points'),
    'sync_pcb': ('P4', 'pins'),
    'set_value': ('P5', 'ref value'),
    'replace_component': ('P5', 'ref donor'),
    'place_components': ('P6', 'ref x y'),
    'route_pcb': ('P7', 'net points width layer'),
}
LIMIT = 16


def catalog():
    return {name:dict(stage=stage,params=fields.split()) for name,(stage,fields) in SKILLS.items()}


def require(condition,message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value,str) and value.strip()==value and 0<len(value)<=256 and value.isprintable()


def number(value):
    return type(value) in (float,int) and abs(value)<=1e7 and math.isfinite(value)


def _step(step):
    require(isinstance(step,dict) and text(step.get('op')) and step['op'] in SKILLS,'未知硬件技能')
    stage,fields = SKILLS[step['op']]
    require(set(step)=={'op',*fields.split()},'技能参数缺失或包含额外字段')
    for key in fields.split():
        value = step[key]
        if key=='points':
            valid = isinstance(value,list) and 2<=len(value)<=256 and all(
                isinstance(p,list) and len(p)==2 and all(map(number,p)) for p in value)
        elif key=='pins':
            valid = isinstance(value,list) and 1<=len(value)<=128 and all(
                text(p) and re.fullmatch(r'[^.]+\.[^.]+',p) for p in value) and len(set(value))==len(value)
        elif key in ('x','y','width'):
            valid = number(value) and (key!='width' or 0<value<=1000)
        elif key=='layer':
            valid = type(value) is int and value in (1,2)
        elif key=='file':
            valid = text(value) and value.endswith('.esch2') and not any(c in value for c in '\\:') and not (
                PurePosixPath(value).is_absolute() or '..' in PurePosixPath(value).parts)
        else:
            valid = text(value)
        require(valid,'技能参数无效：'+key)
    return stage


def validate(execution,plan,criteria):
    require(isinstance(execution,dict) and set(execution)=={'source','snapshot','operations'},
            '执行清单需要 source、snapshot 和 operations')
    source = execution['source']
    require(text(source) and re.fullmatch(r'engineering/([^./\\:][^/\\:]*)/\1\.eprj3',source),
            '只接受 engineering 下已导入的同名文件夹工程')
    require(isinstance(execution['snapshot'],str) and re.fullmatch('[a-f0-9]{64}',execution['snapshot']),
            '工程快照无效')
    operations = execution['operations']
    require(isinstance(operations,list) and 1<=len(operations)<=LIMIT,f'单次仅允许 1 至 {LIMIT} 项技能操作')
    tasks = {t['id']:t for t in plan['tasks']}
    ids = {c['id'] for c in criteria['criteria']}
    stages,seen = [],set()
    for entry in operations:
        require(isinstance(entry,dict) and set(entry)=={'step','impact','rollback','verify'},
                '每项操作须列出 step、impact、rollback、verify')
        stage = _step(entry['step'])
        task = tasks['stage.'+stage]
        require(set(task['blocked_by'])=={'approval'},'工序存在未解除的前置限制：'+stage)
        require(not stages or tasks['stage.'+stages[-1]]['layer']<=task['layer'],'技能顺序与 H3 工序不一致')
        require(text(entry['impact']) and text(entry['rollback']),'缺少影响或回退措施')
        checks = entry['verify']
        require(isinstance(checks,list) and checks and all(text(k) and k in ids for k in checks)
                and len(set(checks))==len(checks),'技能需要当前 H2 复验项')
        key = fingerprint(entry['step'])
        require(key not in seen,'技能操作重复')
        seen.add(key)
        stages.append(stage)
    return stages

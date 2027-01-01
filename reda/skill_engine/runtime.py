"""Scoped, version-pinned skill use. Text is data, never a tool dispatch."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import json
import re
import time
from uuid import uuid4

from reda.core import security
from reda.core.digest import fingerprint, sha
from reda.core.pagination import page
from reda.core.jsonio import parse_json
from reda.core.preferences import preferences
from reda.core.text import terms
from .instructions import skills
from .numeric import numeric
from . import packages as p

MANUAL = ContextVar('user_skill', default='')
CONCEPTS = (
    ('规格书','specification','spec','需求文档'),
    ('验收','测试用例','acceptance','tdd'),
    ('参考设计','datasheet','数据表','芯片手册','应用笔记'),
    ('拓扑','topology','网表','netlist'),
    ('仿真','模拟实验','simulation','spice'),
    ('故障','排障','排查','诊断','debug','失效'),
    ('复盘','经验沉淀','回顾','retro'),
    ('审查','审计','复核','review'),
    ('工序拆解','任务拆分','任务分解','tickets'),
    ('交接','移交','handoff'),
    ('损耗','效率','功耗预算','efficiency'),
)


@contextmanager
def invocation(question):
    match = re.match(r'^/([a-z0-9-]+)(?:\s|$)',question.strip()) if isinstance(question,str) else None
    token = MANUAL.set(match[1] if match else '')
    try:
        yield
    finally:
        MANUAL.reset(token)


def applies(group, stage, allowed):
    return stage=='project' or all(not pack.meta['stages'] or allowed.intersection(pack.meta['stages'])
                                   for pack in group.values())


def entries(stage, tags=(), *, pool=None):
    if pool is None:
        pool = p.catalog()
    allowed = {stage, *tags}
    for name,pack in pool.items():
        group = {n:pool[n] for n in p.chain(pool,name)}
        if applies(group,stage,allowed):
            digest = fingerprint([s.digest for s in group.values()])
            manual = any(s.meta['manual'] for s in group.values())
            yield f'pack:{name}:{digest}',pack.meta,manual,group


def menu_item(m, manual, group):
    info = [m['description'],m['name'],m['version'],m['license']]
    if m['deps']:
        info.append('依赖 '+' → '.join(list(group)[:-1]))
    if manual:
        info.append('仅手动 /'+m['name'])
    if m['blocked']:
        info.append(f"已隔离 {len(m['blocked'])} 个附件")
    return m['title'],' · '.join(info)


def menu(stage, tags=()):
    return {key:menu_item(m,manual,group) for key,m,manual,group in entries(stage,tags)}


@lru_cache(maxsize=256)
def index_terms(fields, description):
    """Index immutable metadata only. Queries, version activation and permissions stay live."""
    labels = ' '.join(fields).casefold()
    concepts = tuple(group for group in CONCEPTS if any(x in labels for x in group))
    return frozenset(terms(labels)), frozenset(terms(description)), concepts


def score(query, m, wanted=None):
    query = query.casefold()
    if wanted is None:
        wanted = terms(query)
    fields = (m['name'], m['title'], *m['tags'], *m.get('keywords', ()))
    labels, description, groups = index_terms(fields, m['description'])
    exact = any(x.casefold() in query for x in fields if len(x)>=2)
    concepts = sum(any(x in query for x in group) for group in groups)
    return (10*exact + 5*concepts + 3*len(wanted & labels)
            + min(3,len(wanted & description)))


def _reason(query, m, wanted):
    query = query.casefold()
    fields = (m['name'], m['title'], *m['tags'], *m.get('keywords', ()))
    reasons = []
    hit = [x for x in fields if len(x)>=2 and x.casefold() in query]
    if hit:
        reasons.append('匹配「'+hit[0]+'」')
    labels, description, groups = index_terms(fields, m['description'])
    concepts = [group[0] for group in groups if any(x in query for x in group)]
    if concepts:
        reasons.append('概念：'+'、'.join(concepts[:3]))
    overlap = wanted & labels
    if overlap:
        reasons.append('关键词：'+'、'.join(sorted(overlap)[:3]))
    if m.get('manual'):
        reasons.append('仅手动 /'+m['name'])
    return '；'.join(reasons) or '说明匹配'


def recommendations(stage,query,selected,stats=None,tags=()):
    wanted = terms(query)
    for key,m,manual,group in entries(stage, tags):
        explicit = MANUAL.get()==m['name']
        if manual and not explicit:
            continue
        rank = score(query, m, wanted)
        if not rank and not explicit:
            continue
        bonus = 0.0
        if stats:
            item = stats.get(m['name']) or {}
            if item.get('rated'):
                bonus = 0.1*min(3,item.get('useful',0))-0.2*min(3,item.get('incorrect',0))
        reason = '用户显式调用' if explicit else _reason(query,m,wanted)
        if bonus>0:
            reason += '；历史反馈良好'
        elif bonus<0:
            reason += '；历史反馈需复核'
        yield ((1000 if explicit else rank+bonus),dict(
            id=m['name'],name=m['title'],enabled=key in selected,kind='pack',
            steps=len(group),reason=reason))


def discover(project,stage,query):
    from reda.skills.registry import catalog
    from reda.skill_engine import metrics
    selected = preferences(project,stage)['skills']
    aliases = dict(edit_schematic='修改原理图',sync_pcb='同步 PCB',set_value='参数 阻值 容值',
                   replace_component='换料 替换器件',place_components='布局 摆放',route_pcb='布线 走线')
    pool = [dict(id=k,name=name,enabled=k in selected,reason='工具名称匹配') for k,(name,_) in skills().items()]
    pool.extend(dict(id=k,name=aliases.get(k,k),reason='硬件操作匹配',**v,requires='H4 + H5') for k,v in catalog().items()
                if stage in ('project',v['stage']))
    wanted = terms(query)
    ranked = [(len(wanted & terms(row['name']+' '+row['id'])),row) for row in pool]
    try:
        stats = metrics.quality(project,stage)
    except (ValueError, OSError):
        stats = None
    from reda.pipeline import catalog as stage_catalog
    ranked.extend(recommendations(stage,query,selected,stats,stage_catalog.tags(stage,project)))
    return dict(matches=[row for score,row in sorted(ranked,key=lambda pair:-pair[0]) if score][:5])


def enabled(project,actor):
    keys = preferences(project,actor)['skills']
    if any(k.startswith('pack:') for k in keys):
        from reda.pipeline import catalog as stage_catalog
        for key,m,manual,group in entries(actor, stage_catalog.tags(actor,project)):
            if key in keys and (not manual or MANUAL.get()==m['name']):
                yield m['name'],group


def record(project,actor,skill,digest,action,status):
    run = uuid4().hex
    with p.database() as db:
        db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (run,security.key(project),actor,skill,digest,action,status,int(time.time()),None,None))
    return run


def execute(project,actor,tool,args):
    security.deny_if(tool in preferences(project,actor)['disabled'], '此代理已停用该插件')
    if tool=='skill_discover':
        return discover(project,actor,**args)
    skill = args['skill']
    group = dict(enabled(project,actor)).get(skill)
    member = args.get('member',skill)
    security.deny_if(not group or member not in group, '未启用该版本、依赖不符或需要用户手动调用')
    pack = group[member]
    digest = fingerprint([s.digest for s in group.values()])
    file = args.get('file','SKILL.md')
    action = f'{tool}/{member}/{file}'
    try:
        text = p.full(pack).text
        if tool=='skill_read' and file=='@files':
            data = '\n'.join(sorted(text))
        elif file not in text:
            raise ValueError('仅可读取当前技能已登记的文本附件')
        else:
            data = text[file]
        if tool=='skill_run':
            if not file.startswith('scripts/') or not file.endswith('.calc'):
                raise ValueError('仅允许 scripts/*.calc 数值脚本')
            result = dict(numeric(data,args['params']),scope='仅公式计算')
        elif tool=='skill_read':
            offset = args.get('offset',0)
            if not 0<=offset<=len(data):
                raise ValueError('分页越界')
            result = page(data,sha(data.encode()),offset)
        else:
            raise ValueError('无效技能操作')
    except ValueError:
        record(project,actor,skill,digest,action,'FAIL')
        raise
    security.checkpoint()
    run = record(project,actor,skill,digest,action,'PASS')
    receipt = dict(result,run_id=run,skill=skill,member=member,chain=list(group),version=pack.meta['version'],
                   digest=digest,untrusted=member not in p.builtin())
    # Stay below the orchestrator's 2200-character envelope, including its evidence ID.
    if tool=='skill_read':
        while len(json.dumps(receipt,ensure_ascii=False))>2090 and len(receipt['excerpt'])>1:
            receipt['excerpt'] = receipt['excerpt'][:len(receipt['excerpt'])//2]
            receipt['next_offset'] = offset+len(receipt['excerpt'])
    return receipt

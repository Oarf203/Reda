"""L-02. Resolve source-bound modules and enumerate directed interface matches lazily."""
from collections import deque
from itertools import product
import re

from reda.core import security
from . import modules, read

ORDER = ('PASS','UNVERIFIED','FAIL','BLOCKED')


def choices(project, slots):
    if not isinstance(slots,dict) or not 2<=len(slots)<=12:
        raise ValueError('需要 2 至 12 个功能位置')
    result = {}
    for alias, spec in sorted(slots.items()):
        if not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,31}',alias):
            raise ValueError('模块别名无效')
        if isinstance(spec,str) and spec.strip():
            spec = [row['id'] for row in modules.search(project,spec)[:12]]
        if not isinstance(spec,list) or len(spec)>12 or not all(
                isinstance(key,str) and re.fullmatch('[0-9a-f]{64}',key) for key in spec):
            raise ValueError('每个位置需提供检索词或至多 12 个模块摘要')
        result[alias] = list(dict.fromkeys(spec))
    return result


def wiring(selected, fixed):
    ports = {a+'.'+n:p for a,m in selected.items() for n,p in m['ports'].items()}
    if len(ports)>128:
        raise ValueError('自动匹配最多支持 128 个端口')
    inputs = {k:p for k,p in ports.items() if p['direction']=='in'}
    outputs = {k:p for k,p in ports.items() if p['direction']=='out'}
    if not isinstance(fixed,dict) or not fixed.keys()<=inputs.keys() or not all(
            isinstance(k,str) and k in outputs for k in fixed.values()):
        raise ValueError('固定接线需从输入端口映射到输出端口')
    options = []
    for dst,p in sorted(inputs.items()):
        sources = [src for src,q in sorted(outputs.items()) if q['type']==p['type']
                   and src.split('.')[0]!=dst.split('.')[0]]
        if dst in fixed:
            sources = [fixed[dst]]
        sources.sort(key=lambda k: not (outputs[k]['ma']>=p['ma'] and
                     p['voltage'][0]<=outputs[k]['voltage'][0]<=outputs[k]['voltage'][1]<=p['voltage'][1]))
        options.append([[src,dst] for src in sources] or [None])
    for links in product(*options):
        yield [pair for pair in links if pair]


def resolve(project,key,models):
    module = modules.load(project,key)
    source = module['source']
    if source not in models:
        models[source] = read(project,source)
    ir = models[source]
    if ir['snapshot']!=module['snapshot']:
        raise ValueError(source+' 来源版本已变化')
    current = modules.extract(ir,list(module['components']),**{k:module[k] for k in
                              ('name','ports','license','records','rules')})
    if current['id']!=key:
        raise ValueError(source+' 模块内容与当前解析结果不一致')
    return module


def enumerate_matches(project, options, fixed, models):
    loaded = {}
    fallback = product(*options.values())
    pending,seen = deque(),set()
    while True:
        if pending:
            keys,repair = pending.popleft()
        else:
            keys = next(fallback,None)
            if keys is None:
                return
            repair = None
        if keys in seen:
            continue
        seen.add(keys)
        security.checkpoint()
        instances = dict(zip(options,keys))
        try:
            for key in keys:
                if key not in loaded:
                    loaded[key] = resolve(project,key,models)
            selected = {a:loaded[k] for a,k in instances.items()}
            for links in wiring(selected,fixed):
                security.checkpoint()
                check = modules.evaluate(instances,links,lambda k:(project,loaded[k]))
                design = check.pop('design',None)
                row = dict(instances=instances,connections=links,repair=repair,**check)
                yield row,selected,design
                if row['status']!='PASS':
                    for issue in row['failures']+row['blocked']+row['unknown']:
                        alias = issue.split('.',1)[0].split(' ',1)[0]
                        if alias not in instances:
                            continue
                        for key in options[alias]:
                            alternative = tuple(key if a==alias else k for a,k in instances.items())
                            if alternative not in seen:
                                pending.append((alternative,dict(changed=[alias],reason=issue)))
                        break
        except (ValueError,OSError) as exc:
            yield dict(instances=instances,connections=[],status='BLOCKED',blocked=[str(exc)],
                       failures=[],unknown=[],authorized=False),{},None


def match(project,slots,fixed=None,budget=24):
    if type(budget)!=int or not 1<=budget<=100:
        raise ValueError('组合预算需为 1 至 100 的整数')
    options = choices(project,slots)
    attempts = []
    for row,_,_ in enumerate_matches(project,options,{} if fixed is None else fixed,{}):
        attempts.append(row)
        if len(attempts)>=budget:
            break
    attempts.sort(key=lambda a:ORDER.index(a['status']))
    return dict(status=attempts[0]['status'] if attempts else 'BLOCKED',attempts=attempts,
                missing=[k for k,v in options.items() if not v],authorized=False,
                scope='模块来源、报告和接口',budget_reached=len(attempts)==budget)

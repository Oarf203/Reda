"""L-02. Resolve source-bound modules and enumerate directed interface matches lazily."""
from collections import deque
from decimal import Decimal
from itertools import product
import re

from reda.core.arguments import reject_if, require
from reda.core import security
from . import modules

ORDER = ('PASS','UNVERIFIED','FAIL','BLOCKED')
MAX_STEPS = 8192


class SearchLimited(ValueError):
    """A bounded search is inconclusive, never evidence of an unsatisfied interface."""


def named_slots(query):
    require(isinstance(query, str) and len(query) <= 480, '需要逗号分隔的模块名称')
    terms = [term.strip() for term in query.replace('，', ',').split(',')]
    require(2 <= len(terms) <= 12 and all(term and len(term) <= 160 and term.isprintable()
            for term in terms), '请提供 2 至 12 个非空模块名称，每项最多 160 字')
    return {'M'+str(i): term for i, term in enumerate(terms, 1)}


def choices(project, slots, truncated=None):
    require(isinstance(slots,dict) and 2<=len(slots)<=12, '需要 2 至 12 个功能位置')
    result = {}
    for alias, spec in sorted(slots.items()):
        require(re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,31}',alias), '模块别名无效')
        if isinstance(spec,str) and spec.strip():
            found = modules.search(project,spec)
            if len(found)>12 and truncated is not None:
                truncated.append(alias)
            spec = [row['id'] for row in found[:12]]
        if not isinstance(spec,list) or len(spec)>12 or not all(
                isinstance(key,str) and re.fullmatch('[0-9a-f]{64}',key) for key in spec):
            raise ValueError('每个位置需提供检索词或至多 12 个模块摘要')
        result[alias] = list(dict.fromkeys(spec))
    return result


def wiring(selected, fixed):
    ports = {a+'.'+n:p for a,m in selected.items() for n,p in m['ports'].items()}
    reject_if(len(ports)>128, '自动匹配最多支持 128 个端口')
    inputs = {k:p for k,p in ports.items() if p['direction']=='in'}
    outputs = {k:p for k,p in ports.items() if p['direction']=='out'}
    reject_if(not isinstance(fixed,dict) or not fixed.keys()<=inputs.keys() or not all(
              isinstance(k,str) and k in outputs for k in fixed.values()), '固定接线需从输入端口映射到输出端口')
    options, witness = [], []
    capacity = {key: Decimal(str(p['ma'])) for key,p in outputs.items()}
    for dst,p in sorted(inputs.items()):
        sources = [src for src,q in sorted(outputs.items()) if q['type']==p['type']
                   and src.split('.')[0]!=dst.split('.')[0]]
        if dst in fixed:
            sources = [fixed[dst]]
        valid = [k for k in sources if outputs[k]['type']==p['type'] and
                 k.split('.')[0]!=dst.split('.')[0] and outputs[k]['ma']>=p['ma'] and
                 p['voltage'][0]<=outputs[k]['voltage'][0]<=outputs[k]['voltage'][1]<=p['voltage'][1]]
        if sources:
            witness.append([(valid or sources)[0], dst])
        options.append((dst, Decimal(str(p['ma'])), valid))
    # Fail fast on scarce or high-current inputs. Preserve the public link order.
    options.sort(key=lambda item: (len(item[2]), -item[1], item[0]))
    links = {}
    steps, found = 0, False
    def visit(pos):
        nonlocal steps, found
        if pos == len(options):
            found = True
            yield [[src,dst] for dst,src in sorted(links.items())]
            return
        dst, demand, candidates = options[pos]
        for src in candidates:
            steps += 1
            if steps > MAX_STEPS:
                raise SearchLimited('接线搜索达到上限，请缩小候选或固定部分接线')
            if not steps % 256:
                security.checkpoint()
            if demand > capacity[src]:
                continue
            capacity[src] -= demand
            links[dst] = src
            yield from visit(pos+1)
            capacity[src] += demand
    yield from visit(0)
    if not found:
        # Retain one actual failure for diagnostics and local replacement.
        yield witness


def enumerate_matches(project, options, fixed, models):
    loaded = {}
    if not all(options.values()):
        # An empty slot makes the product empty. Validate each remaining position
        # before treating the missing name as evidence for an external lookup.
        for alias,keys in options.items():
            if not keys:
                continue
            for key in keys:
                security.checkpoint()
                try:
                    item = modules.resolve(project,key,models)
                    check = modules.review(project,item)
                    if check['status']=='PASS':
                        break
                    reasons = check['failures']+check['unknown']+check['blocked']
                except (security.AccessDenied,security.ApprovalRequired):
                    raise
                except (ValueError,OSError) as exc:
                    security.checkpoint()
                    reasons = [str(exc)]
            else:
                yield dict(instances={alias:key},connections=[],status='BLOCKED',inputs_ready=False,
                           blocked=[alias+' 没有可核验版本 · '+'，'.join(reasons)],
                           failures=[],unknown=[],authorized=False),{},None
        return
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
                    loaded[key] = modules.resolve(project,key,models)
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
        except (security.AccessDenied, security.ApprovalRequired):
            raise
        except (ValueError,OSError) as exc:
            security.checkpoint()
            yield dict(instances=instances,connections=[],status='BLOCKED',blocked=[str(exc)],
                       failures=[],unknown=[],search_limited=isinstance(exc,SearchLimited),authorized=False),{},None


def diagnostics(options, attempts, budget, truncated):
    missing = [key for key, values in options.items() if not values]
    limited = len(attempts) >= budget or bool(truncated) or any(a.get('search_limited') for a in attempts)
    found = any(a['status']=='PASS' for a in attempts)
    gaps = [dict(slot=key, code='missing') for key in missing]
    if not found:
        for row in attempts:
            for gap in row.get('gaps', []):
                if gap not in gaps and len(gaps)<32:
                    gaps.append(gap)
    return dict(missing=missing, gaps=gaps, budget_reached=len(attempts)>=budget,
                truncated_slots=truncated, search_limited=limited)


def search_gaps(plan, slots):
    """A failed connection can justify a new search. A stopped search cannot."""
    incomplete = plan['search_limited'] or any(not row.get('inputs_ready') or not row.get('gaps')
                                                for row in plan['attempts'])
    if plan['candidate']:
        return [], False
    gaps = []
    for item in plan['gaps']:
        gap = dict(item)
        if not incomplete and item['code'] in ('missing','capacity','voltage','interface','missing_output'):
            gap['search'] = dict(kind='module', query=slots[item['slot']], module_query=','.join(slots.values()))
        gaps.append(gap)
    return gaps, incomplete


def match(project,slots,fixed=None,budget=24):
    reject_if(type(budget)!=int or not 1<=budget<=100, '组合预算需为 1 至 100 的整数')
    truncated = []
    options = choices(project,slots,truncated)
    attempts = []
    for row,_,_ in enumerate_matches(project,options,{} if fixed is None else fixed,{}):
        attempts.append(row)
        if len(attempts)>=budget:
            break
    attempts.sort(key=lambda a:ORDER.index(a['status']))
    return dict(status=attempts[0]['status'] if attempts else 'BLOCKED',attempts=attempts,
                **diagnostics(options,attempts,budget,truncated),authorized=False,
                scope='模块来源、报告和接口')

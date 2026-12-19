"""Bounded numeric studies and hard-gated option ranking. No code or file execution."""
import re
import ast
from reda.core.digest import fingerprint
from reda.core.expression import calculate


def _number(value):
    if type(value) not in (int,float) or not -1e100 <= value <= 1e100:
        raise ValueError('需要有限数值，绝对值不超过 1e100')
    return float(value)


def _records(values):
    if not isinstance(values,dict) or not 1<=len(values)<=32:
        raise ValueError('需要 1–32 个具名对象')
    for key,row in values.items():
        if (not isinstance(key,str) or not key.strip() or len(key)>64 or not isinstance(row,dict)):
            raise ValueError('名称或记录无效')
    return values.items()


def sweep(params):
    """Run one scalar formula over bounded input cases, with explicit tolerances."""
    if not isinstance(params,dict) or set(params)!={'formula','bounds','cases'}:
        raise ValueError('需要 formula、bounds 和 cases')
    formula = params['formula']
    bounds = params['bounds']
    if not isinstance(formula,str) or not formula.strip() or len(formula)>1024:
        raise ValueError('公式长度须为 1–1024 字符')
    try:
        ast.parse(formula,mode='eval')
    except (SyntaxError,RecursionError) as exc:
        raise ValueError('只允许单个表达式，不能改写参数') from exc
    if not isinstance(bounds,dict) or not 1<=len(bounds)<=16:
        raise ValueError('需要 1–16 个参数范围')
    for key,span in bounds.items():
        if (not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,31}',key) or not isinstance(span,list)
                or len(span)!=2 or _number(span[0])>_number(span[1])):
            raise ValueError('参数范围无效')
    rows = {}
    for name,values in _records(params['cases']):
        if values.keys()!=bounds.keys():
            raise ValueError('工况参数与范围声明不一致')
        assignments = []
        for key,(low,high) in bounds.items():
            x = _number(values[key])
            if not low<=x<=high:
                raise ValueError(f'{name} 参数 {key} 越界')
            assignments.append(f'{key}={x!r}')
        rows[name] = calculate('\n'.join(assignments+[formula]))['value']
    return dict(values=rows,inputs=params,revision=fingerprint(params),scope='数值模型，未验证实物',authorized=False)


def compare(params):
    """Require a hard limit per metric, then rank feasible alternatives by weighted loss."""
    if not isinstance(params,dict) or set(params)!={'criteria','options'}:
        raise ValueError('需要 criteria 和 options')
    criteria, options = params['criteria'], params['options']
    for key,rule in _records(criteria):
        if (set(rule)!={'min','max','weight','prefer'} or rule['prefer'] not in ('min','max')
                or _number(rule['min'])>=_number(rule['max']) or _number(rule['weight'])<0):
            raise ValueError('每项指标须有上下界、非负权重和偏好方向 min/max')
    total = sum(c['weight'] for c in criteria.values())
    if not total:
        raise ValueError('至少一项指标权重为正')
    rows, ranking = {}, []
    for name,values in _records(options):
        if values.keys()-criteria.keys():
            raise ValueError('方案含未声明指标')
        missing, violations, loss = [], [], 0.0
        for key,c in criteria.items():
            if values.get(key) is None:
                missing.append(key)
                continue
            value = _number(values[key])
            if not c['min']<=value<=c['max']:
                violations.append(key)
                continue
            fraction = (value-c['min'])/(c['max']-c['min'])
            loss += c['weight']*(fraction if c['prefer']=='min' else 1-fraction)
        state = 'FAIL' if violations else 'UNVERIFIED' if missing else 'PASS'
        rows[name] = dict(status=state,missing=missing,violations=violations)
        if state=='PASS':
            rows[name]['score'] = round(100*(1-loss/total),6)
            ranking.append(name)
    ranking.sort(key=lambda n:(-rows[n]['score'],n))
    return dict(status='PASS' if ranking else 'BLOCKED',ranking=ranking,options=rows,
                inputs=params,revision=fingerprint(params),scope='仅比较所给条件，不能视为工程签认',authorized=False)

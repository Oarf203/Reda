"""L-03. Project-owned, dated part offers. Suggestions never change a source BOM."""
from collections import Counter
from datetime import date
from types import SimpleNamespace
import json

from reda.checks import electrical
from reda.core.digest import sha
from reda.core.jsonio import _unique_object
from . import checked, read

CATALOG = 'parts/catalog.json'


def catalog(project):
    if not (project/CATALOG).exists():
        return {},None
    path = checked(project,CATALOG)
    if path.stat().st_size>2**20:
        raise ValueError('物料表超过 1 MiB')
    raw = path.read_bytes()
    table = json.loads(raw,object_pairs_hook=_unique_object)
    if not isinstance(table,dict) or len(table)>2000:
        raise ValueError('物料表需要型号映射，最多 2000 项')
    for mpn,row in table.items():
        electrical._label(mpn)
        if not isinstance(row,dict) or set(row)-{'package','pins','source','date','stock','fen',
                                               'alternatives','supply_v','value','manual'}:
            raise ValueError('物料字段无效 '+mpn)
        for k in ('package','source','date'):
            electrical._label(row.get(k))
        date.fromisoformat(row['date'])
        for k in ('stock','fen'):
            if type(row.get(k))!=int or not 0<=row[k]<=10**10:
                raise ValueError('库存和单价分需为非负整数')
        pins = row.get('pins')
        if not isinstance(pins,dict) or not pins:
            raise ValueError('物料需有引脚功能映射')
        for k,v in pins.items():
            electrical._label(k)
            electrical._label(v)
        alts = row.get('alternatives',[])
        if not isinstance(alts,list) or len(alts)>20 or any(not isinstance(m,str) or m==mpn for m in alts):
            raise ValueError('替代料清单无效')
        if 'supply_v' in row:
            electrical._interval(row['supply_v'])
            electrical._label(row.get('manual'))
    return table,sha(raw)


def compatibility(part,row,check=None):
    if not row:
        return dict(status='UNVERIFIED',unknown=['未收录'],failures=[])
    errors,missing = [],[]
    package = part.get('package') or part.get('footprint_name')
    if not package:
        missing.append('原件封装不明')
    elif package!=row['package']:
        errors.append('封装不符')
    pins = part['pins']
    if pins.keys()!=row['pins'].keys():
        errors.append('引脚编号不符')
    names = part.get('pin_names') or {}
    kind = part.get('kind')
    if kind in ('resistor','capacitor'):
        values = [electrical.passive(obj.get('value'),kind) for obj in (part,row)]
        if None in values:
            missing.append('缺少有效标称值')
        elif values[0]!=values[1]:
            errors.append('阻容标称值不符')
    else:
        for k in pins:
            if not names.get(k):
                missing.append('缺少引脚功能 '+k)
            elif names[k].upper()!=row['pins'].get(k,'').upper():
                errors.append('引脚功能不符 '+k)
    if check or 'supply_v' in row:
        v = (check or {}).get('actual_v')
        limits = row.get('supply_v')
        if not v or not limits:
            missing.append('工作电压或手册范围不明')
        elif limits[0]>v[0] or limits[1]<v[1]:
            errors.append('手册供电范围不符')
    return dict(status='FAIL' if errors else 'UNVERIFIED' if missing else 'PASS',
                failures=errors,unknown=missing)


def audit(components,checks,table):
    quantities = Counter(p.get('mpn','') for p in components.values())
    total,lines,errors,missing = 0,{},[],[]
    for ref,part in sorted(components.items()):
        model = part.get('mpn','')
        row = table.get(model)
        check = checks.get(ref)
        result = compatibility(part,row,check)
        alternatives = []
        if row:
            total += row['fen']
            if row['stock']<quantities[model]:
                errors.append(ref+' 库存不足')
            for mpn in row.get('alternatives',[]):
                alt = table.get(mpn)
                alternatives.append(dict(mpn=mpn,offer=alt,**compatibility(part,alt,check)))
        errors.extend(ref+' '+s for s in result['failures'])
        missing.extend(ref+' '+s for s in result['unknown'])
        kind = part.get('kind')
        si = electrical.passive(part.get('value'),kind) if kind in ('resistor','capacitor') else None
        lines[ref] = dict(mpn=model,offer=row,alternatives=alternatives,nominal_si=si,rule=check,**result)
    return dict(status='FAIL' if errors else 'UNVERIFIED' if missing else 'PASS',lines=lines,
                failures=errors,unknown=missing,total_fen=total if all(m in table for m in quantities) else None,
                scope='本地报价、数量、封装、引脚与已声明参数，替代料仅供复核')


def inspect(project,source,snapshot):
    ir = read(project,source)
    if ir['snapshot']!=snapshot:
        raise ValueError('物料工程版本变化')
    table,digest = catalog(project)
    return dict(snapshot=snapshot,catalog=digest,branches=ir['branches'],authorized=False,
                **audit(ir['components'],{c['ref']:c for c in ir['constraints']},table))


def screen(project,source,snapshot,ref,candidates):
    """Compare declared offers against observed pins and reviewed supply constraints."""
    from pathlib import Path
    ir = read(project,source)
    if ir['snapshot']!=snapshot:
        return dict(status='BLOCKED',reason='物料工程版本变化',snapshot=ir['snapshot'],authorized=False)
    if not isinstance(ref,str) or ref not in ir['components']:
        raise ValueError('请指定存在的器件位号')
    if (not isinstance(candidates,list) or not 1<=len(candidates)<=20 or
            any(not isinstance(m,str) or not m.strip() or m!=m.strip() for m in candidates)
            or len({m.upper() for m in candidates})!=len(candidates)):
        raise ValueError('需要 1–20 个不重复的候选料号')
    part = ir['components'][ref]
    table,digest = catalog(project)
    inputs = {(Path(source).parent/k).as_posix():v for k,v in ir['files'].items()}
    if digest:
        inputs[CATALOG] = digest
    rows = screen_rows(ir,ref,part,table,candidates)
    eligible = [m for m,row in rows.items() if row['status']=='PASS']
    return dict(status='PASS' if eligible else 'BLOCKED',snapshot=snapshot,source=source,ref=ref,
                catalog=digest,inputs=inputs,candidates=rows,eligible=eligible,authorized=False,
                scope='单个位号的本地报价、封装、引脚功能和手册供电范围，不能自动替换或批准采购')


def screen_rows(ir,ref,part,table,candidates):
    """Share the loaded revision and catalog across BOM lines."""
    rows = {}
    for mpn in candidates:
        offer = table.get(mpn)
        proof = ir['manual_evidence'].get(mpn.upper())
        circuit = SimpleNamespace(parts={ref:dict(mpn=mpn)},pins={ref:part['pins']},voltages=ir['rails'])
        check = next(iter(electrical.supply_checks(circuit,ir['datasheets'])),None)
        result = compatibility(part,offer,check)
        errors,missing = result['failures'],result['unknown']
        if not proof:
            missing.append('缺少本版已复核手册表格与页码')
        if not check or check['status']=='unverified':
            missing.append(check['reason'] if check else '缺少推荐工作条件')
        elif check['status']=='fail':
            errors.append(check['reason'])
        if offer:
            if offer['stock']<1:
                errors.append('候选库存不足')
            if proof and check and offer.get('supply_v') and offer['supply_v']!=check.get('recommended_v'):
                errors.append('报价表供电限值与已复核手册不符')
        state = 'FAIL' if errors else 'UNVERIFIED' if missing else 'PASS'
        rows[mpn] = dict(status=state,failures=errors,unknown=missing,offer=offer,
                         supply=check,manual=proof)
    return rows

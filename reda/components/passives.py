"""Compare declared R/C values to a separate specification, library and ENET."""
import math
import re

from reda.checks.electrical import passive
from reda.core.arguments import invalid_if
from reda.core.contracts import assessment


def _kind(ref):
    if re.fullmatch(r'[RC][1-9][0-9]*',ref):
        return 'resistor' if ref[0]=='R' else 'capacitor'


def _percent(text):
    if isinstance(text,str) and (m:=re.fullmatch(r'(?:±|\+/-)?\s*(\d{1,2}(?:\.\d{1,6})?)\s*%',text.strip())):
        return float(m[1])


def _attribute(ref,row,key,labels,parse):
    direct = parse(row.get(key))
    desc = row.get('description')
    if not isinstance(desc,str) or len(desc)>8192:
        return direct
    matches = re.findall(r'(?:^|[;；])\s*(?:'+labels+r')\s*[:：]\s*([^;；\n]*)',desc,re.I)
    if not matches:
        return direct
    if len(matches)!=1:
        return
    value = parse(matches[0].strip())
    invalid_if(direct is not None and value is not None and not math.isclose(direct,value),
               f'{ref} {key} 与器件描述冲突，请复核来源')
    return direct if row.get(key) else value


def _read(ref,kind,row):
    labels = '阻值|Resistance' if kind=='resistor' else '容值|Capacitance'
    return (_attribute(ref,row,'Value',labels,lambda v:passive(v,kind)),
            _attribute(ref,row,'Tolerance','精度|容差|Tolerance',_percent))


def ratings(ref,device):
    """Persist only recognized numbers. Never derive values from a part number."""
    if kind:=_kind(ref):
        value,tol = _read(ref,kind,device)
        if value:
            row = dict(ohm=value) if kind=='resistor' else dict(nF=float(f'{value*1e9:.15g}'))
            if tol is not None:
                row['tolerance_pct'] = tol
            return row


def _specified(ref,entry):
    kind = _kind(ref)
    invalid_if(not kind or not isinstance(entry,dict) or set(entry)!={'value','tolerance_pct'},
               ref+' 仅支持阻容要求 value、tolerance_pct')
    value,tol = passive(entry['value'],kind),entry['tolerance_pct']
    invalid_if(value is None or type(tol) not in (int,float) or not 0<=tol<100,
               ref+' 阻容要求的数值、单位或公差无效')
    return value,tol


def merge(local,report):
    for ref in local.keys() & report.keys():
        a,b = _specified(ref,local[ref]),_specified(ref,report[ref])
        invalid_if(not math.isclose(a[0],b[0]) or a[1]>b[1],ref+' 要求与调研分压条件冲突')
    return report | local


def _declared(ref,part):
    row = part['chosen'].get('ratings',{})
    if not isinstance(row,dict):
        return None,None
    units = {'ohm':1} if ref.startswith('R') else {'nF':1e-9,'pF':1e-12,'uF':1e-6,'F':1,'farad':1}
    values = []
    for key,scale in units.items():
        if key in row:
            v = row[key]
            invalid_if(type(v) not in (int,float) or not 0<v<=1e30,ref+' 无效的 '+key)
            values.append(v*scale)
    invalid_if(any(not math.isclose(x,values[0]) for x in values),ref+' 多个标称值冲突')
    tol = row.get('tolerance_pct')
    invalid_if(tol is not None and (type(tol) not in (float,int) or not 0<=tol<100),ref+' 标称公差无效')
    return (values[0] if values else None),tol


def _format(ref,value,tol):
    if value is None:
        return '标称值未知'
    if ref[0]=='C':
        text = f'{value*1e9:g}nF'
    else:
        text = f'{value/1000:g}kΩ' if value>=1000 else f'{value:g}Ω'
    return text+('' if tol is None else f' ±{tol:g}%')


class Conflict(ValueError):
    def __init__(self,refs,source,wanted,observed):
        self.refs,self.source = refs,source
        self.expected,self.actual = _format(refs[0],*wanted),_format(refs[0],*observed)
        super().__init__(f"{'、'.join(refs[:12])} {source} 要求 {self.expected}，实选 {self.actual}")


def check(ir,devices=None,export=None):
    """A missing independent target, value or tolerance is not a successful check."""
    rules = ir.get('requirements',{})
    invalid_if(not isinstance(rules,dict) or rules.keys()-ir['components'].keys(),'阻容要求含未知位号')
    unknown,checked,total,conflicts = [],0,0,{}
    for ref,part in ir['components'].items():
        kind = _kind(ref)
        target = _specified(ref,rules[ref]) if ref in rules else None
        if not kind:
            continue
        total += 1
        declared = _declared(ref,part)
        code = part['chosen']['code']
        sources = [('预选',declared)]
        if devices is not None:
            sources.append(('器件库',_read(ref,kind,devices[code])))
        if export is not None:
            sources.append(('ENET',_read(ref,kind,export[ref])))
        if not target:
            unknown.append(ref+' 缺少独立阻容要求')
        value,tol = (None,None)
        for source,pair in sources:
            actual,precision = pair
            if target and ((actual is not None and not math.isclose(actual,target[0]))
                           or (precision is not None and precision>target[1])):
                conflicts.setdefault((code,source,target,pair),[]).append(ref)
                break
            if ((actual is not None and value is not None and not math.isclose(actual,value))
                    or (precision is not None and tol is not None and precision!=tol)):
                conflicts.setdefault((code,source,(value,tol),pair),[]).append(ref)
                break
            if actual is not None:
                value = actual
            if precision is not None:
                tol = precision
            if source!='预选' and None in pair:
                unknown.append(f'{ref} {source} 缺少可核验的标称值或公差')
        if target and len(sources)>1 and all(None not in pair for _,pair in sources[1:]):
            checked += 1
    if conflicts:
        (_,source,wanted,observed),refs = next(iter(conflicts.items()))
        raise Conflict(refs,source,wanted,observed)
    if not total:
        return dict(status='UNVERIFIED',applicable=False,checked=0,scope='无可核对的阻容位号',unknown=[],failures=[])
    if rules and devices is None and export is None:
        unknown.append('需用实际器件库及导出网表核对')
    return assessment([],unknown,applicable=True,checked=checked,total=total,
                      scope='仅阻容标称值与公差，偏压和温度下的有效容值需独立核实')

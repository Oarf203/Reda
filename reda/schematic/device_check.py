"""Compare staged placements with chosen parts. No wires, substitution, or sign-off."""
from collections import Counter

from reda.components import passives, verify_device
from .audit import _drc_summary


def _short(value):
    if type(value) is int:
        return value
    return ' '.join(str(value).split())[:96] if value is not None else '缺失'


class Mismatch(ValueError):
    def __init__(self,source,ref,code,field,expected,actual):
        expected,actual = _short(expected),_short(actual)
        self.detail = dict(status='BLOCKED',authorized=False,source=source,ref=ref,code=code,
                           field=field,expected=expected,actual=actual)
        name = {'code':'料号','mpn':'型号','package':'封装','pin_count':'引脚数量',
                'pinNumber':'引脚编号','pinName':'引脚功能','pins':'引脚定义'}.get(field,field)
        super().__init__(f'器件预检未通过 {ref} {code} · {name} 预期 {expected}，实际 {actual}')


def catalogue(ir,devices):
    for ref,comp in ir['components'].items():
        chosen = comp['chosen']
        code = chosen['code']
        device = devices.get(code,{})
        for field in ('code','mpn','package','pins'):
            expected,actual = chosen[field],device.get(field)
            if actual!=expected:
                if field=='pins' and isinstance(actual,dict):
                    n = next(k for k in sorted(set(expected)|set(actual)) if k not in expected or k not in actual or expected[k]!=actual[k])
                    expected,actual = n+' '+str(expected.get(n)),n+' '+str(actual.get(n))
                raise Mismatch('library',ref,code,field,expected,actual)
        verify_device(chosen,device)
    try:
        return passives.check(ir,devices)
    except passives.Conflict as exc:
        code = ir['components'][exc.refs[0]]['chosen']['code']
        failure = Mismatch('library','、'.join(exc.refs[:12]),code,'阻容标称值与公差',exc.expected,exc.actual)
        failure.detail.update(ref=exc.refs[0],refs=exc.refs)
        raise failure from exc


def placed(ir,geometry,refs):
    if set(geometry)!=set(refs):
        raise ValueError('试放后位号与本页清单不一致')
    for ref in refs:
        item = geometry[ref]
        comp = ir['components'][ref]
        part = comp['chosen']
        code = part['code']
        for field in ('code','mpn','package'):
            actual = item.get('identity',{}).get(field)
            # Not all editor builds expose the instance attributes. The final
            # saved BOM, symbol/footprint identity and PCB audit always apply.
            if actual is not None and actual!=part[field]:
                raise Mismatch('placement',ref,code,field,part[field],actual)
        expected = comp['pin_names']
        pins = item.get('pins')
        if not isinstance(pins,list) or len(pins)!=len(expected):
            raise Mismatch('placement',ref,code,'pin_count',len(expected),
                           len(pins) if isinstance(pins,list) else None)
        numbers = [str(p.get('pinNumber')) for p in pins]
        counts = Counter(numbers)
        if len(counts)!=len(numbers) or set(counts)!=set(expected):
            missing = sorted(set(expected)-set(numbers))
            extras = sorted(n for n,count in counts.items() if n not in expected or count>1)
            raise Mismatch('placement',ref,code,'pinNumber',','.join(missing),','.join(extras))
        for n,pin in zip(numbers,pins,strict=True):
            name = pin.get('pinName') or n
            if name!=expected[n]:
                raise Mismatch('placement',ref,code,'pinName',n+' '+expected[n],n+' '+str(name))


def check_rules(ir,drc):
    if not isinstance(drc,list):
        raise ValueError('器件属性预检未返回原生检查结果，请核对编辑器状态')
    # An unwired sheet can legitimately have unconnected pins. Only the
    # component attribute rule is meaningful here. Final DRC must still be [].
    bad = [item for item in drc if isinstance(item,dict) and item.get('rule')=='ATTRMATCHCODE']
    parts = ir['components']
    if bad:
        refs = [str(p.get('name','')).split('(')[0] for row in bad for p in row.get('primitives',[])
                if isinstance(p,dict)]
        ref = next((r for r in refs if r in parts),'未定位')
        code = parts[ref]['chosen']['code'] if ref in parts else ''
        raise Mismatch('drc',ref,code,'ATTRMATCHCODE','型号与料号匹配',_drc_summary(bad))
    return dict(status='pass',scope='placed_devices',authorized=False,parts=len(parts),
                pins=sum(len(p['pins']) for p in parts.values()),rule='ATTRMATCHCODE')

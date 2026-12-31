"""Offline schematic fixtures; mutations exist only in memory."""
import hashlib
import json
from copy import deepcopy

from reda.checks import netlist, schematic
from reda.core.jsonio import load_json


SAMPLE = 'schematic-v1.esch2'
R3_OFFLINE = 'projects/BREATH-555-R3/checks/offline'


def evaluate(examples):
    cases = []
    source = examples / SAMPLE
    board = examples.parent / R3_OFFLINE
    enet = board / 'pins.enet.json'
    spec = board / 'intent.json'
    paths = (source, enet, spec)
    try:
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
        raw = source.read_bytes()
        document, intent = load_json(enet), load_json(spec)
        for title, page, target, patch, expected, codes, reason in [
            ('页面与符号库隔离', 'demo-page', None, {}, 'pass', [], ''),
            ('多段线中点', 'demo-page', 'v-label', {'x':20,'y':10}, 'pass', [], ''),
            ('页面 UUID 不符', 'other', None, {}, 'unverified', [], '找不到指定'),
            ('重复位号', 'demo-page', 'c-ref', {'value':'u2'}, 'fail', ['DUPLICATE_DESIGNATOR'], ''),
            ('标签落在另一网络', 'demo-page', 'v-label', {'x':10,'y':30}, 'fail', ['LABEL_OFF_WIRE'], ''),
            ('网络引用不存在', 'demo-page', 'g-label', {'parentId':'absent'}, 'fail', ['ORPHAN_NET'], ''),
            ('同组网络名冲突', 'demo-page', 'g-label', {'parentId':'supply','x':20,'y':20}, 'fail', ['CONFLICTING_NET'], ''),
            ('零长度导线', 'demo-page', 'g1', {'endX':20}, 'fail', ['ZERO_LENGTH','LABEL_OFF_WIRE'], ''),
            ('导线丢失所属组', 'demo-page', 's2', {'lineGroup':'missing'}, 'fail', ['ORPHAN_LINE'], ''),
            ('标签坐标缺失', 'demo-page', 'g-label', {'x':None}, 'unverified', [], '坐标无效'),
        ]:
            data = raw
            if target:
                lines = raw.decode('utf-8-sig').splitlines()
                for i,line in enumerate(lines):
                    header,body = line.removesuffix('|').split('||',1)
                    if json.loads(header).get('id') == target:
                        lines[i] = header+'||'+json.dumps(json.loads(body) | patch)+'|'
                        break
                else:
                    raise ValueError('样例缺少图元 '+target)
                data = '\n'.join(lines).encode()
            result = schematic.audit(data,page)
            found = [issue['code'] for issue in result.get('issues',[])]
            ok = result['status']==expected and sorted(found)==sorted(codes)
            if expected=='pass':
                ok = ok and result.get('counts')==dict(designators=2,wires=2,segments=3,labels=2,nets=2)
            elif expected=='unverified':
                ok = ok and reason in result.get('error','')
            cases.append(dict(case=title,expected=expected,actual=result['status'],ok=ok,
                              expected_codes=codes,issues=result.get('issues',[]),error=result.get('error')))
        # This ENET and its intent are a separate matched pair, not an export of the geometry fixture.
        for title,ref,pin,new,old in [('引脚错接','U2','8','GND','BAT'),('空接脚被接入','J1','4','VBAT','')]:
            changed = deepcopy(document)
            changed['components'][ref]['pinInfoMap'][pin]['net'] = new
            result = netlist.compare(changed,intent)
            diff = result['differences']
            ok = result['status']=='fail' and diff==[dict(pin=ref+'.'+pin,expected=old,actual=new)]
            cases.append(dict(case=title,expected='fail',actual=result['status'],ok=ok,differences=diff))
        unchanged = all(hashlib.sha256(p.read_bytes()).hexdigest()==before[p.name] for p in paths)
        return dict(ok=unchanged and len(cases)==12 and all(c['ok'] for c in cases),
                    total=12,cases=cases,unchanged=unchanged,sha256=before)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        return dict(ok=False,total=12,cases=cases,error='原理图样例不可用：'+str(exc))

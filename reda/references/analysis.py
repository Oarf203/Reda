"""F-05. Rank by evidence. Keep unknown conditions separate from failed checks."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from reda.core.contracts import reasons_for
from reda.checks import datasheet, electrical, topology
from reda.core import security
from reda.core.jsonio import _unique_object
from reda.hardware_ir import _circuit, netlist_conflicts
from reda.ops import evidence
from .catalog import fingerprint
from .content import features, metadata

WEIGHTS = dict(function=25, electrical=20, measured=15, completeness=10,
               availability=10, adaptation=10, manufacturing=5, provenance=5)
ALIASES = (('呼吸灯','呼吸','breathing','breath','ramp_led'), ('运放','opamp','op amp'),
           ('降压','buck'), ('升压','boost'), ('充电','charger','charging'),
           ('定时器','timer'), ('稳压','regulator'), ('电池','battery'),
           ('闪烁','blink','switched_led'), ('分压','divider'), ('usb-c','type-c','typec'))


ALIASES += (('门磁','磁控开关','门磁开关','door contact','reed switch'),
            ('柜灯','衣柜灯','cabinet light','closet light'),('柜门','门控','door switch','door sensor'),
            ('逆变器','inverter'),('全桥','full_bridge','full bridge','h-bridge'),
            ('单极性spwm','unipolar spwm','spwm'),('数字pi','digital pi'),
            ('温湿度','temperature humidity'),('损耗优化','power loss'),('锂电池','li-ion'),
            ('蓝牙','bluetooth'),('wi-fi','wifi'),('无线','wireless'),('低功耗','low power'))


def terms(text):
    text = text.casefold()
    found = []
    for group in ALIASES:
        if any(alias in text for alias in group):
            found.append(group)
            for alias in group:
                text = text.replace(alias,' ')
    for token in re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]{2,}',text):
        if token not in ('design','board','reference','电路','设计','做一个','参考','pcb','用','方案'):
            found.append((token,))
    return list(dict.fromkeys(found))


def matches(query, candidate, extra=''):
    text = ' '.join([candidate['title'],candidate['tags'],extra,
                     *(f['path'] for f in candidate['files'])]).casefold()
    groups = terms(query)
    matched = [g[0] for g in groups if any(t in text for t in g)]
    return matched, len(groups)


_GENERIC = {'led','灯','电池','电源','供电','干电池','发光二极管','battery','power','aa','aaa','usb','电阻','电容'}
WEAK = '弱相关，仅命中通用词，缺少功能或使用情景依据'


def weak_match(query, matched):
    """A generic query is still searchable. A specific use case needs a specific match."""
    return bool(matched and all(term.casefold() in _GENERIC for term in matched)
                and any(group[0] not in _GENERIC and not group[0].isdigit() for group in terms(query)))


def design_part(check, *, source):
    """Project a supply_checks row onto design.parts without importing a verdict.

    Keep pin voltages local to the checked ordering code. A board's requested
    input range, file revision and manual revision are independent facts.
    """
    model = check.get('model')
    rail = dict(source=source)
    part = dict(ref=check['ref'], supply=rail)
    if not model:
        return part
    part['mpn'] = rail['mpn'] = model
    pins = check.get('pins', {})
    if pins and all(pins.values()):
        rail['pins'] = dict(pins)
    if 'actual_v' in check:
        rail['actual_v'] = list(check['actual_v'])
    if check.get('source') and 'recommended_v' in check:
        sheet = dict(mpn=model, source=check['source'], recommended_v=list(check['recommended_v']))
        rule = electrical._builtin(model)
        if rule and rule['source'] == sheet['source'] and rule['supply_v'] == sheet['recommended_v']:
            # Only the library's exact, sourced part rule binds these pins.
            revision = re.match(r'^TI ([A-Z]+[0-9]+[A-Z]+) ', rule['source'])
            if revision:
                sheet['revision'] = revision[1]
            if pins.get(rule['positive']) == 'BAT' and pins.get(rule['negative']) == 'GND':
                rail['topology'] = 'direct'
        part['datasheet'] = sheet
    return part


def analyze(index, candidate, files):
    result = dict(boards=[], manuals=[], facts={}, warnings=list(candidate['warnings']),
                  version=fingerprint(files))
    profiles = {f['path']:f for f in files if f['kind']=='profile'}
    # A single folder project may include an independent ENET for its only PCB.
    paired = all(sum(f['kind']==kind for f in files)==1 for kind in ('project','pcb','netlist'))
    circuits, signatures = {}, []
    with TemporaryDirectory(dir=index.root) as tmp:
        for f in files:
            security.checkpoint()
            name = f['path']
            data = index.read(f['sha256'])
            try:
                if f['kind']=='metadata' and name=='reference.json':
                    result['facts'] = metadata(data)
                if f['kind'] in ('manual','guide'):
                    path = Path(tmp)/'document.pdf'
                    path.write_bytes(data)
                    report = datasheet.extract(path,engine='off')
                    result['manuals'].append(dict(file=name,sha256=report['sha256'],counts=report['counts'],
                        missing=report['missing_sections'],examples=report['records'][:8],review='pending'))
                if f['kind']!='netlist' and not name.lower().endswith('.epcb2'):
                    continue
                profile = None
                stem = name[:-10] if name.endswith('.enet.json') else name.rsplit('.',1)[0]
                companion = profiles.get(stem+'.topology.json')
                if companion:
                    profile = json.loads(index.read(companion['sha256']),object_pairs_hook=_unique_object)
                    if not isinstance(profile,dict) or 'manuals' in profile:
                        raise ValueError('手册需单独复核后生成规则')
                if f['kind']=='netlist':
                    document = json.loads(data,object_pairs_hook=_unique_object)
                    circuit = topology.from_netlist(document,profile)
                else:
                    path = Path(tmp)/'board.epcb2'
                    path.write_bytes(data)
                    board = evidence.parse(path)
                    circuit = _circuit(board,profile)
                graph = circuit.describe()
                signature = features(circuit)
                signatures.append(signature)
                graph['content'] = signature['text']
                graph.pop('connections',None)
                entry = dict(file=name,sha256=f['sha256'],**graph)
                result['boards'].append(entry)
                if paired:
                    circuits[f['kind']] = (entry,circuit)
            except (ValueError,OSError,KeyError,TypeError,AttributeError,IndexError,
                    ArithmeticError,RecursionError) as exc:
                result['warnings'].append(f'{name} · {str(exc)[:180]}')
    if paired and set(circuits)=={'pcb','netlist'}:
        pcb,physical = circuits['pcb']
        net,exported = circuits['netlist']
        errors = netlist_conflicts(physical,exported)
        result['netlist_check'] = dict(file=net['file'],sha256=net['sha256'],conflicts=errors)
        # Keep all evidence if either view disagrees or has independent supply constraints.
        if not errors and not any(c['status']=='fail' for c in net['constraints']):
            result['boards'] = [pcb]
        if any(c['status']=='fail' for c in net['constraints']):
            result['warnings'].append('独立网表包含未通过的供电条件')
    index.save('retrieval-v1',candidate['id'],dict(boards=signatures,
               measured=result['facts'].get('measurement',{}).get('status')=='pass'))
    index.save('analysis',candidate['id'],result)
    return result


def evaluate(candidate, report, query, voltage, *, weak_hits=()):
    boards = report.get('boards',[])
    facts = report.get('facts',{})
    kinds = {f['kind'] for f in candidate['files']}
    branches = sorted({b['kind'] for board in boards for b in board['branches']})
    matched, count = matches(query,candidate,' '.join(branches+[b.get('content','') for b in boards]))
    # A summary can omit the board text that produced a generic hit. Losing
    # that excerpt alone must never improve the classification.
    if not matched and weak_hits:
        matched = weak_hits
    weak = weak_match(query,matched)
    checks = [c for b in boards for c in b['constraints']]
    conflicts = [f"{c['ref']} {c['model']} · {c['reason']}，实际 {c.get('actual_v','未知')} V，推荐 "
                 f"{c.get('recommended_v','未知')} V" for c in checks if c['status']=='fail']
    conflicts.extend(report.get('netlist_check',{}).get('conflicts',[]))
    pending = [f"{c['ref']} {c['model']} · {c['reason']}" for c in checks if c['status']=='unverified']
    actual = facts.get('input_v')
    if voltage and actual and (voltage[0]<actual[0] or voltage[1]>actual[1]):
        conflicts.append(f'目标供电 {voltage} V 超出参考输入 {actual} V')
    pending.extend(reasons_for(
        (voltage and not actual, '缺少参考输入电压范围，不能将芯片电源轨当作整板输入'),
        (not checks, '纯无源电路不适用芯片供电检查，需独立核对负载和阻容条件'
         if boards and all(b.get('chip_supply')=='not_applicable' for b in boards) else '缺少可核实的芯片供电检查'),
        (not boards or not any(b.get('components') and b.get('nets') for b in boards), '缺少可解析的 PCB 或网表'),
        ('呼吸灯' in matched and 'switched_led' in branches and 'ramp_led' not in branches, '仅识别到开关驱动，未证实渐变'),
    ))
    pending.extend(report.get('warnings',candidate['warnings']))
    if not report:
        pending.append('尚未分析')
    for field,label in (('safety','安全检查'),('measurement','实测'),('manufacturing','制造检查')):
        record = facts.get(field,{})
        if record.get('status')=='fail':
            conflicts.append(label+'存在失败记录 · '+record['result'])
    if len(boards)>1:
        pending.append('存在多块板或多个网表，需先限定复用对象')
    level = 'fail' if conflicts else 'unverified' if pending else 'pass'
    points = {}

    def award(key, value, reason):
        points[key] = dict(points=value,limit=WEIGHTS[key],reason=reason)

    coverage = 0 if weak else len(matched)/max(count,1)
    award('function',round(25*coverage),'关键词命中 '+', '.join(matched))
    award('electrical',20 if level=='pass' else 0, '；'.join(conflicts+pending) or '已检查的供电条件符合')
    material = sorted(kinds.intersection({'pcb','schematic','manual','guide','netlist','bom','project'}))
    award('completeness',min(10,len(material)*2),'、'.join(material))
    award('provenance',{'ti':5,'local':4,'github':3}[candidate['source']],candidate['source'])
    cost = 0 if not boards or conflicts else max(0,10-2*len(pending))
    award('adaptation',cost,'每个待核实项暂扣 2 分，需复核改动量' if boards else '无可解析电路')
    for key,field in (('measured','measurement'),('availability','availability'),('manufacturing','manufacturing')):
        entry = facts.get(field)
        ok = entry and entry.get('status')=='pass'
        award(key,WEIGHTS[key] if ok else 0,
              f"{entry.get('status','unverified')} · {entry['source']} · {entry['result']}" if entry else '无来源记录')
    gates = reasons_for(
        (weak, WEAK),
        (candidate['policy']=='research_only', '许可仅限研究'),
        (facts.get('safety',{}).get('status')!='pass', '缺少安全检查通过记录'),
        (not matched, '缺少功能匹配依据'),
        (facts.get('availability',{}).get('status')=='fail', '器件不可采购，需先核对替代料'),
        (level!='pass', '供电或工程证据未通过'),
    )
    return dict(id=candidate['id'],title=candidate['title'],source=candidate['source'],
                license=candidate['license'],policy=candidate['policy'],status=level,
                reuse='blocked' if gates else 'pending_review',gates=gates,
                score=None if conflicts else sum(v['points'] for v in points.values()),
                conflicts=conflicts,pending=pending,branches=branches,breakdown=points,
                analyzed=bool(report),facts=facts,matched=matched,relevance='weak' if weak else 'candidate')


def rank(rows):
    return sorted(rows,key=lambda r: (r['status']=='fail',r.get('relevance')=='weak',r.get('reuse')=='blocked',
                                      -(r['score'] or 0),r['title'],r['id']))

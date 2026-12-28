"""AC-14. Recheck one ordering code against project evidence. Never issue approval."""
from datetime import date
from pathlib import Path
import re

from reda.checks import datasheet, topology
from reda.core import security
from reda.core.digest import sha
from reda.core.jsonio import parse_json
from reda.hardware_ir import checked, parts, read
from reda.understanding.fab_io import read_file


def _result(failures, unknown, **data):
    return dict(status='FAIL' if failures else 'UNVERIFIED' if unknown else 'PASS',
                failures=failures,unknown=unknown,**data)


def _quote(row, digest, day, quantity, max_fen):
    # parts/catalog.json records a point observation, without a validity window.
    failures, unknown = [], []
    observed = {}
    if not row:
        unknown.append('本地物料表没有该完整料号的价格和库存')
    else:
        observed = {key:row[key] for key in ('source','date','fen','stock')}
        if row['source'].strip().casefold() in ('unknown','tbd','n/a','待定','未知'):
            unknown.append('缺少可追溯的报价来源')
        if row['date']!=day.isoformat() or day>date.today():
            unknown.append('报价仅记录采集日，缺少基准日有效的价格与库存')
        if not unknown:
            if row['stock']<quantity:
                failures.append('记录库存不足')
            if row['fen']==0:
                unknown.append('零单价待核实')
            elif max_fen is not None and row['fen']>max_fen:
                failures.append('单价超过限额')
    return _result(failures,unknown,file=parts.CATALOG,sha256=digest,quantity=quantity,max_fen=max_fen,
                   currency='CNY',as_of=day.isoformat(),observation=observed or None,
                   live=False,scope='仅核对本地当日记录，单位为分。未确认供应商时效、起订量或可下单性。')


def _board(project, source, snapshot, ref, mpn):
    ir = read(project,source)
    if ir['snapshot']!=snapshot:
        raise ValueError('工程快照已变化，请重新读取')
    if ref not in ir['components']:
        raise ValueError('本版工程没有该位号')
    folder = Path(source).parent
    inputs = {(folder/name).as_posix():digest for name,digest in ir['files'].items()}
    part = dict(ir['components'][ref])
    package = part.get('package') or part.get('footprint_name')
    failures, unknown = [], []
    if not part.get('mpn'):
        unknown.append('本版工程缺少完整订货号')
    elif part['mpn']!=mpn:
        failures.append('工程位号与所查完整料号不符')
    if ir['enet']:
        name = (folder/ir['enet']).as_posix()
        raw = read_file(checked(project,name),100*1024**2)
        if sha(raw)!=inputs[name]:
            raise ValueError('独立网表已变化')
        net = topology.from_netlist(parse_json(raw.decode('utf-8-sig')))
        exported = net.parts.get(ref)
        if not exported or net.pins[ref]!=part['pins'] or exported['mpn']!=mpn:
            failures.append('网表位号、完整料号或引脚网络不一致')
        else:
            part['pin_names'] = exported['pin_names']
            if exported['footprint_name'] and package and exported['footprint_name']!=package:
                failures.append('PCB 与网表封装不一致')
    else:
        unknown.append('缺少独立网表的引脚功能')
    if not ir['pcb']:
        unknown.append('缺少 PCB 焊盘编号证据')
    if ir['bom_file']:
        item = ir['bom'].get(ref)
        if not item or item['mpn']!=mpn:
            failures.append('独立 BOM 的位号或完整料号不一致')
        elif package and item['package'] and item['package']!=package:
            failures.append('独立 BOM 与工程封装不一致')
    return ir,part,inputs,failures,unknown


def _manual(project, ir, ref, mpn, row, names):
    proof = ir['manual_evidence'].get(mpn.upper()) if ir else None
    if not proof:
        return _result([],['缺少本版已复核的手册 PDF、页码和表格行'])
    file = (Path(ir['source']).parent/proof['file']).as_posix()
    security.checkpoint()
    report = datasheet.extract(checked(project,file),engine='off',pages=proof['pages'])
    if report['sha256']!=proof['sha256']:
        raise ValueError('手册在核验期间已变化')
    records = {r['id']:r for r in report['records'] if r['method']=='pdf' and r['grade']=='B'}
    rows = proof['rows']
    if not all(k in records and k.startswith(f"p{records[k]['page']}t") for k in rows.values()):
        raise ValueError('无法回读手册原文表格行')
    failures, unknown = [], []
    limits = records[rows['range']]
    if (limits['kind']!='recommended' or datasheet._section(limits['title'])!='recommended'
            or not re.search(r'(?<![\w.+/%~-])'+re.escape(mpn)+r'(?![\w.+/%~-])',
                             limits['name']+' '+limits['title'],re.I)):
        unknown.append('推荐工作条件原文未明确列出该完整料号')
    supply = next((c for c in ir['constraints'] if c['ref']==ref and c['model']==mpn.upper()),None)
    if not supply or supply['status']=='unverified':
        unknown.append('缺少同版实际供电或手册工况')
    elif supply['status']=='fail':
        failures.append(supply['reason'])
    values = limits['values']
    if supply and (values['unit']!='V' or [values['min'],values['max']]!=supply.get('recommended_v')):
        failures.append('回读手册推荐范围与本版供电检查不一致')
    if supply and row and row.get('supply_v') and row['supply_v']!=supply.get('recommended_v'):
        failures.append('物料表供电范围与手册不一致')
    # Only the reviewed pin table belongs to this variant. Other tables on the
    # same page may describe a different package or a different ordering code.
    table = rows['positive'].rsplit('r',1)[0]+'r'
    pin_rows = {}
    for key,record in records.items():
        if record['kind']!='pin' or not key.startswith(table):
            continue
        pin, function = record['pin'],record['name']
        if pin in pin_rows:
            unknown.append('手册中脚号重复 '+pin)
        pin_rows[pin] = key
        if not names.get(pin):
            unknown.append('缺少网表引脚功能 '+pin)
        elif names[pin].upper()!=function.upper():
            failures.append('手册引脚功能不符 '+pin)
    if names.keys()-pin_rows.keys():
        unknown.append('手册已复核表格未覆盖全部网表引脚')
    return _result(failures,unknown,**dict(proof,file=file),pin_rows=pin_rows,supply=supply,
                   scope='仅核对推荐供电范围、当前工作点和同表引脚功能')


def verify(project, mpn, *, source='', snapshot='', ref='', package='', pins=None,
           quantity=1, as_of='', max_fen=None):
    """Without a revision, declarations may reveal conflicts but cannot prove a match."""
    if (not isinstance(mpn,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/+%~-]{0,79}',mpn)
            or mpn.upper() in ('UNKNOWN','TBD','N/A')):
        raise ValueError('请提供完整订货料号')
    if (type(quantity) is not int or not 1<=quantity<=10**9 or
            max_fen is not None and (type(max_fen) is not int or not 0<=max_fen<=10**10)):
        raise ValueError('数量及单价限额须为范围内整数')
    if not isinstance(as_of,str) or as_of and not re.fullmatch(r'\d{4}-\d\d-\d\d',as_of):
        raise ValueError('基准日应为 YYYY-MM-DD')
    day = date.fromisoformat(as_of) if as_of else date.today()
    if not isinstance(package,str) or len(package)>100:
        raise ValueError('package 须为最多 100 字的封装名称')
    if pins is not None and (
            not isinstance(pins,dict) or not 1<=len(pins)<=512 or
            not all(isinstance(s,str) and s.strip() and len(s)<=80 for p in pins.items() for s in p)):
        raise ValueError('pins 需要脚号到功能的对象，如 {"1":"GND","2":"VDD"}，未知时请省略该字段')
    if not all(isinstance(s,str) for s in (source,snapshot,ref)) or (
            any((source,snapshot,ref)) and not (source and ref and re.fullmatch('[0-9a-f]{64}',snapshot))):
        raise ValueError('工程核验需同时提供 source、snapshot、ref')
    security.checkpoint()
    table,digest = parts.catalog(project)
    row = table.get(mpn)
    quote = _quote(row,digest,day,quantity,max_fen)
    ir, inputs = None, {}
    if source:
        ir,part,inputs,failures,unknown = _board(project,source,snapshot,ref,mpn)
    else:
        part = dict(package=package,pins=pins or {},pin_names=pins or {})
        failures, unknown = [], ['未绑定工程快照，封装和引脚输入仅作声明']
    names = part.get('pin_names',{})
    actual = part.get('package') or part.get('footprint_name')
    if source and package and actual and actual!=package:
        failures.append('声明封装与工程不符')
    if source and pins and names and {k:v.upper() for k,v in pins.items()}!=names:
        failures.append('声明引脚功能与网表不符')
    if not row:
        unknown.append('缺少该完整料号的物料表封装和脚位')
    elif not part['pins']:
        unknown.append('缺少待核对的引脚')
        if actual and actual!=row['package']:
            failures.append('封装不符')
    else:
        # Keep electrical limits separate. A catalog manual label is not PDF proof.
        physical = {k:row[k] for k in ('package','pins','value') if k in row}
        fit = parts.compatibility(part,physical)
        failures.extend(fit['failures'])
        unknown.extend(fit['unknown'])
    fit = _result(failures,unknown,package=actual,pins=names,expected_package=row and row['package'],
                  expected_pins=row and row['pins'],scope='封装标识、引脚编号及功能，未核对机械尺寸')
    manual = _manual(project,ir,ref,mpn,row,names)
    if digest:
        inputs[parts.CATALOG] = digest
    security.checkpoint()
    if parts.catalog(project)[1]!=digest:
        raise ValueError('物料表在核验期间已变化')
    if ir and read(project,source)['snapshot']!=snapshot:
        raise ValueError('工程快照在核验期间已变化')
    checks = dict(manual=manual,package_pins=fit,quote=quote)
    return _result([s for c in checks.values() for s in c['failures']],
                   [s for c in checks.values() for s in c['unknown']],mpn=mpn,source=source,
                   ref=ref,snapshot=snapshot,inputs=inputs,checks=checks,authorized=False,
                   untrusted=True,scope='仅限列出的同版资料核对，不能批准换料、采购或制造。')

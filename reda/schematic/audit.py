"""Re-read EDA output. Neither a tool receipt nor a BOM signature proves connectivity."""
import csv
import io
from reda.core.arguments import reject_if
from reda.checks import netlist,schematic
from reda.ops import evidence
from reda.core.digest import file_sha
from reda.core.jsonio import load_json, parse_json
from reda.components import passives, verify_device
from reda.hardware_ir.document import Document
from reda.hardware_ir.symbol_units import units
from . import review


def verify_board(board,intent,parts):
    reject_if(not parts or set(board['components'])!=set(parts)
              or sorted(p['ref'] for p in board['parts'])!=sorted(parts), 'PCB 位号或数量不匹配')
    for row in board['parts']:
        ref=row['ref']
        for k in ('supplier_part','mpn','footprint','footprint_name','instance','device'):
            if not row.get(k) or row[k]!=parts[ref].get(k):
                raise ValueError('PCB 封装或器件身份不符 '+ref+' '+k)
    seen=set()
    assigned={}
    for pad in board['pads']:
        key=pad['ref']+'.'+str(pad['pin'])
        physical=(pad['ref'],pad['pad'])
        if physical in seen or not pad['pad'] or key not in intent or intent[key]!=pad['net']:
            raise ValueError('焊盘映射错误 '+key)
        seen.add(physical)
        assigned[key]=pad['net']
    if assigned!=intent:
        raise ValueError('PCB 缺少引脚 '+','.join(sorted(intent.keys()-assigned.keys())[:8]))
    return len(seen)


def manifest_csv(parts):
    output=io.StringIO()
    table=csv.writer(output,lineterminator='\n')
    table.writerow(['Designator','Manufacturer Part','Supplier Part','Package','Footprint'])
    for ref,v in sorted(parts.items()):
        cells=[ref,v['mpn'],v['supplier_part'],v['package'],v['footprint_name']]
        table.writerow(["'"+x if x.lstrip().startswith(('=','+','-','@')) else x for x in cells])
    return output.getvalue().encode('utf8')


def _drc_summary(drc):
    if not isinstance(drc,list):
        return '原生检查未返回列表'
    rows = []
    for row in drc[:4]:
        if not isinstance(row,dict) or not isinstance(row.get('primitives'),list):
            rows.append(str(row)[:80])
            continue
        items = row['primitives']
        names = [str(p.get('name','?')).split('(')[0][:20] for p in items[:20] if isinstance(p,dict)]
        rows.append(f"{row.get('type','?')} {row.get('rule','?')} ({len(items)}) "+','.join(names))
    return (str(len(drc))+' 项 · '+' / '.join(rows))[:280]


def library_sources(paths):
    """Source-mode LCEDA can re-key library UUIDs per project. Bind by kind and library."""
    sources = {}
    for path in paths:
        key = None
        seen = set()
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if not line.strip():
                continue
            head,raw = line.strip().removesuffix('|').split('||',1)
            tag = parse_json(head)['type']
            if tag=='DOCHEAD':
                header = parse_json(raw)
                kind = header['docType']
                key = (kind,header.get('uuid')) if kind in ('DEVICE','SYMBOL','FOOTPRINT') else None
            elif tag=='META' and key:
                source = parse_json(raw).get('source')
                if key in seen or sources.setdefault(key,source)!=source:
                    raise ValueError('原生工程库来源冲突 '+str(key)[:64])
                seen.add(key)
    return sources


def _identity(sources,kind,uid,device):
    expected = device[kind.lower()]
    if uid==expected and (kind.upper(),uid) not in sources:
        return True
    if uid==expected and not sources.get((kind.upper(),uid)):
        return True  # Older native files embed the library UUID directly.
    return bool(uid and sources and device.get('library') and
                sources.get((kind.upper(),uid))==expected+'|'+device['library'])


def verify_net(ir, enet, intent, drc, devices=None, *, folder=None, electrical=None):
    review.freeze(ir,intent)
    result=netlist.compare(enet,intent)
    if result['status']!='pass':
        raise ValueError('网表差异 '+str(result['differences'][:5]))
    if drc!=[]:
        raise ValueError('原理图 DRC 未通过 '+_drc_summary(drc))
    actual={}
    sources = library_sources((folder/'sch').rglob('*.esch2')) if folder else {}
    for c in enet['components'].values():
        p=c['props']
        ref=p['Designator']
        part=ir['components'].get(ref)
        if not part or not all(p.get(k) for k in ('Footprint','Device','Symbol','FootprintName','Unique ID')):
            raise ValueError('未知器件或缺少封装 '+ref)
        if {k:v['net'] for k,v in c['pinInfoMap'].items()}!=part['pins']:
            raise ValueError('电路模型与导出不符 '+ref)
        actual[ref]=dict(supplier_part=p['Supplier Part'],mpn=p['Manufacturer Part'],
            package=p['Supplier Footprint'],instance=p['Unique ID'],device=p['Device'],
            footprint=p['Footprint'],footprint_name=p['FootprintName'])
        chosen=part['chosen']
        if (chosen['code'],chosen['mpn'],chosen['package'])!=(p['Supplier Part'],p['Manufacturer Part'],p['Supplier Footprint']):
            raise ValueError('导出物料变化 '+ref)
        if devices is not None:
            device=devices[chosen['code']]
            verify_device(chosen,device)
            for key in ('Device','Symbol','Footprint'):
                if not _identity(sources,key,p[key],device):
                    raise ValueError('网表与器件库身份不符 '+ref+' '+key)
        for n,pin in c['pinInfoMap'].items():
            if str(pin.get('number',n))!=n or str(pin.get('props',{}).get('Pin Number',n))!=n:
                raise ValueError('物理引脚编号不符 '+ref+'.'+n)
            if (pin.get('name') or n)!=chosen['pins'][n]:
                raise ValueError('引脚功能不符 '+ref+'.'+n)
    reject_if(actual.keys()!=ir['components'].keys(), '器件缺失')
    comparison = passives.check(ir,devices,{c['props']['Designator']:c['props'] for c in enet['components'].values()})
    if electrical is not None:
        electrical.update(comparison)
    return actual


def native_parts(folder,ir,report,parts=None):
    """L2 is limited to persisted instances and their library pins, even if ENET failed."""
    sheets = load_json(folder/(folder.name+'.eprj3'))['profile']['sheets']
    pages = sorted((folder/'sch').rglob('*.esch2'))
    reject_if(not pages or len(pages)!=len(sheets) or len(pages)!=len(report['pages']), '原生图页缺失')
    refs,instances,seen = set(),set(),set()
    for path in pages:
        page, = evidence.parse(path)
        reject_if(page['page'] in seen or sheets[page['page']]['title']!=path.stem, '原生图页与清单不符')
        seen.add(page['page'])
        doc = Document(path.read_bytes(),'SCH_PAGE')
        sources = library_sources([path])
        symbols = {a['parentId']:a['value'] for _,a in doc.all('ATTR') if a['key']=='Symbol'}
        if set(symbols)!={p['object'] for p in page['parts']} or set(symbols)!=set(dict(doc.all('COMPONENT'))):
            raise ValueError('原生符号归属不明')
        for item,key,_,pins in units(path,doc,page):
            ref = item['ref']
            chosen = ir['components'][ref]['chosen']
            device = report['devices'][chosen['code']]
            verify_device(chosen,device)
            expected = dict(supplier_part=chosen['code'],mpn=chosen['mpn'],package=chosen['package'])
            if parts is not None:
                expected.update(parts[ref])
            if (ref in refs or not item.get('instance') or item['instance'] in instances
                    or not _identity(sources,'Symbol',symbols[key],device)
                    or not _identity(sources,'Device',item.get('device'),device)
                    or not _identity(sources,'Footprint',item.get('footprint'),device)
                    or any(item.get(k)!=v for k,v in expected.items())
                    or sorted(pin[0] for pin in pins)!=sorted(ref+'.'+n for n in chosen['pins'])):
                raise ValueError('原理图器件来源或引脚不一致 '+ref)
            refs.add(ref)
            instances.add(item['instance'])
    reject_if(refs!=ir['components'].keys(), '原理图与预选位号不一致')
    return dict(level='L2',scope='native_candidate',pages=len(pages),parts=len(refs))


def audit(folder,ir,intent):
    reject_if(load_json(folder/'physical-ir.json')!=ir, '器件或模块版本变化')
    enet=load_json(folder/'actual.json')
    report=load_json(folder/'report.json')
    reject_if(report.get('reopen')!=dict(enet_sha256=file_sha((folder/'actual.json')),
              intent_sha256=review.freeze(ir,intent)['intent_sha256']), '缺少同版重开网表证据，请重新生成并检查')
    electrical = {}
    parts=verify_net(ir,enet,intent,report['drc'],report['devices'],folder=folder,electrical=electrical)
    native_parts(folder,ir,report,parts)
    pages=sorted((folder/'sch').rglob('*.esch2'))
    for path in pages:
        result=schematic.check(path)
        if result['status']!='pass':
            raise ValueError('原理图结构异常 '+str(result)[:300])
    reject_if(report.get('drawing')!=review.review(folder,ir,intent,report), '原理图独立复核缺失或变化')
    board=evidence.parse(folder/'pcb/PCB1.epcb2')
    count=verify_board(board,intent,parts)
    reject_if((folder/'parts.csv').read_bytes()!=manifest_csv(parts), 'BOM 与实际物料不一致')
    from reda.hardware_ir import read
    model=read(folder.parent,folder.name+'/'+folder.name+'.eprj3')
    if model['baseline']['failures'] or any(x['status']!='matched' for x in model['links']):
        raise ValueError('Hardware IR 冲突 '+str(model['baseline'])[:260])
    result = dict(status='pass',scope='engineering_schematic',level='L3',pages=len(pages),parts=len(parts),
                nets=len(ir['nets']),pins=len(intent),pads=count,release='BLOCKED',hardware='UNVERIFIED',
                pending=model['baseline']['unknown']+electrical['unknown'],passives=electrical,
                chip_supply=model['chip_supply'],authorized=False,review='PENDING',
                checks=['devices','reopen','netlist','schematic_drc','readback','bom','pcb_pads'],
                missing=['运行 check_netlist 登记工序，另需人工核对并签认当前版本的物料与封装'])
    if 'reflow' in ir:
        result['reflow'] = report['reflow']
    return result

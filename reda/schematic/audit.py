"""Re-read EDA output. Neither a tool receipt nor a BOM signature proves connectivity."""
import csv
import io
from reda.checks import netlist,schematic
from reda.ops import evidence
from reda.core.jsonio import load_json
from reda.components import verify_device
from . import review


def verify_board(board,intent,parts):
    if not parts or set(board['components'])!=set(parts) or len(board['parts'])!=len(parts):
        raise ValueError('PCB 位号或数量不匹配')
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


def verify_net(ir, enet, intent, drc):
    review.freeze(ir,intent)
    result=netlist.compare(enet,intent)
    if result['status']!='pass':
        raise ValueError('网表差异 '+str(result['differences'][:5]))
    if drc!=[]:
        raise ValueError('原理图 DRC 未通过 '+str(drc)[:280])
    actual={}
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
        for n,pin in c['pinInfoMap'].items():
            if str(pin.get('number',n))!=n or str(pin.get('props',{}).get('Pin Number',n))!=n:
                raise ValueError('物理引脚编号不符 '+ref+'.'+n)
            if (pin.get('name') or n)!=chosen['pins'][n]:
                raise ValueError('引脚功能不符 '+ref+'.'+n)
    if actual.keys()!=ir['components'].keys():
        raise ValueError('器件缺失')
    return actual


def audit(folder,ir,intent):
    if load_json(folder/'physical-ir.json')!=ir:
        raise ValueError('器件或模块版本变化')
    enet=load_json(folder/'actual.json')
    report=load_json(folder/'report.json')
    parts=verify_net(ir,enet,intent,report['drc'])
    for ref,v in ir['components'].items():
        verify_device(v['chosen'],report['devices'][v['chosen']['code']])
    pages=sorted((folder/'sch').rglob('*.esch2'))
    refs=[]
    for path in pages:
        result=schematic.check(path)
        if result['status']!='pass':
            raise ValueError('原理图结构异常 '+str(result)[:300])
        for page in evidence.parse(path):
            for item in page['parts']:
                ref=item['ref']
                if ref not in parts or any(item.get(k)!=v for k,v in parts[ref].items()):
                    raise ValueError('原理图器件来源不一致 '+ref)
                refs.append(ref)
    if sorted(refs)!=sorted(parts):
        raise ValueError('原理图与网表位号不一致')
    if report.get('drawing')!=review.review(folder,ir,intent,report):
        raise ValueError('原理图独立复核缺失或变化')
    board=evidence.parse(folder/'pcb/PCB1.epcb2')
    count=verify_board(board,intent,parts)
    if (folder/'parts.csv').read_bytes()!=manifest_csv(parts):
        raise ValueError('BOM 与实际物料不一致')
    from reda.hardware_ir import read
    model=read(folder.parent,folder.name+'/'+folder.name+'.eprj3')
    if model['baseline']['failures'] or any(x['status']!='matched' for x in model['links']):
        raise ValueError('Hardware IR 冲突 '+str(model['baseline'])[:260])
    result = dict(status='pass',scope='engineering_schematic',pages=len(pages),parts=len(parts),
                nets=len(ir['nets']),pins=len(intent),pads=count,release='BLOCKED',hardware='UNVERIFIED',
                pending=model['baseline']['unknown'])
    if 'reflow' in ir:
        result['reflow'] = report['reflow']
    return result

"""G-01–G-02. Evidence-bound hardware model for one design revision."""
import csv
import os
from pathlib import Path

from reda.checks import datasheet, topology
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from reda.core import security
from reda.core.jsonio import load_json
from reda.ops import evidence, driver
from reda.core.digest import fingerprint
from .facts import diff, baseline, evidence_for


def checked(project, source):
    if not isinstance(source,str) or not source or Path(source).is_absolute() or ':' in source:
        raise ValueError('需要项目相对路径')
    path = security.safe_path(project,source)
    if path!=project/source or not path.is_file():
        raise ValueError('文件不存在或路径含链接')
    return path


def inventory(root):
    files = {}
    total = 0
    for folder,dirs,names in os.walk(root):
        base = Path(folder)
        for name in dirs+names:
            path = base/name
            if path.resolve()!=path or name.startswith('.') or ':' in name:
                raise ValueError('工程目录包含隐藏资源或链接')
        for name in sorted(names):
            path = base/name
            if path.suffix.lower() not in {'.eprj3','.epcb2','.esch2','.ecfg','.csv','.json','.pdf','.tsv'}:
                raise ValueError('工程含未支持的附件，请先导入工程副本')
            security.safe_path(root,path)
            size = path.stat().st_size
            total += size
            if size>100*1024**2 or total>256*1024**2 or len(files)>=512:
                raise ValueError('工程大小超过分析上限')
            files[path.relative_to(root).as_posix()] = driver.sha(path)
    return files


def _bom(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        table = csv.DictReader(f,delimiter='\t' if path.suffix.lower()=='.tsv' else ',')
        if not table.fieldnames or len(set(table.fieldnames))!=len(table.fieldnames):
            raise ValueError('BOM 缺少表头或列名重复')
        rows = {}
        for row in table:
            if None in row or None in row.values():
                raise ValueError('BOM 列数不一致')
            values = {k.strip().casefold():v.strip() for k,v in row.items()}
            refs = values.get('designator') or values.get('ref') or values.get('位号','')
            for ref in refs.replace('，',',').split(','):
                ref = ref.strip()
                if not ref or ref in rows:
                    raise ValueError('BOM 位号为空或重复')
                rows[ref] = dict(mpn=values.get('manufacturer part') or values.get('mpn') or values.get('型号',''),
                                 value=values.get('value') or values.get('参数',''),
                                 package=values.get('package') or values.get('封装',''),line=table.line_num)
        return rows


def _unique(files, label):
    if len(files)>1:
        raise ValueError(f'需要唯一{label}，禁止跨版本拼接')
    return files[0] if files else None


_models = ContextVar('hardware_models', default=None)


@contextmanager
def read_scope():
    """Share at most two parsed revisions. Never cache a validation or permission decision."""
    if _models.get() is not None:
        yield
        return
    token = _models.set({})
    try:
        yield
    finally:
        _models.reset(token)


def _circuit(board, profile):
    parts = {p['ref']:p for p in board['parts']}
    if len(parts)!=len(board['parts']) or parts.keys()!=board['components'].keys():
        raise ValueError('PCB 元件与属性不一致')
    pads = ((p['ref'],p['pin'],p['net']) for p in board['pads'])
    return topology.Circuit(parts,pads,profile)


def netlist_conflicts(circuit, exported):
    errors = []
    for ref in sorted(circuit.parts.keys()|exported.parts.keys()):
        if ref not in circuit.parts or ref not in exported.parts or circuit.pins[ref]!=exported.pins[ref]:
            errors.append(f'{ref} PCB 与 ENET 引脚不一致')
        elif any(circuit.parts[ref].get(k) and exported.parts[ref].get(k)
                 and circuit.parts[ref][k]!=exported.parts[ref][k] for k in ('mpn','value')):
            errors.append(f'{ref} PCB 与 ENET 物料不一致')
    return errors


def read(project, source):
    """Read back files twice. A schematic label alone never establishes connectivity."""
    project = Path(project).resolve()
    path = checked(project,source)
    root = path.parent
    standalone = path.name.lower().endswith('.enet.json') or path.name=='actual.json'
    if standalone:
        profile = path.with_name(path.name.removesuffix('.enet.json').removesuffix('.json')+'.topology.json')
        def scan():
            return {p.name:driver.sha(checked(project,p.relative_to(project).as_posix()))
                    for p in (path,profile) if p.exists()}
    else:
        if path.suffix.lower()!='.eprj3' or root==project or load_json(path).get('format')!='folder':
            raise ValueError('请选择独立工程子目录中的 .eprj3 或 ENET JSON')
        def scan():
            return inventory(root)
    files = scan()
    cache = _models.get()
    key = project,source,fingerprint(files)
    if cache is not None and key in cache:
        security.checkpoint()
        result = deepcopy(cache[key])
    else:
        result = _assemble(root,source,files,standalone)
    if files!=scan():
        raise ValueError('读取期间工程已变化')
    if cache is not None and key not in cache:
        if len(cache)>=2:
            cache.pop(next(iter(cache)))
        cache[key] = deepcopy(result)
    return result


def _assemble(root,source,files,standalone):
    def find(suffix):
        return [k for k in sorted(files) if k.lower().endswith(suffix)]
    if not standalone:
        _unique(find('.eprj3'),'工程清单')
    pcb = _unique(find('.epcb2'),'PCB')
    net = _unique([k for k in files if k.endswith('.enet.json') or Path(k).name=='actual.json'],'网表')
    if not pcb and not net:
        raise ValueError('没有 PCB 或 ENET 证据')
    bom = _unique([k for k in find(('.csv','.tsv')) if 'bom' in Path(k).stem.lower()],'BOM')
    profile_file = _unique(find('.topology.json'),'拓扑配置')
    config = {}
    manual_evidence = {}
    if profile_file:
        name = (pcb or net).removesuffix('.epcb2').removesuffix('.enet.json').removesuffix('.json')
        if profile_file!=name+'.topology.json':
            raise ValueError('拓扑配置与目标文件名不匹配')
        raw = load_json(root/profile_file)
        if standalone and raw.get('manuals'):
            raise ValueError('含手册的配置须使用工程目录')
        config = datasheet.resolve_profile(raw,(root/profile_file).parent)
        # resolve_profile re-extracts the selected PDF rows and checks the review.
        # A free-form datasheets.source string never counts as a reviewed manual.
        for selection in raw.get('manuals',[]):
            model = selection['model'].upper()
            filename = (Path(profile_file).parent/selection['file']).as_posix()
            if model in manual_evidence or files.get(filename)!=selection['sha256']:
                raise ValueError('手册重复或不属于本版工程')
            rows = {k:selection[k] for k in ('range','positive','negative')}
            manual_evidence[model] = dict(file=filename,sha256=files[filename],rows=rows,
                                         pages=sorted({int(v[1:].split('t')[0]) for v in rows.values()}),
                                         reviewer=selection['reviewer'])
    geometry = {}
    board = evidence.parse(root/pcb,geometry=geometry.setdefault(pcb,{})) if pcb else None
    exported = topology.from_netlist(load_json(root/net),config if not pcb else {}) if net else None
    circuit = _circuit(board,config) if board else exported
    if not circuit.parts:
        raise ValueError('无器件')
    pages = []
    for name in find('.esch2'):
        security.checkpoint()
        pages.extend(dict(page,file=name) for page in evidence.parse(root/name,geometry=geometry.setdefault(name,{})))
    links = evidence.correlate(board,pages) if board else []
    errors, missing = [], []
    if board and exported:
        errors.extend(netlist_conflicts(circuit,exported))
    elif board:
        missing.append('缺少独立导出网表')
    else:
        missing.append('没有 PCB 几何证据')
    if not pages:
        missing.append('缺少原理图')
    for page in pages:
        status = page['audit']['status']
        if status!='pass':
            (errors if status=='fail' else missing).append(page['file']+' 原理图结构 '+status)
    for row in links:
        if row['status']!='matched':
            issues = errors if row['status'] in ('conflict','ambiguous') else missing
            issues.append(row['ref']+' 原理图实例 '+row['status'])
        elif row['pcb'].get('value') and row['schematic'].get('value') and row['pcb']['value']!=row['schematic']['value']:
            errors.append(row['ref']+' 原理图和 PCB 数值不一致')
    components = {ref:dict(part,ref=ref,pins=dict(circuit.pins[ref]),kind=circuit.kind[ref],
                           placement=board['components'][ref] if board else None)
                  for ref,part in circuit.parts.items()}
    if board:
        for page in pages:
            for part in page['parts']:
                if part['ref'] not in components:
                    missing.append(part['ref']+' 仅见于原理图')
    parts = _bom(root/bom) if bom else {}
    if not bom:
        missing.append('仅派生 BOM，缺少独立采购表')
    else:
        for ref in sorted(parts.keys()|components.keys()):
            if ref not in parts or ref not in components:
                errors.append(ref+' BOM 位号不一致')
                continue
            for key in ('mpn','value','package'):
                if parts[ref][key] and components[ref].get(key) and parts[ref][key]!=components[ref][key]:
                    errors.append(f'{ref} BOM {key} 不一致')
    for check in circuit.checks:
        if check['status']!='pass':
            (errors if check['status']=='fail' else missing).append(check['ref']+' '+check['reason'])
    if not circuit.checks:
        missing.append('无已核验的芯片供电条件')
    if not circuit.nets:
        missing.append('无已连网络')
    evidence_hashes={k:files.get(v) for k,v in dict(pcb=pcb,enet=net,bom=bom,profile=profile_file).items()}
    evidence_hashes['sheets']={p['file']:files[p['file']] for p in pages}
    evidence_hashes['manuals']={name:files[name] for name in find('.pdf')}
    intent=dict(origin=net or pcb,pins={ref+'.'+str(pin):name
                for ref,pins in (exported or circuit).pins.items() for pin,name in pins.items()},
                independent=bool(net and pcb))
    return dict(schema='reda.hardware.v1',source=source,**evidence_for(files),
                evidence=evidence_hashes,intent=intent,board_id=board.get('board_id','') if board else '',
                pcb_id=board.get('pcb_id','') if board else '',
                pcb=pcb,enet=net,bom_file=bom,profile=profile_file,pages=pages,links=links,
                components=components,pads=board['pads'] if board else [],geometry=geometry,
                nets={n:sorted(p) for n,p in circuit.nets.items()},rails=circuit.voltages,
                manual_evidence=manual_evidence,
                datasheets={k.strip().upper():v for k,v in config.get('datasheets',{}).items()},
                constraints=circuit.checks,branches=circuit.branches,bom=parts or {
                    r:{k:p.get(k,'') for k in ('mpn','value','package')} for r,p in components.items()},
                baseline=baseline(errors, missing))

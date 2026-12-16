"""S15–S20. Deterministic edits to isolated, single-board LCEDA copies."""
from copy import deepcopy
import csv
import io
import json
import math
import os
from pathlib import Path
import tempfile
from uuid import uuid4

from reda.checks.electrical import passive
from reda.core import security
from reda.core.jsonio import load_json, _unique_object
from reda.core.locks import writer
from reda.ops import edit_journal
from reda.ops.parse_eprj3 import _deleted
from reda.references.catalog import Index, sha, fingerprint
from . import checked, diff, inventory, read


def require(value,message):
    if not value:
        raise ValueError(message)


def number(value):
    require(type(value) in (int,float) and math.isfinite(value) and abs(value)<=1e7,'坐标或线宽无效')
    return value


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False)


class Document:
    """Preserve unrelated documents and library records byte for byte."""
    def __init__(self,data,kind):
        self.bom = b'\xef\xbb\xbf' if data.startswith(b'\xef\xbb\xbf') else b''
        text = data.decode('utf-8-sig')
        self.lines = list(io.StringIO(text))
        removed = _deleted(io.StringIO(text)) if kind=='PCB' else {}
        document = 0
        self.records = {}
        self.last = self.ticket = 0
        self.added = []
        active = False
        count = 0
        for i,line in enumerate(self.lines):
            if not line.strip():
                continue
            header,body = line.strip().removesuffix('|').split('||',1)
            head = json.loads(header,object_pairs_hook=_unique_object)
            tag = head['type']
            if tag=='DOCHEAD':
                document = i+1
                active = json.loads(body)['docType']==kind
                count += int(active)
            if not active:
                continue
            self.last = i+1
            self.ticket = max(self.ticket,head.get('ticket',0))
            if tag not in ('COMPONENT','PAD_NET','ATTR','WIRE','LINE','NET','VIA','POLY','POUR',
                           'PREFERENCE','PRIMITIVE'):
                continue
            # Preserve tombstones and superseded objects byte for byte, scoped to this document.
            if i+1<=removed.get((document,tag,head['id']),0):
                continue
            require(body!='','含删除历史的文档请先在编辑器保存为干净副本')
            key = (tag,head['id'])
            require(key not in self.records,'图元标识重复')
            payload = json.loads(body,object_pairs_hook=_unique_object)
            self.records[key] = (i,head,payload,deepcopy(payload))
        require(count==1,'仅支持单 PCB 或单页文档')

    def all(self,tag):
        for (kind,key),(_,_,body,_) in self.records.items():
            if kind==tag:
                yield key,body

    def get(self,tag,key):
        require((tag,key) in self.records,'未找到唯一图元')
        body = self.records[tag,key][2]
        require(not body.get('locked'),'对象已锁定')
        return body

    def remove(self,tag,key):
        self.get(tag,key)
        index=self.records.pop((tag,key))[0]
        self.lines[index]=''

    def append(self,tag,body):
        self.ticket += 1
        header = dict(type=tag,ticket=self.ticket,id=uuid4().hex[:16])
        self.added.append(encode(header)+'||'+encode(body)+'|\n')
        return header['id']

    def attribute(self,part,field,value):
        parent = part['object']
        component = self.get('COMPONENT',parent)
        attrs = [k for k,b in self.all('ATTR') if b.get('parentId')==parent and b.get('key')==field]
        require(len(attrs)<=1,'重复元件属性')
        local = component.get('attrs') or {}
        if field in local:
            local[field] = value
        if attrs:
            self.get('ATTR',attrs[0])['value'] = value
        elif field not in local:
            self.append('ATTR',dict(parentId=parent,key=field,value=value,keyVisible=False,
                                    valueVisible=False,x=None,y=None))

    def render(self):
        lines = self.lines.copy()
        for i,head,body,old in self.records.values():
            if body!=old:
                lines[i] = encode(head)+'||'+encode(body)+'|\n'
        if self.added and not lines[self.last-1].endswith('\n'):
            lines[self.last-1] += '\n'
        return self.bom+(''.join(lines[:self.last]+self.added+lines[self.last:])).encode()


def _path(points):
    require(isinstance(points,list) and 2<=len(points)<=256,'需要 2 至 256 个折线点')
    for point in points:
        require(isinstance(point,list) and len(point)==2,'坐标应为 [x,y]')
        for v in point:
            number(v)
    for a,b in zip(points,points[1:]):
        require(a!=b,'不允许零长度线段')
        yield dict(startX=a[0],startY=a[1],endX=b[0],endY=b[1])


def _bom(data,filename,ref,changes):
    sep = '\t' if filename.lower().endswith('.tsv') else ','
    rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig')),delimiter=sep))
    names = [v.strip().lower() for v in rows[0]]
    aliases = {'ref':['designator','ref','位号'],'mpn':['manufacturer part','mpn','型号'],
               'value':['value','参数'],'supplier_part':['supplier part','供应商料号'],
               'manufacturer':['manufacturer','制造商']}
    keys = {k:next((names.index(v) for v in options if v in names),None) for k,options in aliases.items()}
    require(keys['ref'] is not None,'BOM 缺少位号')
    targets = [r for r in rows[1:] if r[keys['ref']].strip()==ref]
    require(len(targets)==1,'BOM 换料需要一行一个位号')
    for k,value in changes.items():
        if keys.get(k) is not None:
            targets[0][keys[k]] = value
    output = io.StringIO()
    csv.writer(output,delimiter=sep).writerows(rows)
    return output.getvalue().encode('utf-8-sig')


FIELDS = dict(value='Value',mpn='Manufacturer Part',device='Device',
              supplier_part='Supplier Part',manufacturer='Manufacturer')


class Revision:
    def __init__(self,root,model):
        self.root,self.model = root,model
        self.expected = deepcopy(model['components'])
        self.geometry = deepcopy(model['geometry'])
        self.docs,self.extra = {},{}
        self.board = self.doc(model['pcb'])
        self.touched = set()
        self.route_layers = (1,2)

    def doc(self,name):
        if name not in self.docs:
            self.docs[name] = Document((self.root/name).read_bytes(),'PCB' if name==self.model['pcb'] else 'SCH_PAGE')
        return self.docs[name]

    def once(self,key):
        require(key not in self.touched,'同一对象存在重复修改')
        self.touched.add(key)

    def part(self,ref):
        require(ref in self.expected,'未知位号')
        return self.expected[ref]

    def place_components(self,ref,x,y):
        part = self.part(ref)
        self.once(('place',ref))
        pos = dict(x=number(x),y=number(y))
        require(not any(all(p['placement'][k]==v for k,v in pos.items()) for p in self.expected.values()),
                '坐标未变化或中心点重叠')
        self.board.get('COMPONENT',part['object']).update(pos)
        part['placement'].update(pos)

    def normalize_display(self):
        """Only fill omitted LCEDA display settings, never replace explicit choices."""
        self.once(('display',))
        count = 0
        for _,body in self.board.all('PREFERENCE'):
            if 'preferenceConfig' not in body:
                body['preferenceConfig'] = ''
                count += 1
        for key,body in self.board.all('PRIMITIVE'):
            if 'display' not in body and json.loads(key) in (
                    ['PRIMITIVE','DRC',0],['PRIMITIVE','PROHIBITEDREGION',0],['PRIMITIVE','PARTITION',0]):
                body['display'] = True
                count += 1
        require(count,'未发现可补齐的 PCB 显示配置')

    def _change(self,ref,updates,inherit=()):
        target = self.part(ref)
        self.once(('part',ref))
        link = next(l for l in self.model['links'] if l['ref']==ref)
        require(link['status']=='matched','换料需要原理图与 PCB 唯一实例关联')
        other = link['schematic']
        sch = self.doc(other['file'])
        for k,v in updates.items():
            if target.get(k)==v:
                continue
            if k not in inherit:
                self.board.attribute(target,FIELDS[k],v)
                sch.attribute(other,FIELDS[k],v)
            target[k] = v
        net = self.model['enet']
        if net:
            if net not in self.extra:
                self.extra[net] = load_json(self.root/net)
            matched = [c['props'] for c in self.extra[net]['components'].values() if c['props']['Designator']==ref]
            require(len(matched)==1,'网表位号不唯一')
            matched[0].update({FIELDS[k]:v for k,v in updates.items()})
        bom = self.model['bom_file']
        if bom:
            self.extra[bom] = _bom(self.extra.get(bom,(self.root/bom).read_bytes()),bom,ref,updates)

    def set_value(self,ref,value):
        part = self.part(ref)
        require(part['kind'] in ('resistor','capacitor') and passive(value,part['kind']) is not None,
                '仅支持有效的阻容标称值')
        require(part.get('value')!=value,'参数未变化')
        self._change(ref,dict(value=value))

    def replace_component(self,ref,donor):
        target,part = self.part(ref),self.model['components'].get(donor)
        require(part and part['kind']==target['kind'] and part['kind'] in ('resistor','capacitor'),
                '需要同工程同类型阻容器件')
        require(part.get('footprint') and part['footprint']==target.get('footprint')
                and set(part['pins'])==set(target['pins']) and len(part['pins'])==2,
                '封装或引脚不兼容')
        require(part.get('device') and part.get('mpn') and part['mpn']!=target.get('mpn')
                and passive(part.get('value'),part['kind']) is not None,'替换器件缺少料号、器件库或有效参数')
        require(all(part.get(k) for k in FIELDS if target.get(k)),'替换会遗留旧料号字段')
        links={l['ref']:l for l in self.model['links']}
        inherited=set()
        if target.get('from_device') and links[donor]['status']=='matched':
            a,b=(links[key]['schematic'] for key in (ref,donor))
            require(a['file']==b['file'],'跨文件换料需要同步符号库')
            sch=self.doc(a['file'])
            board=self.board.get('COMPONENT',target['object'])
            source=self.board.get('COMPONENT',part['object'])
            if 'DeviceName' in board.get('attrs',{}):
                board['attrs']['DeviceName']=source['attrs']['DeviceName']
            if b.get('unit'):
                symbol=next(v['value'] for _,v in sch.all('ATTR')
                            if v.get('parentId')==b['object'] and v.get('key')=='Symbol')
                sch.get('COMPONENT',a['object'])['partId']=b['unit']
                sch.attribute(a,'Symbol',symbol)
            inherited=set(target['from_device']).intersection(part.get('from_device',[]),
                        a.get('from_device',[]),b.get('from_device',[]))
        self._change(ref,{k:part[k] for k in FIELDS if part.get(k)},inherited)

    def edit_schematic(self,file,net,points):
        require(file in {p['file'] for p in self.model['pages']} and net in self.model['nets'],
                '需要已索引的页面和网络')
        doc = self.doc(file)
        groups = {b['parentId'] for _,b in doc.all('ATTR') if b.get('key')=='NET' and b.get('value')==net}
        require(len(groups)==1,'原理图网络导线组不唯一')
        group, = groups
        doc.get('WIRE',group)
        segments = list(_path(points))
        require(any(b.get('lineGroup')==group and points[0] in
                    ([b['startX'],b['startY']],[b['endX'],b['endY']]) for _,b in doc.all('LINE')),
                '导线起点必须接现有同网端点')
        for segment in segments:
            line = dict(segment,lineGroup=group,yAxisDirection='up',strokeWidth=None)
            self.geometry[file][doc.append('LINE',line)] = line

    def sync_pcb(self,pins):
        net = self.model['enet']
        require(net and isinstance(pins,list) and pins,'同步需要独立导出网表与明确的引脚清单')
        from reda.checks.topology import from_netlist
        exported = from_netlist(load_json(self.root/net))
        for key in pins:
            ref,pin = key.rsplit('.',1)
            self.once(('pin',key))
            part = self.part(ref)
            target = exported.pins[ref][pin]
            old = part['pins'][pin]
            require(target in self.model['nets'] and target!=old,'只同步不同的已知网络')
            require(not any(b.get('netName') in (target,old) for tag in ('LINE','VIA','POLY','POUR')
                            for _,b in self.board.all(tag)),'目标网络已有铜箔，请先复核布线')
            pads = [k for k,_ in self.board.all('PAD_NET') if json.loads(k)[1:3]==[part['object'],pin]]
            require(pads,'未找到 PCB 焊盘')
            for k in pads:
                self.board.get('PAD_NET',k)['padNet'] = target
            part['pins'][pin] = target

    def route_pcb(self,net,points,width,layer):
        require(net in self.model['nets'] and type(layer) is int and layer in self.route_layers
                and 0<number(width)<=1000,'需要已知网络、顶底层及正线宽')
        for segment in _path(points):
            line = dict(segment,netName=net,layerId=layer,width=width,
                        partitionId='',groupId=0,locked=False,zIndex=-1)
            self.geometry[self.model['pcb']][self.board.append('LINE',line)] = line

    def add_via(self,net,x,y,diameter,drill):
        require(net in self.model['nets'] and 0<number(drill)<number(diameter)<=1000,'网络或过孔尺寸无效')
        via = dict(partitionId='',groupId=0,netName=net,ruleName='',centerX=number(x),centerY=number(y),
                   holeDiameter=drill,viaDiameter=diameter,viaType='NORMAL',locked=False,
                   topSolderExpansion=None,bottomSolderExpansion=None,unusedInnerLayers=[],propagationDelay=0)
        self.geometry[self.model['pcb']][self.board.append('VIA',via)] = via

    def generate(self,steps,*,sheet_plan=False,pcb_plan=False):
        require(isinstance(steps,list) and 1<=len(steps)<=64,'一次提交 1 至 64 项修改')
        allowed = ('place_components','replace_component','set_value','edit_schematic','sync_pcb','route_pcb',
                   'normalize_display','add_via')
        for step in steps:
            if pcb_plan and step.get('op')=='remove_routes':
                for tag in ('LINE','VIA'):
                    for key,body in list(self.board.all(tag)):
                        if body.get('netName')==step['net']:
                            self.board.remove(tag,key)
                            del self.geometry[self.model['pcb']][key]
                continue
            if sheet_plan and step.get('op')=='generate_sheets':
                from .sheets import generate
                generate(self,step['groups'])
                continue
            require(isinstance(step,dict) and step.get('op') in allowed,'未知 EDA 操作')
            getattr(self,step['op'])(**{k:v for k,v in step.items() if k!='op'})
        files = {name:doc.render() for name,doc in self.docs.items()}
        files.update({k:v if isinstance(v,bytes) else encode(v).encode() for k,v in self.extra.items()})
        return {k:v for k,v in files.items() if sha(v)!=self.model['files'][k]}

    def verify(self,after):
        require(after['geometry']==self.geometry,'原理图导线或 PCB 几何回读不一致')
        require(after['components'].keys()==self.expected.keys(),'位号集合意外变化')
        for ref,part in self.expected.items():
            actual = after['components'][ref]
            for k in ('pins','placement','instance','footprint','package',*FIELDS):
                require(actual.get(k)==part.get(k),f'{ref} {k} 回读不一致')
        for link in after['links']:
            if ('part',link['ref']) in self.touched:
                require(link['status']=='matched','修改后原理图关联失效')
                for key in FIELDS:
                    if link['pcb'].get(key)!=self.model['components'][link['ref']].get(key):
                        require(link['schematic'].get(key)==link['pcb'].get(key),
                                f"{link['ref']} {key} 原理图回读不一致")
        require(not set(after['baseline']['failures'])-set(self.model['baseline']['failures']),
                '修改引入新的基线错误')


def _publish(project,root,manifest,model,updates,revision=None,*,intent,validate_copy=None):
    dest = security.safe_path(project,'candidates')
    require(dest==project/'candidates' and not dest.is_relative_to(root),'输出路径冲突')
    dest.mkdir(exist_ok=True)
    token = uuid4().hex
    expected = dict(model['files'])
    expected.update({k:sha(v) for k,v in updates.items()})
    with tempfile.TemporaryDirectory(dir=project/'.pipeline') as tmp:
        work = Path(tmp)/manifest.stem
        for name,digest in model['files'].items():
            security.checkpoint()
            data = checked(root,name).read_bytes()
            require(sha(data)==digest,'复制时源文件变化')
            target = work/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(updates.get(name,data))
        after = read(Path(tmp),manifest.stem+'/'+manifest.name)
        require(after['files']==expected,'副本存在意外文件差异')
        if revision:
            revision.verify(after)
        if validate_copy:
            validate_copy(work,after)
            require(inventory(work)==expected,'复验期间副本变化')
        require(inventory(root)==model['files'],'源工程已变化')
        security.checkpoint()
        published = dest/token
        published.mkdir()
        published = published/manifest.stem
        intent['candidate'] = (published/manifest.name).relative_to(project).as_posix()
        os.rename(work,published)
        try:
            candidate = (published/manifest.name).relative_to(project).as_posix()
            final = read(project,candidate)
            require(final['files']==expected,'发布后磁盘回读不一致')
            if revision:
                revision.verify(final)
            require(inventory(root)==model['files'],'发布期间源工程已变化')
            return final
        except Exception:
            os.rename(published,work)
            raise


def apply(project,source,snapshot,steps):
    return _apply(project,source,snapshot,steps,(1,2))


def _apply(project,source,snapshot,steps,route_layers,validate_copy=None,*,sheet_plan=False):
    with writer(project):
        manifest = checked(project,source)
        require(manifest.suffix.lower()=='.eprj3' and Path(source).parts[0] in ('engineering','candidates'),
                '仅支持已导入的工程或候选副本')
        model = read(project,source)
        require(model['snapshot']==snapshot and model['pcb'],'工程版本不符或没有 PCB')
        rev = Revision(manifest.parent,model)
        rev.route_layers = route_layers
        updates = rev.generate(steps,sheet_plan=sheet_plan,pcb_plan=bool(validate_copy) and not sheet_plan)
        require(updates,'没有有效改动')
        index = Index(project)
        for name,digest in model['files'].items():
            require(index.put(checked(manifest.parent,name).read_bytes())==digest,'基线备份失败')
        receipt = dict(files=model['files'],manifest=manifest.name,source=source,snapshot=snapshot)
        recovery = fingerprint(receipt)
        index.save('recovery',recovery,receipt)
        request_id = fingerprint([source,snapshot,steps])
        old = index.get('edit',request_id,{})
        if old:
            latest = read(project,old['source'])
            require(latest['snapshot']==old['snapshot'],'已发布副本变化，禁止重发')
            if validate_copy:
                validate_copy((project/old['source']).parent,latest)
            return dict(old,replayed=True)
        with edit_journal.publishing(project,source,snapshot,[step['op'] for step in steps],recovery) as intent:
            after = _publish(project,manifest.parent,manifest,model,updates,rev,intent=intent,
                             validate_copy=validate_copy)
            intent.update(candidate=after['source'],after=after['snapshot'])
            receipt = dict(status='PASS',scope='副本修改及磁盘回读',recovery=recovery,
                        source=after['source'],snapshot=after['snapshot'],before=snapshot,
                        delta=diff(model,after),baseline=after['baseline'],
                        invalidated=['ERC','DRC','仿真','实测','采购核对','制造文件'],authorized=False)
            index.save('edit',request_id,receipt)
            return receipt


def restore(project,recovery):
    with writer(project):
        index = Index(project)
        record = index.get('recovery',recovery)
        require(fingerprint(record)==recovery and fingerprint(record['files'])==record['snapshot'],'恢复记录已损坏')
        with tempfile.TemporaryDirectory(dir=project/'.pipeline') as tmp:
            root = Path(tmp)
            for name,digest in record['files'].items():
                target = security.safe_path(root,name)
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(index.read(digest))
            manifest = checked(root,record['manifest'])
            require(inventory(root)==record['files'],'恢复校验失败')
            with edit_journal.publishing(project,record['source'],record['snapshot'],['restore'],recovery) as intent:
                final = _publish(project,root,manifest,record,{},intent=intent)
                intent.update(candidate=final['source'],after=final['snapshot'])
                return dict(status='PASS',scope='基线副本恢复',source=final['source'],snapshot=final['snapshot'])

"""G-03–G-05. Versioned module snapshots and conservative interface checks."""
import json
import math
import re
from collections import defaultdict
from decimal import Decimal

from reda.core import security
from reda.core.graph import reachable
from reda.core.arguments import reject_if, require
from reda.checks.electrical import _interval
from reda.core.jsonio import _unique_object
from reda.references.catalog import Index, fingerprint, sha
from reda.references import module_input
from . import checked, packages, read

REUSABLE = ('MIT','BSD-2-Clause','BSD-3-Clause','Apache-2.0','CC0-1.0','owned')


def extract(ir, refs, name, ports=None, license='unknown', records=None, rules=None):
    if (not isinstance(refs,list) or not refs or len(set(refs))!=len(refs)
            or not set(refs)<=ir['components'].keys() or not isinstance(name,str) or not name.strip()):
        raise ValueError('需要模块名称和唯一有效的位号')
    chosen = set(refs)
    nets,external = {},[]
    for net,pins in ir['nets'].items():
        local = [pin for pin in pins if pin.rsplit('.',1)[0] in chosen]
        if local:
            nets[net] = local
            if len(local)<len(pins):
                external.append(net)
    ports = {} if ports is None else ports
    reject_if(not isinstance(ports,dict) or ports.keys()-nets.keys(), '端口须对应模块网络')
    for port in ports.values():
        reject_if(not isinstance(port,dict) or set(port)!={'direction','type','voltage','ma'} or
                  port['direction'] not in ('in','out') or not isinstance(port['type'],str)
                  or not port['type'].strip() or type(port['ma']) not in (int,float)
                  or not math.isfinite(port['ma']) or port['ma']<0, '端口需提供方向、接口类型、电压范围和非负电流 mA')
        _interval(port['voltage'])
    reject_if(not isinstance(license,str) or (rules is not None and not isinstance(rules,dict))
              or (records is not None and not isinstance(records,list)), '许可、验证记录或使用条件格式无效')
    resources = (rules or {}).get('exclusive',[])
    require(isinstance(resources,list) and all(isinstance(r,str) and r.strip() for r in resources), '独占资源必须是非空名称列表')
    reject_if(any(not isinstance(r,dict) or r.get('status') not in ('PASS','FAIL','UNVERIFIED')
              or not isinstance(r.get('evidence'),str) or not r['evidence'].strip()
              or r.get('snapshot')!=ir['snapshot'] for r in records or []), '验证记录必须关联工程版本及证据')
    result = dict(schema='reda.module.v1',name=name,source=ir['source'],snapshot=ir['snapshot'],
                  license=license,records=records or [],rules=rules or {},ports=ports,nets=nets,
                  failures=ir['baseline']['failures'],
                  undeclared=sorted(set(external)-ports.keys()),
                  components={r:ir['components'][r] for r in refs},
                  bom={r:ir['bom'].get(r) for r in refs},
                  schematic=[link for link in ir['links'] if link['ref'] in chosen],
                  branches=[b for b in ir['branches'] if set(b['refs'])<=chosen],
                  checks=[c for c in ir['constraints'] if c['ref'] in chosen])
    if 'origin' in ir:
        require(license==ir['origin']['license'], '不能改变参考来源的许可')
        result['origin'] = ir['origin']
    return dict(result,id=fingerprint(result))


def detect(ir):
    return [dict(name=b['kind'],refs=sorted(set(b['refs'])),evidence=b['evidence'],
                 formula=b.get('formula'),nominal=b.get('nominal')) for b in ir['branches']]


def save(project,module):
    Index(project).save('module',module['id'],module)
    return dict(id=module['id'],name=module['name'],undeclared=module['undeclared'])


def search(project,query=''):
    with Index(project).database() as db:
        rows = db.execute("SELECT id,json_extract(data,'$.name'),json_extract(data,'$.snapshot') "
                          "FROM entries WHERE kind='module' ORDER BY rowid DESC")
        return [dict(id=i,name=n,snapshot=s) for i,n,s in rows if query.casefold() in n.casefold()][:100]


def load(project,key):
    item = Index(project).get('module',key)
    reject_if(item['id']!=key or fingerprint({k:v for k,v in item.items() if k!='id'})!=key, '模块快照已损坏')
    return item


def report_records(project, records):
    """Resolve explicit project report paths. Never supply a verdict or a missing revision."""
    require(isinstance(records,list) and len(records)<=32, '验证报告最多 32 份')
    result = []
    for entry in records:
        if isinstance(entry,dict):
            result.append(entry)
            continue
        require(isinstance(entry,str) and entry.startswith('checks/'), '报告路径须在本项目 checks/ 下')
        path = checked(project,entry)
        require(path.suffix.lower()=='.json' and path.stat().st_size<=1024**2, '报告须为 1 MiB 内的 JSON')
        data = path.read_bytes()
        report = json.loads(data,object_pairs_hook=_unique_object)
        require(isinstance(report,dict) and report.get('status') in ('PASS','FAIL','UNVERIFIED')
                and report.get('snapshot'), '报告缺少验证状态或快照')
        result.append(dict(status=report['status'],snapshot=report['snapshot'],evidence=entry,sha256=sha(data)))
    return result


def resolve(project, key, models):
    """Reconstruct each saved selection against one current, request-local source."""
    module = load(project, key)
    source = module['source']
    if source.startswith('shared:'):
        models[source] = packages.replay(project,module)
        return module
    if source not in models:
        models[source] = (module_input.replay(project,module['origin']) if source.startswith('reference:')
                          else read(project,source))
    ir = models[source]
    require(ir['snapshot'] == module['snapshot'], source+' 来源版本已变化')
    current = extract(ir, list(module['components']), **{k: module[k] for k in
                      ('name', 'ports', 'license', 'records', 'rules')})
    require(current['id'] == key, source+' 模块内容与当前解析结果不一致')
    return module


def _same_fields(left,right):
    """Reports may use 3.0 for 3, but JSON true and false are never numbers."""
    if isinstance(right,dict):
        return (isinstance(left,dict) and left.keys()==right.keys()
                and all(_same_fields(left[k],v) for k,v in right.items()))
    if isinstance(right,list):
        return (isinstance(left,list) and len(left)==len(right)
                and all(_same_fields(a,b) for a,b in zip(left,right)))
    if type(right) in (int,float):
        return type(left) in (int,float) and left==right
    return type(left) is type(right) and left==right


def proof(project,module,record):
    """Bind the report to both the source revision and the declared interface."""
    if record.get('status')!='PASS' or not record.get('sha256'):
        return None
    try:
        if module['source'].startswith('shared:'):
            report = module['proofs'][record['sha256']]
        else:
            path = checked(project,record['evidence'])
            if path.suffix.lower()!='.json' or path.stat().st_size>1024**2:
                return None
            data = path.read_bytes()
            if sha(data)!=record['sha256']:
                return None
            report = json.loads(data,object_pairs_hook=_unique_object)
        if (isinstance(report,dict) and report.get('status')=='PASS'
                and report.get('snapshot')==module['snapshot']
                and report.get('refs')==sorted(module['components'])
                and _same_fields(report.get('ports'),module['ports'])
                and ('parameters' not in module['rules'] or
                     _same_fields(report.get('parameters'),module['rules']['parameters']))
                and all(isinstance(report.get(k),str) and report[k].strip() for k in ('test','result'))):
            return {k:report[k] for k in ('status','snapshot','refs','ports','test','result','parameters') if k in report}
    except (ValueError,OSError,RecursionError,KeyError,TypeError):
        return None


def _verified(project,module,record):
    return proof(project,module,record) is not None


def review(project, module):
    """One eligibility check for the inspector, sharing and composition."""
    errors, unknown, blocked = [], [], []
    if module['license'] not in REUSABLE:
        blocked.append('许可范围未确认')
    if module['undeclared'] or not module['ports']:
        unknown.append('存在未声明端口或无端口')
    if module.get('failures'):
        blocked.append('来源工程存在未处理的基线错误')
    if not module['records'] or not all(_verified(project,module,r) for r in module['records']):
        unknown.append('模块验证证据缺失、版本变化或接口不匹配')
    if any(c['status'].lower()=='fail' for c in module['checks']+module['records']):
        errors.append('存在失败验证记录')
    if any(c['status']=='unverified' for c in module['checks']):
        unknown.append('供电约束未核实')
    status = 'FAIL' if errors else 'BLOCKED' if blocked else 'UNVERIFIED' if unknown else 'PASS'
    return dict(status=status, failures=errors, blocked=blocked, unknown=unknown,
                level='L2' if status=='PASS' else 'L1', authorized=False)


def compose(project,instances,connections):
    models, cache = {}, {}
    def lookup(key):
        if key not in cache:
            cache[key] = resolve(project, key, models)
        return project, cache[key]
    return evaluate(instances, connections, lookup)


def evaluate(instances,connections,resolve):
    """Check saved modules or ephemeral selections against their own evidence roots."""
    if not isinstance(instances,dict) or not 2<=len(instances)<=64 or not isinstance(connections,list):
        raise ValueError('需要 2 至 64 个模块实例及连接清单')
    ports,components,bom,nets,resources = {},{},{},{},{}
    errors,unknown,blocked,gaps = [],[],[],[]
    for alias,key in instances.items():
        require(re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,31}',alias), '模块实例名无效')
        try:
            project,m = resolve(key)
        except (security.AccessDenied, security.ApprovalRequired):
            raise
        except (ValueError, OSError) as exc:
            security.checkpoint()
            return dict(status='BLOCKED', scope='模块来源、报告和接口', failures=[], unknown=[],
                        blocked=[alias+' '+str(exc)], loads_ma={}, gaps=[], authorized=False)
        status = review(project,m)
        for dest, kind in ((blocked,'blocked'),(unknown,'unknown'),(errors,'failures')):
            dest.extend(alias+' '+issue for issue in status[kind])
        for resource in m['rules'].get('exclusive',[]):
            if resource in resources:
                errors.append(f'{alias} 和 {resources[resource]} 冲突 · {resource}')
            resources[resource] = alias
        for ref,part in m['components'].items():
            components[alias+'.'+ref] = dict(part,ref=alias+'.'+ref,
                pins={n:alias+'.'+net if net else '' for n,net in part['pins'].items()})
            bom[alias+'.'+ref] = m['bom'][ref]
        for net,pins in m['nets'].items():
            nets[alias+'.'+net] = [alias+'.'+p for p in pins]
        ports.update({alias+'.'+n:p for n,p in m['ports'].items()})
    inputs_ready = not (errors or unknown or blocked)
    targets,loads = {},defaultdict(Decimal)
    neighbors = {name:set() for name in instances}
    for pair in connections:
        if not isinstance(pair,list) or len(pair)!=2 or not all(k in ports for k in pair):
            raise ValueError('连接格式为 [源实例.网络, 目标实例.网络]')
        src,dst = pair
        a,b = ports[src],ports[dst]
        if a['direction']!='out' or b['direction']!='in' or dst in targets or src.split('.')[0]==dst.split('.')[0]:
            errors.append(dst+' 端口方向、多驱动或自连接冲突')
            continue
        targets[dst] = src
        left,right = src.split('.')[0],dst.split('.')[0]
        neighbors[left].add(right)
        neighbors[right].add(left)
        loads[src] += Decimal(str(b['ma']))
        if a['type']!=b['type']:
            errors.append(dst+' 接口类型不匹配')
            gaps.append(dict(slot=left, port=src.split('.',1)[1], code='interface', required=b['type']))
        if a['voltage'][0]<b['voltage'][0] or a['voltage'][1]>b['voltage'][1]:
            errors.append(dst+' 电压范围不兼容')
            gaps.append(dict(slot=left, port=src.split('.',1)[1], code='voltage', required=b['voltage'],
                             actual=a['voltage'], type=b['type']))
    output_types = defaultdict(set)
    for name,p in ports.items():
        if p['direction']=='out':
            output_types[name.split('.',1)[0]].add(p['type'])
    for name,p in ports.items():
        if p['direction']=='in' and name not in targets:
            unknown.append(name+' 未连接输入')
            receiver,net = name.split('.',1)
            sources = output_types.keys()-{receiver}
            if len(sources)==1 and p['type'] not in output_types[next(iter(sources))]:
                gaps.append(dict(slot=next(iter(sources)),target=name,code='missing_output',
                                 required=p['type'],voltage=p['voltage'],load_ma=p['ma']))
            else:
                gaps.append(dict(slot=receiver,port=net,code='unconnected',
                                 type=p['type'],voltage=p['voltage'],load_ma=p['ma']))
        if loads.get(name,0)>Decimal(str(p['ma'])):
            errors.append(name+' 总负载超过输出能力')
            gaps.append(dict(slot=name.split('.',1)[0], port=name.split('.',1)[1], code='capacity',
                             type=p['type'], voltage=p['voltage'], load_ma=float(loads[name]), capacity_ma=p['ma']))
    if not targets:
        unknown.append('无模块间有效连接')
    missing = instances.keys()-reachable(neighbors,[next(iter(instances))])
    if missing:
        unknown.append('存在未接入组合的模块 · '+', '.join(sorted(missing)))
    status = 'FAIL' if errors else 'BLOCKED' if blocked else 'UNVERIFIED' if unknown else 'PASS'
    result = dict(status=status,scope='声明的模块接口与负载预算',failures=errors,blocked=blocked,
                  unknown=unknown,loads_ma={key:float(ma) for key,ma in loads.items()},gaps=gaps,
                  inputs_ready=inputs_ready,authorized=False)
    if status=='PASS':
        for dst,src in targets.items():
            nets[src].extend(nets.pop(dst))
        for part in components.values():
            part['pins'] = {pin:targets.get(net,net) for pin,net in part['pins'].items()}
        result['design'] = dict(schema='reda.composition.v1',instances=instances,components=components,
                                nets=nets,bom=bom,connections=connections)
    return result

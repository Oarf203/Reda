"""G-03–G-05. Versioned module snapshots and conservative interface checks."""
import json
import math
import re
from collections import defaultdict

from reda.checks.electrical import _interval
from reda.core.jsonio import _unique_object
from reda.references.catalog import Index, fingerprint, sha
from . import checked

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
    if not isinstance(ports,dict) or ports.keys()-nets.keys():
        raise ValueError('端口须对应模块网络')
    for port in ports.values():
        if (not isinstance(port,dict) or set(port)!={'direction','type','voltage','ma'} or
                port['direction'] not in ('in','out') or not isinstance(port['type'],str)
                or not port['type'].strip() or type(port['ma']) not in (int,float)
                or not math.isfinite(port['ma']) or port['ma']<0):
            raise ValueError('端口需提供方向、接口类型、电压范围和非负电流 mA')
        _interval(port['voltage'])
    if (not isinstance(license,str) or (rules is not None and not isinstance(rules,dict))
            or (records is not None and not isinstance(records,list))):
        raise ValueError('许可、验证记录或使用条件格式无效')
    resources = (rules or {}).get('exclusive',[])
    if not isinstance(resources,list) or not all(isinstance(r,str) and r.strip() for r in resources):
        raise ValueError('独占资源必须是非空名称列表')
    if any(not isinstance(r,dict) or r.get('status') not in ('PASS','FAIL','UNVERIFIED')
           or not isinstance(r.get('evidence'),str) or not r['evidence'].strip()
           or r.get('snapshot')!=ir['snapshot'] for r in records or []):
        raise ValueError('验证记录必须关联工程版本及证据')
    result = dict(schema='reda.module.v1',name=name,source=ir['source'],snapshot=ir['snapshot'],
                  license=license,records=records or [],rules=rules or {},ports=ports,nets=nets,
                  failures=ir['baseline']['failures'],
                  undeclared=sorted(set(external)-ports.keys()),
                  components={r:ir['components'][r] for r in refs},
                  bom={r:ir['bom'].get(r) for r in refs},
                  schematic=[link for link in ir['links'] if link['ref'] in chosen],
                  branches=[b for b in ir['branches'] if set(b['refs'])<=chosen],
                  checks=[c for c in ir['constraints'] if c['ref'] in chosen])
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
    if item['id']!=key or fingerprint({k:v for k,v in item.items() if k!='id'})!=key:
        raise ValueError('模块快照已损坏')
    return item


def _verified(project,module,record):
    """Bind the report to both the source revision and the declared interface."""
    if record.get('status')!='PASS' or not record.get('sha256'):
        return False
    try:
        path = checked(project,record['evidence'])
        if path.suffix.lower()!='.json' or path.stat().st_size>1024**2:
            return False
        data = path.read_bytes()
        if sha(data)!=record['sha256']:
            return False
        report = json.loads(data,object_pairs_hook=_unique_object)
        return (isinstance(report,dict) and report.get('status')=='PASS'
                and report.get('snapshot')==module['snapshot']
                and report.get('refs')==sorted(module['components'])
                and report.get('ports')==module['ports']
                and ('parameters' not in module['rules'] or
                     report.get('parameters')==module['rules']['parameters'])
                and all(isinstance(report.get(k),str) and report[k].strip() for k in ('test','result')))
    except (ValueError,OSError,RecursionError):
        return False


def compose(project,instances,connections):
    return evaluate(instances,connections,lambda key:(project,load(project,key)))


def evaluate(instances,connections,resolve):
    """Check saved modules or ephemeral selections against their own evidence roots."""
    if not isinstance(instances,dict) or not 2<=len(instances)<=64 or not isinstance(connections,list):
        raise ValueError('需要 2 至 64 个模块实例及连接清单')
    ports,components,bom,nets,resources = {},{},{},{},{}
    errors,unknown,blocked = [],[],[]
    for alias,key in instances.items():
        if not re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,31}',alias):
            raise ValueError('模块实例名无效')
        project,m = resolve(key)
        if m['license'] not in REUSABLE:
            blocked.append(alias+' 许可范围未确认')
        if m['undeclared'] or not m['ports']:
            unknown.append(alias+' 存在未声明端口或无端口')
        if m.get('failures'):
            blocked.append(alias+' 来源工程存在未处理的基线错误')
        if not m['records'] or not all(_verified(project,m,r) for r in m['records']):
            unknown.append(alias+' 模块验证证据缺失、版本变化或接口不匹配')
        if any(c['status'].lower()=='fail' for c in m['checks']+m['records']):
            errors.append(alias+' 存在失败验证记录')
        if any(c['status']=='unverified' for c in m['checks']):
            unknown.append(alias+' 供电约束未核实')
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
    targets,loads = {},defaultdict(float)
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
        loads[src] += b['ma']
        if a['type']!=b['type']:
            errors.append(dst+' 接口类型不匹配')
        if a['voltage'][0]<b['voltage'][0] or a['voltage'][1]>b['voltage'][1]:
            errors.append(dst+' 电压范围不兼容')
    for name,p in ports.items():
        if p['direction']=='in' and name not in targets:
            unknown.append(name+' 未连接输入')
        if loads.get(name,0)>p['ma']:
            errors.append(name+' 总负载超过输出能力')
    if not targets:
        unknown.append('无模块间有效连接')
    reachable = set()
    pending = [next(iter(instances))]
    while pending:
        name = pending.pop()
        if name not in reachable:
            reachable.add(name)
            pending.extend(neighbors[name]-reachable)
    if len(reachable)!=len(instances):
        unknown.append('存在未接入组合的模块 · '+', '.join(sorted(instances.keys()-reachable)))
    status = 'FAIL' if errors else 'BLOCKED' if blocked else 'UNVERIFIED' if unknown else 'PASS'
    result = dict(status=status,scope='声明的模块接口与负载预算',failures=errors,blocked=blocked,
                  unknown=unknown,loads_ma=dict(loads),authorized=False)
    if status=='PASS':
        for dst,src in targets.items():
            nets[src].extend(nets.pop(dst))
        for part in components.values():
            part['pins'] = {pin:targets.get(net,net) for pin,net in part['pins'].items()}
        result['design'] = dict(schema='reda.composition.v1',instances=instances,components=components,
                                nets=nets,bom=bom,connections=connections)
    return result

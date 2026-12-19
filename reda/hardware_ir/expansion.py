"""Compile a bounded hierarchy into physical pins. Never consult the independent intent."""
from collections import defaultdict
from reda.components import matches, select
from reda.core.digest import fingerprint
from reda.core.jsonio import mapping


def from_library(project,selection):
    """Materialize the previously verified G-03–G-05 interface graph, including local nets."""
    from . import modules
    mapping(selection,'composition')
    instances=mapping(selection.get('instances'),'instances')
    result=modules.compose(project,instances,selection.get('connections'))
    if result['status']!='PASS':
        raise ValueError('模块接口未通过 '+str(result)[:360])
    parts={}
    refs=mapping(selection.get('refs'),'refs')
    offers=mapping(selection.get('offers'),'offers')
    links=result['design']['components']
    if set(links)!=set(refs) or set(links)!=set(offers):
        raise ValueError('模块展开必须逐个绑定既有器件与真实候选')
    names={}
    for label,item in links.items():
        ref=refs[label]
        if not isinstance(ref,str) or ref in parts:
            raise ValueError('组合后位号冲突')
        spec=mapping(offers[label],label)
        if item.get('mpn') and item['mpn']!=select(spec)['mpn']:
            raise ValueError('替换已验证模块物料前须重新核验 '+ref)
        if item.get('pin_names') and item['pin_names']!=spec['pins']:
            raise ValueError('库模块引脚定义变化 '+ref)
        nets={k:names.setdefault(v,'N'+str(len(names)+1)) if v else '' for k,v in item['pins'].items()}
        parts[ref]=dict(spec,nets=nets)
    return dict(parts=parts),names


def expand(design,project=None):
    mapping(design,'design')
    if 'composition' in design:
        if project is None or set(design)!={'composition'}:
            raise ValueError('模块组合需要已初始化工程和独立组合规格')
        resolved,names=from_library(project,design['composition'])
        ir=expand(resolved)
        ir.update(snapshot=fingerprint(design),module_networks=names,modules=design['composition']['instances'])
        return ir
    templates=design.get('modules',{})
    offers=design.get('offers',{})
    if not isinstance(templates,dict) or not isinstance(offers,dict):
        raise ValueError('无效模块或候选表')
    components, nets, owners, provenance = {},defaultdict(list),{},[]
    def visit(block, path, ports, rename, stack):
        mapping(block,'module')
        if len(stack)>12 or len(provenance)>200:
            raise ValueError('模块展开超限')
        used=set()
        def resolve(net):
            if net=='':
                return ''
            if not matches(net,r'[A-Za-z][A-Za-z0-9_+-]{0,47}'):
                raise ValueError('网络名无效')
            used.add(net)
            if net in ports:
                return ports[net]
            qualified='_'.join((*path,net))
            if owners.setdefault(qualified,path)!=path:
                raise ValueError('模块内部网与外部网重名 '+qualified)
            return qualified
        rows=block.get('parts',{})
        children=block.get('instances',{})
        if not isinstance(rows,dict) or not isinstance(children,dict) or not (rows or children):
            raise ValueError('缺少内部电路 '+'.'.join(path))
        for key,spec in rows.items():
            mapping(spec,key)
            ref=rename.get(key,key)
            if not matches(ref,r'[A-Z]{1,6}[1-9][0-9]{0,5}') or ref in components or len(components)>=200:
                raise ValueError('非法、重复或过多位号 '+str(ref))
            choices=spec.get('candidates',[])
            if not isinstance(choices,list):
                raise ValueError('候选格式无效')
            try:
                chosen=select(dict(spec,candidates=[offers.get(o) if isinstance(o,str) else o for o in choices]))
            except ValueError as exc:
                raise ValueError(ref+' '+str(exc)) from exc
            links=mapping(spec.get('nets'),ref)
            if set(links)!=set(chosen['pins']):
                raise ValueError(ref+' 缺少真实引脚或多余连线')
            assigned={n:resolve(v) for n,v in links.items()}
            for num,net in assigned.items():
                if net:
                    nets[net].append(ref+'.'+num)
            components[ref]=dict(chosen=chosen,pins=assigned,pin_names=chosen['pins'],
                mpn=chosen['mpn'],package=chosen['package'],group='.'.join(path) or 'main')
        for name,child in children.items():
            mapping(child,name)
            key=child.get('module')
            if (not matches(name,r'[A-Za-z][A-Za-z0-9]{0,15}') or not isinstance(key,str)
                    or key in stack or key not in templates):
                raise ValueError('模块未展开或递归引用 '+name)
            tpl=mapping(templates[key],key)
            if not tpl.get('source') or tpl.get('license') not in (
                    'owned','MIT','BSD-2-Clause','BSD-3-Clause','Apache-2.0','CC0-1.0'):
                raise ValueError('模块缺少来源或许可 '+name)
            bind=child.get('ports',{})
            refs=child.get('refs',{})
            if (not isinstance(bind,dict) or not isinstance(refs,dict) or set(bind)!=set(tpl.get('ports',[]))
                    or any(not v for v in bind.values()) or set(refs)-set(tpl.get('parts',{}))):
                raise ValueError('模块端口或位号映射不符 '+name)
            provenance.append(dict(path='.'.join((*path,name)),source=tpl['source'],license=tpl['license'],
                                   snapshot=fingerprint(tpl)))
            visit(tpl,(*path,name),{k:resolve(v) for k,v in bind.items()},
                  {k:rename.get(v,v) for k,v in refs.items()},(*stack,key))
        if set(ports)-used:
            raise ValueError('未连接模块端口')
    visit(design,(),{},{},())
    if not nets or any(len(v)<2 for v in nets.values()):
        raise ValueError('没有有效网络或存在悬空网络 '+','.join(k for k,v in nets.items() if len(v)<2))
    folded={k.casefold() for k in nets}
    if len(folded)!=len(nets) or max(map(len,nets))>72:
        raise ValueError('网络同名或过长')
    return dict(schema='reda.physical.v1',snapshot=fingerprint(design),components=components,
                nets=dict(nets),modules=provenance,release='BLOCKED')

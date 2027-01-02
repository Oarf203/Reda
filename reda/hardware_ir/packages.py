"""Pinned logical module packages. No source directory or executable files are copied."""
from reda.core.arguments import require
from reda.core.digest import encode, fingerprint
from reda.references.catalog import Index


def _only(item, fields):
    return {k: item[k] for k in fields if k in item}


def build(project, module, model, proofs):
    """Project only the selected logical pins and the constraints used by netlist.generate."""
    fields = ('schema','name','snapshot','license','ports','nets','failures','undeclared','checks')
    part_fields = ('ref','mpn','value','kind','package','footprint_name','pins','pin_names')
    bom_fields = ('mpn','value','package','supplier_part')
    selected = _only(module, fields)
    selected.update(
        components={ref:_only(part,part_fields) for ref,part in module['components'].items()},
        bom={ref:_only(item,bom_fields) if item else None for ref,item in module['bom'].items()},
        rules=_only(module['rules'],('exclusive','parameters')), schematic=[], branches=[],
        records=[_only(r, ('status','sha256','snapshot','evidence')) for r in module['records']])
    chips = {check.get('model') for check in module['checks']}
    source = dict(snapshot=module['snapshot'], rails=_only(model['rails'],module['nets']),
                  datasheets=_only(model['datasheets'],chips))
    package = dict(schema='reda.module-package.v1',project=project.name,source=module['source'],
                   original=module['id'],module=selected,model=source,proofs=proofs)
    require(len(encode(package).encode()) <= 4*1024**2, '模块包超过 4 MiB，请缩小选区或核对验证报告')
    return package


def mount(package, key):
    require(isinstance(package,dict) and package.get('schema')=='reda.module-package.v1'
            and fingerprint(package)==key, '共享模块包已损坏或版本变化')
    origin = dict(kind='shared',package=key,project=package['project'],
                  source=package['source'],original=package['original'])
    item = dict(package['module'],source='shared:'+key,origin=origin,proofs=package['proofs'])
    return dict(item,id=fingerprint(item))


def replay(project, module):
    key = module['source'].removeprefix('shared:')
    package = Index(project).get('module_package',key)
    require(mount(package,key)['id']==module['id'], '导入模块与本地固定版本不一致')
    return package['model']

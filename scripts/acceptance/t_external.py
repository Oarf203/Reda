"""Opt-in LCEDA acceptance on public fixtures only. Never open a source in the editor."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from reda.caba import evaluate
from reda.checks import netlist
from reda.core.jsonio import load_json, store
from reda.hardware_ir import read, service
from reda.integrations import lceda
from reda.ops import driver, workspace
from reda.ops.parse_eprj3 import read_pcb
from reda.pcb import copper
from reda.pcb.service import load, saved_drc
from reda.pipeline import stages
from reda.schematic import workflow

ROOT = Path(__file__).resolve().parents[2]
INV = ROOT/'projects/INV48-CN'
R3 = ROOT/'projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3'
R10 = INV/'R10/route-06/G-e166b84aefe64698/G-e166b84aefe64698.eprj3'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def documents(folder):
    return {p.relative_to(folder).as_posix():driver.sha(p) for p in folder.rglob('*') if p.is_file()}


def layout_data(folder, model):
    """Check the component / pad map and active routing independently of fill records."""
    records = []
    def collect(header, body, _line):
        if header['type'] in ('LINE','VIA','ARC','POLY','POUR','PAD','FILL','HOLE','SLOT'):
            records.append((header['type'], header['id'], json.dumps(body, sort_keys=True)))
    pcb = read_pcb(folder/model['pcb'], collect=collect)
    return pcb, sorted(records)


def repour(project, source, model):
    require(model['pcb_id']=='ff19d2ccb0bd1b45' and len(model['components'])==35,
            'Not the R3 fixture')
    folder = project/'candidates/repour'/R3.stem
    folder.parent.mkdir(parents=True)
    path = workspace.copy_for_view(project, source, folder)
    name = path.relative_to(project).as_posix()
    require(read(project,name)['files']==model['files'], 'Staged copy differs')
    baseline = layout_data(folder, model)
    args = dict(uuid=model['pcb_id'], refs=sorted(model['components']))
    with lceda.headless(driver.call, path) as sid:
        reply = driver.call('invoke','--session',sid,'--code-file',Path(__file__).with_name('t_repour.js'),
                            '--args',json.dumps(args),'--timeout','90000',timeout=105)
    require(reply==dict(uuid=model['pcb_id'],rebuilt=2,saved=True), 'Missing repour confirmation')
    store(project/'repour.json',reply)
    after = read(project,name)
    require(after['pcb_id']==model['pcb_id'] and after['nets']==model['nets']
            and layout_data(folder,after)==baseline, 'Non-fill geometry or netlist changed')
    require(read(project,source)['files']==model['files'], 'Imported original changed')
    return name,after


def verify(project, name, model, label, expected, previous=None):
    params = dict(source=name,snapshot=model['snapshot'])
    checks = service.execute(project,'engineering_native',params)['checks']
    drc = checks['drc']
    raw = load_json(project/drc['file'])
    actual = json.loads(raw['schematic']['netlist'].lstrip('\ufeff'))
    comparison = netlist.compare(actual,expected)
    bound = evaluate(dict(mode='project',board=dict(params,drc=drc['file'])),project=project)
    require(bound['native_drc']==drc['status'] and not bound['authorized']
            and bound['production']=='BLOCKED','Invalid release gate')
    geometry = load(project,name,model['snapshot'],{})[1]
    fills = [[net,layer,round(shape.area,3)] for net,layer,shape in geometry.fills]
    review = copper.evaluate(dict(params,before=previous) if previous else params,project=project)
    dfm = service.execute(project,'pcb_dfm',dict(params,options={'copper_oz':1}))
    store(project/(label+'-copper.json'),review)
    store(project/(label+'-dfm.json'),dfm)
    result = dict(params, pcb_sha256=raw['pcb_sha256'], document=raw['document'], drc=drc,
                  independent=comparison, erc=checks['erc'], gate=bound['production'], fills_mil2=fills,
                  copper=dict(status=review['status'],counts=review.get('counts'),
                              visible_missing=dict(Counter(r['code'] for r in review['unknown']))),
                  dfm={k:dfm[k] for k in ('status','fail','warn','checked')})
    store(project/(label+'.json'),result)
    print(label,'DRC',drc['status'],drc['count'],'pins',comparison['actual_pins'],
          'ERC',checks['erc']['status'],checks['erc']['count'],'DFM',dfm['status'],
          'copper',review['status'],review.get('counts'),'fills',fills,flush=True)
    require(comparison['status']=='pass' and checks['netlist']['status']=='PASS'
            and drc['status']=='PASS' and drc['count']==0,
            'Review native checks: '+label)
    require(review['status']!='BLOCKED' and review['pcb_sha256']==raw['pcb_sha256'],'Cannot read copper')
    if previous:
        require({(n,k) for n,k,a in fills if a>0}=={('GND',1),('GND',2)}
                and review['recheck']=='full','Incomplete copper readback')
    # ERC warnings and missing process evidence must not mask the result of an
    # independent repour experiment. Collect both versions, then fail closed.
    return [label+':'+k+'='+v for k,v in (('ERC',checks['erc']['status']),
            ('DFM',dfm['status']),('copper',review['status'])) if v!='PASS']


def board(project, fixture):
    stamps = documents(fixture.parent)
    stages.init(project)
    try:
        name = workspace.adopt(project,fixture)['manifest']
        model = read(project,name)
        if fixture==R3:
            intent = load_json(R3.parent.parent/'checks/offline/intent.json')
            require(len(intent)==104,'Invalid R3 reference')
            before = dict(source=name,snapshot=model['snapshot'])
            issues = verify(project,name,model,'original',intent)
            candidate,updated = repour(project,name,model)
            if updated['snapshot']!=model['snapshot']:
                old = load_json(project/'original.json')['drc']['file']
                try:
                    saved_drc(project,old,updated,{})
                except ValueError as exc:
                    require('版本不符' in str(exc),str(exc))
                    print('Stale DRC rejected',flush=True)
                else:
                    raise ValueError('Reused original DRC after repour')
            issues += verify(project,candidate,updated,'rebuilt',intent,before)
        else:
            issues = verify(project,name,model,'route-06',load_json(INV/'engineering-intent.json'))
        if issues:
            raise SystemExit('BOARD NOT ACCEPTED: '+', '.join(issues))
    finally:
        require(documents(fixture.parent)==stamps,'Source fixture changed')


def junction(project):
    """Fold the two public dividers onto one sheet without changing a pin."""
    example = ROOT/'examples/native-divider'
    design = load_json(example/'design.json')
    parts = design['modules']['divider']['parts']
    # Both instances use the same port names. Keep their independent intent as-is.
    flat = {ref:parts[local] for block in design['instances'].values() for local,ref in block['refs'].items()}
    coords = {'R1':(200,1000),'R2':(400,900),'R3':(200,800),'R4':(400,700)}
    hints = dict(symbols={ref:dict(locked=True,x=x,y=y) for ref,(x,y) in coords.items()},
                 nets={'MID':dict(kind='signal')})
    stages.init(project,stages.IDS[:4])
    store(project/'design.json',dict(offers=design['offers'],parts=flat,schematic=hints))
    shutil.copyfile(example/'intent.json',project/'intent.json')
    result = workflow.build(project)
    print(result,flush=True)
    require(result['status']=='pass','Junction candidate not verified')
    checked = workflow.inspect(project)
    report = load_json((project/checked['manifest']).parent/'report.json')
    page, = report['drawing']['readback']
    print(page,flush=True)
    require(page['junctions']>=2 and page['islands']['MID']==1 and page['pins']==8
            and page['positions']=={k:list(v) for k,v in coords.items()}
            and checked['release']=='BLOCKED','Missing physical MID branch or locked placement')


def redraw(project):
    stages.init(project,stages.IDS[:4])
    inputs = workflow.load_inputs(INV)
    for name in inputs[2]:
        shutil.copyfile(INV/name, project/name)
    require(workflow.load_inputs(project)==inputs,'Input copy differs')
    result = workflow.build(project)
    print(result,flush=True)
    require(workflow.load_inputs(INV)==inputs and result['status']=='pass','Drawing not verified')
    check = workflow.inspect(project)
    require((check['parts'],check['pins'],check['pads'],check['release'])==(75,255,285,'BLOCKED'),
            'Unexpected independent audit')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=('r3','route-06','redraw','junction'))
    case = parser.parse_args().case
    root = Path(tempfile.mkdtemp(prefix='reda-accept-')).resolve()
    os.environ.update(REDA_CONFIG_HOME=str(root/'config'),REDA_PROJECTS=str(root/'projects'),
                      REDA_REFERENCE_ROOTS='')
    project = root/'projects'/case
    print('Evidence:', project,flush=True)
    start = time.monotonic()
    try:
        if case=='redraw':
            redraw(project)
        elif case=='junction':
            junction(project)
        else:
            board(project, R3 if case=='r3' else R10)
    finally:
        print('elapsed_s',round(time.monotonic()-start,2))


if __name__=='__main__':
    main()

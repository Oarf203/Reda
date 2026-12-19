"""O-02/O-03. Only open fresh Reda-owned workspaces. No model-provided JS or session IDs."""
from contextlib import contextmanager
from pathlib import Path
import json
import tempfile
from reda.core import security
from reda.core.jsonio import store, load_json
from reda.integrations import lceda
from reda.ops import driver
from reda.ops.schematic_generation import Document, ident


def seed(folder, count=1):
    """Minimal empty documents. All device, wire and PCB changes go through LCEDA."""
    board, sch, pcb = ident(), ident(), ident()
    sheets={}
    for index in range(count):
        name='P5' if not index else f'P5_{index+1}'
        uid=ident()
        doc=Document()
        doc.begin('SCH_PAGE',uid,dict(title=name,schematic=sch,source='',zIndex=index+1))
        path=folder/'sch'/'Schematic1'/f'{name}.esch2'
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
        common=dict(source='',version=str(doc.now),updateTime=doc.now)
        sheets[uid]=dict(uuid=uid,title=name,schematic_uuid=sch,zIndex=index+1,**common)
    doc=Document()
    doc.begin('SCH',sch,dict(title='Schematic1',source='',board=board,zIndex=None))
    (folder/'sch/Schematic1/Schematic1.ecfg').write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
    doc=Document()
    doc.begin('PCB',pcb,dict(title='PCB1',parent='',source='',board=board,zIndex=None))
    (folder/'pcb').mkdir()
    (folder/'pcb/PCB1.epcb2').write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
    profile=dict(boards={board:dict(uuid=board,title='Board1',zIndex=1)},
        schematics={sch:dict(uuid=sch,name='Schematic1',board=board,**common)},sheets=sheets,
        pcbs={pcb:dict(uuid=pcb,title='PCB1',board=board,parent_uuid='',**common)},
        panels={},blockSymbols={},simSchematics={},simulations={})
    default=next(iter(sheets))
    config=dict(defaultSheet=default,settings={'UNIVERSAL':dict(dataType='UNIVERSAL',
                data=dict(netLabelCrossPageConnection=True,defaultNetName=True))})
    path=folder/(folder.name+'.eprj3')
    store(path,dict(name=folder.name,archive=False,cbb_project=0,ticket=1,g_ticket=1,boards=[],
                    block_symbol_attrs_groups={},branch_uuid='',pcb_count=0,format='folder',
                    default_sheet=default,profile=profile,config=config))
    return path


@contextmanager
def editor(path, visible=False):
    security.checkpoint()
    profile=load_json(path)['profile']
    opts=['--headless','false'] if visible else ['--headless']
    sid=lceda.verify_open(driver.call('open',*opts,'--path',path,timeout=75),path)
    try:
        def invoke(action, page=0, **params):
            security.checkpoint()
            uid=next(k for k,v in profile['sheets'].items() if v['title']==('P5' if not page else f'P5_{page+1}'))
            args=dict(action=action,page=uid,pcb=next(iter(profile['pcbs'])),live=visible,**params)
            raw=json.dumps(args,separators=(',',':'))
            if len(raw)>14500:
                raise ValueError('单批操作过大，请缩小图页规模')
            try:
                out=driver.call('invoke','--session',sid,'--code-file',Path(__file__).with_name('native.js'),
                                '--args',raw,'--timeout',90000,timeout=105)
            except ValueError as exc:
                raise ValueError(f'{action} / page {page+1}: {exc}') from exc
            if not isinstance(out,dict) or out.get('error'):
                raise ValueError(f'{action}: {str(out)[:480]}')
            return out
        yield invoke
    finally:
        lceda.close(driver.call,sid)


def lookup(query):
    if not isinstance(query,str) or not 1<=len(query.strip())<=80:
        raise ValueError('输入料号或器件关键词')
    with tempfile.TemporaryDirectory(prefix='Reda-G-') as tmp:
        with editor(seed(Path(tmp).resolve())) as invoke:
            return invoke('lookup',query=query.strip())

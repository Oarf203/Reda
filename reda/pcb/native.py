"""Run native DRC in a dedicated headless session and persist H6-compatible evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from reda.checks import drc
from reda.core import security
from reda.core.digest import fingerprint
from reda.core.jsonio import store,load_json
from reda.core.locks import writer
from reda.hardware_ir import inventory,read
from reda.hardware_ir.edit import require
from reda.ops import driver,workspace,evidence


def check(project,source,snapshot,*,joint=False):
    require(isinstance(source,str) and Path(source).parts and Path(source).parts[0] in ('engineering','candidates'),
            '原生复核仅支持导入版和候选工程')
    ir=read(project,source)
    require(ir['snapshot']==snapshot and ir['pcb'],'原生复核工程版本已变化')
    root=(project/source).parent
    with TemporaryDirectory(prefix='reda-check-pcb-') as tmp:
        folder=Path(tmp).resolve()/Path(source).stem
        path=workspace.copy_for_view(project,source,folder)
        files=inventory(folder)
        require(files.get(ir['pcb'])==ir['files'][ir['pcb']] and all(
            ir['files'].get(k)==v for k,v in files.items()),'临时副本摘要不符')
        uuid=evidence.parse(folder/ir['pcb']).get('pcb_id')
        require(uuid,'PCB 文档缺少标识')
        security.checkpoint()
        opened=driver.call('open','--headless','--path',path)
        require(isinstance(opened,dict) and opened.get('sessionId') and opened.get('path')
                and Path(opened['path']).resolve()==path,'无法核实原生会话归属')
        sid=opened['sessionId']
        try:
            security.checkpoint()
            args=dict(uuid=uuid,count=len(ir['components']))
            if joint:args['pages']=[p['page'] for p in ir['pages']]
            timeout=220 if joint else 90
            reply=driver.call('invoke','--session',sid,'--code-file',Path(__file__).with_name('native.js'),
                              '--args',json.dumps(args),'--timeout',str(timeout*1000),timeout=timeout+10)
            require(isinstance(reply,dict) and reply.get('uuid')==uuid and isinstance(reply.get('report'),dict),
                    '立创未返回指定 PCB 的 DRC 结果')
        finally:
            driver.call('session','close','--session',sid,'--destroy')
        require(inventory(folder)==files,'原生检查期间临时工程发生修改')
        data=dict(reply['report'],snapshot=snapshot,pcb_sha256=files[ir['pcb']],document=uuid)
        if joint and args['pages']:
            sheet=reply.get('schematic')
            require(isinstance(sheet,dict) and sheet.get('pages')==args['pages'] and
                    isinstance(sheet.get('erc'),list) and isinstance(sheet.get('netlist'),str),'缺少原生原理图证据')
            data.update(schematic=sheet)
        scratch=Path(tmp)/'drc.json'
        store(scratch,data)
        result=drc.check(scratch)
        with writer(project):
            require(inventory(root)==ir['files'],'原生检查期间来源工程发生变化')
            output=security.safe_path(project,'pcb-reports')
            require(output==project/'pcb-reports','报告目录含链接')
            output.mkdir(exist_ok=True)
            target=output/(fingerprint(data)+'.json')
            require(target.resolve()==target,'报告路径含链接')
            security.checkpoint()
            if not target.exists():store(target,data)
            require(load_json(target)==data,'报告回读不一致')
    return dict(status=result['status'].upper(),count=result['totalCount'],violations=result['violations'][:30],
                file=target.relative_to(project).as_posix(),snapshot=snapshot,authorized=False,
                scope='立创 PCB DRC，未验证时序、功能及可制造性')

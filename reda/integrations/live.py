"""AB: opt-in, observation-only bridge. No model endpoint, raw scripts, or editor writes."""
import hmac
import os
from pathlib import Path
import re
import time

from reda.core import security
from reda.core.digest import fingerprint
from reda.core.jsonio import parse_json
from reda.integrations.gateway import Gateway, GatewayError
from reda.integrations.gateway_data import library_args, normalize
from reda.integrations.gateway_view import CONFIRM_VIEW_ACTIONS, image_result, view_args
from reda.understanding.governance import Review


_TOOLS = {
    'pcb': ('eda_pcb', dict(action='get_snapshot')),
    'stackup': ('eda_pcb', dict(action='get_stackup')),
    'schematic': ('eda_schematic', dict(action='get_snapshot',includePins=True)),
    'drc': ('eda_check', dict(action='run_drc',target='pcb',includeGroups=False)),
    'erc': ('eda_check', dict(action='run_drc',target='schematic')),
    'netlist': ('eda_check', dict(action='get_netlist',format='Protel2')),
    'unrouted': ('eda_check', dict(action='get_unrouted')),
}
_SEARCH = {'devices','footprints','models3d'}
_DOC = dict(pcb='pcb',stackup='pcb',unrouted='pcb',drc='pcb',crosscheck='pcb',preview3d='pcb',
            erc='sch',schematic='sch',netlist='sch',render='sch')
_LEGACY_LIMIT = {'drc','erc','stackup','unrouted','render','preview3d'}
_STALE = '实时连接已失效：请核对当前工程和图页并重新授权'
_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
_DURATION = 600


def _require(value, why='实时 EDA 参数无效'):
    if not value:
        raise ValueError(why)


def _request(root, raw):
    _require(type(raw) is str and len(raw) <= 4096)
    req = parse_json(raw)
    _require(type(req) is dict and type(req.get('action')) is str
             and type(req.get('port')) is int and 49800 <= req['port'] <= 49809)
    action = req['action']
    fields = {'action','port','binding'}
    directory = root
    if action == 'connect':
        fields = {'action','port','consent'}
        _require(req.get('consent') is True)
    elif action in _SEARCH:
        fields.add('query')
        library_args(action,req.get('query'))
    elif action in CONFIRM_VIEW_ACTIONS:
        fields.add('viewConsent')
        _require(req.get('viewConsent') is True)
        if 'region' in req:
            fields.add('region')
            rect = req['region']
            _require(action == 'screenshot' and type(rect) is list and len(rect)==4
                     and all(type(n) in (int,float) and 0 <= n <= 100 for n in rect)
                     and rect[2] and rect[3] and rect[0]+rect[2]<=100 and rect[1]+rect[3]<=100)
    elif action == 'crosscheck':
        fields.update(('project','source','snapshot'))
        project, source = req.get('project'), req.get('source')
        _require(type(project) is str and project and project not in ('.','..')
                 and not re.search(r'[:\\/\x00-\x1f]',project) and not project.startswith('.'))
        directory = root/project
        _require(directory.resolve()==directory and directory.parent==root
                 and (directory/'.pipeline').resolve()==directory/'.pipeline'
                 and (directory/'.pipeline/P0.json').is_file()
                 and not (directory/'.pipeline/archived.json').exists())
        _require(type(source) is str and not re.search(r'[:\\\x00-\x1f]',source)
                 and source.startswith(('engineering/','candidates/'))
                 and all(part not in ('','.','..') for part in source.split('/'))
                 and Path(source).suffix.lower() in ('.eprj3','.epcb2')
                 and type(req.get('snapshot')) is str and re.fullmatch('[0-9a-f]{64}',req['snapshot']))
    else:
        _require(action in _TOOLS)
    _require(req.keys()==fields)
    return directory, req


def _call(client, name, args):
    security.checkpoint()
    result = client.call(name,args)
    security.checkpoint()
    return result


def _identity(client):
    # 2.0.1 strips project/document from eda_context. Never guess from a name or first tab.
    context = _call(client,'eda_context',{})
    runtime, eda = context['runtime'], context['eda']
    version = eda['version']
    _require(runtime in ('desktop','browser') and type(version) is str and
             re.fullmatch(r'[vV]?\d{1,3}(?:\.\d{1,6}){1,3}(?:[-+][\w.-]{1,24})?',version))
    caps = eda['capabilities']
    _require(type(caps) is dict and caps.get('systemApi') is (runtime=='desktop')
             and type(caps.get('saveFile')) is bool)
    status = _call(client,'eda_project',{'action':'get_status'})
    _require(status.get('ok') is True and status.get('action')=='get_status'
             and type(status.get('documents')) is list and type(status.get('project')) is dict,
             _STALE)
    active = [d for d in status['documents'] if d.get('active') is True]
    _require(len(active)==1 and active[0].get('type') in ('pcb','sch'), _STALE)
    doc = active[0]
    project, document = status['project']['uuid'], doc['uuid']
    _require(all(type(key) is str and _ID.fullmatch(key) for key in (project,document)), _STALE)
    tab = doc.get('tabId')
    _require(tab is None or type(tab) in (str,int),_STALE)
    return dict(runtime=runtime,version=version,systemApi=caps['systemApi'],saveFile=caps['saveFile'],
                project=project,uuid=document,tab=tab,document=doc['type'])


def _signature(port, epoch, stamp, digest):
    token = os.environ.get('REDA_GATEWAY_TOKEN','')
    _require(token, '请先设置 REDA_GATEWAY_TOKEN')
    message = f'reda:live:v1:{port}:{epoch}:{stamp}:{digest}'
    return hmac.digest(token.encode(),message.encode(),'sha256').hex()


def _binding(port, epoch, identity):
    stamp = int(time.time())
    digest = fingerprint(identity)
    return f'{stamp}.{digest}.' + _signature(port,epoch,stamp,digest)


def _verify(req, epoch):
    key = req['binding']
    _require(type(key) is str and re.fullmatch(r'\d{1,12}\.[0-9a-f]{64}\.[0-9a-f]{64}',key),_STALE)
    stamp,digest,signature = key.split('.')
    _require(0 <= time.time()-int(stamp) < _DURATION and
             hmac.compare_digest(signature,_signature(req['port'],epoch,stamp,digest)),_STALE)
    return digest


def _observe(client, identity, req):
    action = req['action']
    _require(_DOC.get(action,identity['document'])==identity['document'],_STALE)
    if (identity['runtime']=='browser' and int(identity['version'].lstrip('vV').split('.')[0])<4
            and action in _LEGACY_LIMIT):
        return dict(complete=False,issues=['当前浏览器版本不支持此观察，请使用桌面原生复核'],
                    summary={},items=[])
    if action in CONFIRM_VIEW_ACTIONS:
        data = _call(client,'eda_view',view_args(action))
        if data.get('dialog') or data.get('saved'):
            return dict(complete=False,issues=['编辑器使用保存对话框，Reda 未读取任何文件'],
                        summary={},items=[])
        result = image_result(action,data,req.get('region'))
        if data.get('warnings'):
            result['issues'].append('编辑器返回视图提示，需人工核实图页和模型完整性')
            result['complete'] = False
        return result
    if action in _SEARCH:
        return normalize(action,_call(client,'eda_library',library_args(action,req['query'])))
    kind = 'pcb' if action=='crosscheck' else action
    tool, args = _TOOLS[kind]
    data = _call(client,tool,dict(args))
    if kind=='pcb':
        _require((data.get('activeDocument') or {}).get('uuid')==identity['uuid'],_STALE)
    return normalize(kind,data)


def _govern(action, identity, result, binding):
    """Project just this observation into CABA. A matching projection is never release proof."""
    summary = result['summary']
    discrepancy = bool(summary.get('fileDifferences') or summary.get('cliDifferences')
                       or summary.get('errorCount') or summary.get('unroutedCount'))
    subject = '实时 EDA · '+action
    source = dict(id='live',identity=fingerprint(identity),action=action,content=fingerprint(result))
    review = Review([source])
    next_action = 'compare_design_sources'
    suggestion = '如需验收，请在同版工程的隔离副本执行原生检查。'
    if action in _SEARCH:
        next_action = 'retrieve_datasheet_figure'
        suggestion = '按完整料号核对原厂手册、封装尺寸和模型，库检索仅供选型。'
    elif action in CONFIRM_VIEW_ACTIONS:
        next_action = 'request_visual_review'
        suggestion = '请核实图页、模型和干涉；保存到本机的图像可手动交给「工程理解」。'
    elif action=='connect':
        suggestion = '已绑定活动图页，有效期 10 分钟。切换图页或工程后需重新连接。'
    elif action=='crosscheck':
        suggestion = '请先核实文档、未保存变更和版本差异。' if discrepancy else '仅核对布局投影，仍需独立网表、DRC 和机械复核。'
    elif action in ('drc','unrouted','erc','netlist'):
        next_action = 'verify_physical_connectivity' if action in ('drc','unrouted') else 'verify_pin_mapping'
        suggestion = ('需独立确认覆铜已重建，再从隔离副本读取完整 DRC 和未布通结果。'
                      if action in ('drc','unrouted') else '需同版完整网表与原生原理图检查，不以摘要代替引脚核对。')
    elif action=='pcb':
        suggestion = '核对未保存的变更和覆铜状态。快照只统计走线、过孔和铜区，不含完整几何。'
    review.add(subject,'gateway_observation',['live'],suggestion,
               status='refuted' if discrepancy else 'unknown',hard=discrepancy or not result['complete'],
               action=next_action)
    result.update(schema='reda.gateway.observation.v1',action=action,binding=binding,
                  channel=result.get('channel','Gateway MCP'),status='CONFLICT' if discrepancy else
                  'OBSERVED' if result['complete'] else 'UNVERIFIED',next=suggestion,
                  proof_level='gateway_observation',caba=review.finish(1),authorized=False,release=False)
    return result


def _run(directory, req, epoch):
    port, action = req['port'], req['action']
    digest = None if action=='connect' else _verify(req,epoch)
    client = Gateway(port)
    identity = _identity(client)
    if digest is None:
        binding = _binding(port,epoch,identity)
        summary = {k:identity[k] for k in ('runtime','version','document','systemApi','saveFile')}
        summary['identity'] = fingerprint(identity)[:12]
        result = dict(complete=True,issues=[],summary=summary,items=[])
    else:
        _require(digest==fingerprint(identity),_STALE)
        binding = req['binding']
        result = _observe(client,identity,req)
        if action=='crosscheck':
            from reda.integrations.gateway_compare import compare
            compare(directory,req,identity['uuid'],result)
            if result['summary'].get('cliCompared'):
                # The user could have edited the same tab while the copy was loading.
                latest = _observe(client,identity,req)
                rows = [{k:v for k,v in item.items() if k!='different'} for item in result['items']]
                _require(latest['complete'] and latest['items']==rows,_STALE)
        _require(_identity(client)==identity and _verify(req,epoch)==digest,_STALE)
    security.checkpoint()
    return _govern(action,identity,result,binding)


def run(root, raw):
    try:
        directory, req = _request(root,raw)
        with security.session(directory,'project') as epoch, security.guard(
                directory,'project','analysis','gateway:'+req['action'],req):
            return _run(directory,req,epoch)
    except (GatewayError,security.AccessDenied,security.ApprovalRequired):
        raise
    except (ArithmeticError,AttributeError,KeyError,TypeError,OSError,ValueError) as exc:
        stale = str(exc)==_STALE
    # Never return native paths, document titles, remote messages, or the rejected input.
    raise ValueError(_STALE if stale else '实时观察未完成，请核实授权、工程和版本')

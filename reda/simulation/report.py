"""Simulation runs, result files, version binding and stale checks."""
import json
import time
from pathlib import Path

from reda.core.digest import file_sha, sha as _sha
from reda.core.jsonio import json_snapshot, load_json, store
from reda.core.arguments import InvalidArguments, reject_if, require, invalid_if
from reda.core import security
from reda.integrations.ngspice import SimulationError
from reda.pipeline import catalog
from . import analyses, circuit, runner, whitelist

MAX_RESULT_FILES = 64


def dispatch(project, stage, action, params):
    """Only the four run operations are shared. The caller owns the permission check."""
    if action in ('sim_plan', 'sim_run'):
        handler = plan if action == 'sim_plan' else execute
        return handler(project, stage, params)
    run_id = params.get('run_id')
    if action == 'sim_status':
        return check(project, stage, run_id) if run_id else list_runs(project, stage)
    invalid_if(action != 'sim_read', '未注册的仿真操作')
    invalid_if(not run_id, '缺少仿真记录编号')
    return read(project, stage, run_id, params.get('file', 'result.json'))


def _stage(project, stage):
    reject_if(stage != 'project' and stage not in catalog.ids(project), '工序不存在')
    return stage


def _load_request(project, request):
    inputs = {}
    if isinstance(request, str):
        request = dict(file=request)
    require(isinstance(request, dict), '需要仿真请求对象')
    if 'file' in request:
        relative = request['file']
        require(isinstance(relative, str) and relative, '需要仿真配置文件路径')
        path = security.safe_path(project, relative)
        reject_if(path.suffix.lower() != '.json' or not path.is_file(), '仿真配置文件必须是项目内 JSON 文件')
        data, digest = json_snapshot(path)
        require(isinstance(data, dict), '仿真配置文件格式无效')
        request = data | {k: v for k, v in request.items() if k != 'file'}
        inputs[path.relative_to(project.resolve()).as_posix()] = digest
    return request, inputs


def _plan(project, request):
    request, inputs = _load_request(project, request)
    built = circuit.build(project, request)
    body = built['netlist']
    summary = whitelist.validate(body)
    spec = analyses.normalize(request.get('analysis') or {'kind': 'op'})
    deck = analyses.apply(body, spec)
    inputs.update(built['inputs'])
    return dict(request=request, body=body, deck=deck, analysis=spec, models=built['models'],
                model_texts=built.get('model_texts', {}), inputs=inputs, summary=summary)


def plan(project, stage, request):
    project = Path(project).resolve()
    scope = _stage(project, stage)
    data = _plan(project, request)
    return dict(status='PLANNED', stage=scope, analysis=data['analysis'],
                netlist_sha256=_sha(data['deck'].encode('utf-8')),
                models=data['models'], inputs=data['inputs'], summary=data['summary'],
                warnings=[], netlist=data['body'])


def execute(project, stage, request, *, ngspice=None, timeout=None):
    project = Path(project).resolve()
    scope = _stage(project, stage)
    data = _plan(project, request)
    spec = data['analysis']
    limit = timeout if timeout is not None else spec.get('timeout', 120)
    deck_sha = _sha(data['deck'].encode('utf-8'))
    run_id = time.strftime('%Y%m%d-%H%M%S') + '-' + deck_sha[:8]
    base = project/'simulation'/scope
    folder = base/run_id
    suffix = 1
    while folder.exists():
        suffix += 1
        folder = base/f'{run_id}-{suffix}'
    folder.mkdir(parents=True)
    (folder/'models').mkdir()
    store(folder/'request.json', data['request'])
    (folder/'netlist.cir').write_text(data['deck'], encoding='utf-8', newline='\n')
    for name, text in data['model_texts'].items():
        (folder/'models'/(name + '.lib')).write_text(text, encoding='utf-8', newline='\n')
    engine = runner.version(ngspice)
    try:
        run = runner.run_in_dir(ngspice or None, folder, deck='netlist.cir', timeout=limit)
    except SimulationError as exc:
        run = dict(status='UNVERIFIED', reason=str(exc), log='', returncode=None, elapsed_ms=0,
                   output_files=[], warnings=[])
    log = run.get('log', '')
    parsed = analyses.parse_log(log)
    measures = parsed['measures']
    wave = None
    wave_path = folder/'wave.txt'
    if wave_path.is_file():
        wave = analyses.parse_wave(wave_path.read_text('utf-8', 'replace'))
    status = run['status']
    reason = run.get('reason')
    if status == 'MEASURED' and parsed['errors']:
        status, reason = 'UNVERIFIED', parsed['errors'][0][:300]
    result = dict(run_id=folder.name, stage=scope, status=status, reason=reason,
                  analysis=spec, engine=engine or run.get('engine'),
                  netlist_sha256=deck_sha, body_sha256=_sha(data['body'].encode('utf-8')),
                  models=data['models'], inputs=data['inputs'],
                  metrics=dict(measures=measures, waveform=wave),
                  warnings=parsed['errors'][:20], elapsed_ms=run.get('elapsed_ms'),
                  returncode=run.get('returncode'), created_at=int(time.time()),
                  dir=f'simulation/{scope}/{folder.name}',
                  files=sorted(p.name for p in folder.iterdir() if p.is_file()),
                  note='模型计算结果，不代表整板验收，也不替代实物首测')
    store(folder/'result.json', result)
    (folder/'run.log').write_text(log, encoding='utf-8')
    return result


def _read_result(folder):
    path = folder/'result.json'
    if not path.is_file():
        return None
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _run_folder(project, stage, run_id):
    scope = _stage(project, stage)
    reject_if(not isinstance(run_id, str) or '/' in run_id or '\\' in run_id or '..' in run_id, '仿真记录编号无效')
    return project/'simulation'/scope/run_id


def check(project, stage, run_id):
    project = Path(project).resolve()
    folder = _run_folder(project, stage, run_id)
    result = _read_result(folder)
    reject_if(result is None, '未找到仿真记录')
    stale = []
    for relative, digest in (result.get('inputs') or {}).items():
        try:
            path = security.safe_path(project, relative)
            current = file_sha(path)
        except (OSError, ValueError):
            current = None
        if current != digest:
            stale.append(relative)
    deck_path = folder/'netlist.cir'
    if not deck_path.is_file() or file_sha(deck_path) != result.get('netlist_sha256'):
        stale.append('netlist.cir')
    return dict(result, stale=bool(stale), stale_files=stale)


def list_runs(project, stage='project'):
    project = Path(project).resolve()
    scope = _stage(project, stage)
    base = project/'simulation'/scope
    if not base.is_dir():
        return []
    result = []
    for folder in sorted(base.iterdir(), reverse=True)[:MAX_RESULT_FILES]:
        if not folder.is_dir():
            continue
        data = _read_result(folder)
        if not data:
            continue
        try:
            checked = check(project, scope, folder.name)
            stale, stale_files = checked['stale'], checked['stale_files']
        except (OSError, ValueError):
            stale, stale_files = True, ['result.json']
        result.append(dict(run_id=data.get('run_id', folder.name), stage=scope,
                           status='STALE' if stale else data.get('status'),
                           stale=stale, stale_files=stale_files,
                           analysis=(data.get('analysis') or {}).get('kind'),
                           created_at=data.get('created_at'), dir=data.get('dir'),
                           reason=data.get('reason')))
    return result


def read(project, stage, run_id, file='result.json'):
    project = Path(project).resolve()
    folder = _run_folder(project, stage, run_id)
    require(folder.is_dir(), '未找到仿真记录')
    if file not in ('result.json', 'request.json', 'netlist.cir', 'run.log', 'wave.txt', 'models'):
        raise ValueError('仅可读取仿真结果、请求、网表、日志和波形')
    if file == 'models':
        model_dir = folder/'models'
        return dict(files=sorted(p.name for p in model_dir.iterdir()) if model_dir.is_dir() else [])
    path = folder/file
    require(path.is_file(), '仿真文件不存在')
    data = path.read_bytes()
    limit = 200_000 if file in ('result.json', 'request.json', 'netlist.cir') else 32_000
    text = data[:limit].decode('utf-8', 'replace')
    if file == 'result.json':
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        return dict(file=file, result=value, checked=check(project, stage, run_id))
    return dict(file=file, text=text, truncated=len(data) > limit, bytes=len(data))


evidence = check

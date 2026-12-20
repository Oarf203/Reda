"""Simulation runs, result files, version binding and stale checks."""
import hashlib
import json
import time
from pathlib import Path

from reda.core.jsonio import load_json, store
from reda.core import security
from reda.integrations.ngspice import SimulationError
from reda.pipeline import catalog
from . import analyses, circuit, runner, whitelist

MAX_RESULT_FILES = 64


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _stage(project, stage):
    if stage == 'project':
        return 'project'
    if stage not in catalog.ids(project):
        raise ValueError('工序不存在')
    return stage


def _load_request(project, request):
    inputs = {}
    if isinstance(request, str):
        request = dict(file=request)
    if not isinstance(request, dict):
        raise ValueError('需要仿真请求对象')
    if 'file' in request:
        relative = request['file']
        if not isinstance(relative, str) or not relative:
            raise ValueError('需要仿真配置文件路径')
        path = security.safe_path(project, relative)
        if path.suffix.lower() != '.json' or not path.is_file():
            raise ValueError('仿真配置文件必须是项目内 JSON 文件')
        data = load_json(path)
        if not isinstance(data, dict):
            raise ValueError('仿真配置文件格式无效')
        merged = dict(data)
        for key, value in request.items():
            if key != 'file':
                merged[key] = value
        inputs[path.relative_to(project.resolve()).as_posix()] = _sha(path.read_bytes())
        request = merged
    return request, inputs


def _plan(project, stage, request, extra_inputs):
    built = circuit.build(project, request)
    body = built['netlist']
    summary = whitelist.validate(body)
    spec = analyses.normalize(request.get('analysis') or {'kind': 'op'})
    deck = analyses.apply(body, spec)
    inputs = dict(extra_inputs)
    inputs.update(built['inputs'])
    return dict(request=request, body=body, deck=deck, analysis=spec, models=built['models'],
                model_texts=built.get('model_texts', {}), inputs=inputs, summary=summary)


def plan(project, stage, request):
    project = Path(project).resolve()
    scope = _stage(project, stage)
    request, extra = _load_request(project, request)
    data = _plan(project, scope, request, extra)
    return dict(status='PLANNED', stage=scope, analysis=data['analysis'],
                netlist_sha256=_sha(data['deck'].encode('utf-8')),
                models=data['models'], inputs=data['inputs'], summary=data['summary'],
                warnings=[], netlist=data['body'])


def execute(project, stage, request, *, ngspice=None, timeout=None):
    project = Path(project).resolve()
    scope = _stage(project, stage)
    request, extra = _load_request(project, request)
    data = _plan(project, scope, request, extra)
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
    store(folder/'request.json', request)
    (folder/'netlist.cir').write_text(data['deck'], encoding='utf-8', newline='\n')
    for name, text in data['model_texts'].items():
        (folder/'models'/(name + '.lib')).write_text(text, encoding='utf-8', newline='\n')
    engine = runner.version(ngspice)
    try:
        run = runner.run_in_dir(ngspice or _default_exe(), folder, deck='netlist.cir', timeout=limit)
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


def _default_exe():
    return None


def _read_result(folder):
    path = folder/'result.json'
    if not path.is_file():
        return None
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def check(project, stage, run_id):
    project = Path(project).resolve()
    scope = _stage(project, stage)
    if not isinstance(run_id, str) or '/' in run_id or '\\' in run_id or '..' in run_id:
        raise ValueError('仿真记录编号无效')
    folder = project/'simulation'/scope/run_id
    result = _read_result(folder)
    if result is None:
        raise ValueError('未找到仿真记录')
    stale = []
    for relative, digest in (result.get('inputs') or {}).items():
        try:
            path = security.safe_path(project, relative)
            current = _sha(path.read_bytes())
        except (OSError, ValueError):
            current = None
        if current != digest:
            stale.append(relative)
    deck_path = folder/'netlist.cir'
    if not deck_path.is_file() or _sha(deck_path.read_bytes()) != result.get('netlist_sha256'):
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
    scope = _stage(project, stage)
    if not isinstance(run_id, str) or '/' in run_id or '\\' in run_id or '..' in run_id:
        raise ValueError('仿真记录编号无效')
    folder = project/'simulation'/scope/run_id
    if not folder.is_dir():
        raise ValueError('未找到仿真记录')
    if file not in ('result.json', 'request.json', 'netlist.cir', 'run.log', 'wave.txt', 'models'):
        raise ValueError('仅可读取仿真结果、请求、网表、日志和波形')
    if file == 'models':
        model_dir = folder/'models'
        return dict(files=sorted(p.name for p in model_dir.iterdir()) if model_dir.is_dir() else [])
    path = folder/file
    if not path.is_file():
        raise ValueError('仿真文件不存在')
    data = path.read_bytes()
    limit = 200_000 if file in ('result.json', 'request.json', 'netlist.cir') else 32_000
    text = data[:limit].decode('utf-8', 'replace')
    if file == 'result.json':
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        return dict(file=file, result=value, checked=check(project, scope, run_id))
    return dict(file=file, text=text, truncated=len(data) > limit, bytes=len(data))


def evidence(project, stage, run_id):
    return check(project, stage, run_id)

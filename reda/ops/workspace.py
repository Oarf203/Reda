"""Import only EDA documents. Original files never become editing targets."""
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from reda.core import security
from reda.core.jsonio import load_json, store
from reda.core.locks import writer
from reda.ops import driver, parse_eprj3


def _root(project):
    project = Path(project).resolve()
    state = project / '.pipeline'
    if state.resolve() != state or not (state / 'P0.json').is_file():
        raise ValueError('请选择已初始化的项目')
    return project


def _checked(root, path):
    if security.safe_path(root, path) != path:
        raise ValueError('工程路径不允许链接')
    return path


def _copy_documents(src, folder):
    folder.mkdir()
    shutil.copyfile(src, folder / src.name)
    for sub in ('pcb', 'sch'):
        for file in _checked(src.parent, src.parent / sub).rglob('*'):
            if not file.is_file():
                continue
            if file.suffix.lower() not in ('.epcb2', '.esch2', '.ecfg') and not (
                    sub == 'pcb' and file.name.endswith('.topology.json')
                    and file.with_name(file.name.removesuffix('.topology.json')+'.epcb2').is_file()):
                continue
            _checked(src.parent, file)
            target = folder / file.relative_to(src.parent)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
            if file.name.endswith('.topology.json'):
                from reda.checks.datasheet import manual_file
                config = load_json(target)
                if not isinstance(config, dict) or not isinstance(config.get('manuals',[]),list):
                    raise ValueError('无效的手册配置')
                if len(config.get('manuals',[]))>64:
                    raise ValueError('手册配置超过 64 条')
                for review in config.get('manuals',[]):
                    pdf = _checked(src.parent,manual_file(file.parent,review))
                    local = target.parent/pdf.name
                    if not local.exists():
                        shutil.copyfile(pdf,local)
                    if driver.sha(local)!=review.get('sha256'):
                        raise ValueError(f'{pdf.name} 手册已变更，请重新复核')
    parse_eprj3.inspect_project(folder / src.name)


def adopt(project, source):
    project = _root(project)
    src = Path(source).resolve(strict=True)
    if src.suffix.lower() != '.eprj3' or not src.is_file() or src.stem in ('.', '..'):
        raise ValueError('请选择 .eprj3 文件')
    dest = _checked(project, project / 'engineering' / src.stem)
    _checked(project, dest / src.name)
    with writer(project), security.session(project, 'project'), TemporaryDirectory(dir=project / '.pipeline') as tmp:
        if dest.exists():
            raise ValueError('工程目录已存在，请使用不同的工程名')
        folder = Path(tmp) / src.stem
        _copy_documents(src, folder)
        security.checkpoint()
        dest.parent.mkdir(exist_ok=True)
        folder.rename(dest)
    return {'manifest': (dest / src.name).relative_to(project).as_posix()}


def _manifest(project, file):
    if file.parent.name.lower() != 'pcb':
        return None
    paths = list(file.parent.parent.glob('*.eprj3'))
    if len(paths) == 1 and _checked(project, paths[0]).is_file():
        return paths[0].relative_to(project).as_posix()
    return None


def _read_index(cache, file, digest):
    from reda.ops import evidence
    version = 'v6' if file.suffix.lower()=='.epcb2' else 'v5'
    cached = cache / f'{version}-{digest}{file.suffix.lower()}.json'
    if cached.resolve() != cached:
        raise ValueError('索引路径无效')
    if cached.is_file():
        try:
            return load_json(cached), True
        except (ValueError, PermissionError, FileNotFoundError):
            pass
    data = evidence.parse(file,inventory=True) if file.suffix.lower()=='.epcb2' else evidence.parse(file)
    if driver.sha(file) != digest:
        raise SnapshotChanged()
    try:
        store(cached, data)
    except PermissionError:
        # Windows can deny replacement while another index reader has the file open.
        # Only this derived cache is optional. Source reads and digest checks are mandatory.
        pass
    return data, False


def _documents(project, folder):
    sch = _checked(project, folder/'sch')
    return sorted(_checked(project, f) for f in sch.rglob('*')
                  if f.suffix.lower() in ('.esch2','.ecfg') and f.is_file())


def _sheets(project, folder, cache):
    pages, warnings, sources = [], [], {}
    configs = defaultdict(list)
    for path in _documents(project,folder):
        security.checkpoint()
        key = path.relative_to(project).as_posix()
        digest = driver.sha(path)
        sources[key] = digest
        try:
            data, hit = _read_index(cache,path,digest)
        except SnapshotChanged:
            raise
        except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError,RecursionError):
            warnings.append(f'{key} 无法解析，关联证据不完整')
            continue
        if path.suffix.lower()=='.ecfg':
            for uuid,board_id in data.items():
                configs[uuid].append((board_id,key,hit))
        else:
            pages.extend(dict(page,file=key,sha256=digest,cached=hit) for page in data)
    counts = Counter(p['page'] for p in pages)
    for page in pages:
        bindings = configs[page['schematic']]
        if counts[page['page']]!=1 or len(bindings)!=1 or not bindings[0][0]:
            warnings.append(f"{page['file']} 缺少唯一的页或板标识，未合并")
            continue
        board_id,config,hit = bindings[0]
        page.update(board_id=board_id,config=config,config_sha256=sources[config],cached=hit and page['cached'])
    return pages,warnings,sources


def _lookup(board, pages, links, query):
    from reda.checks.topology import board_topology
    def matches_part(part):
        return query and any(query == part.get(field,'').casefold()
                             for field in ('ref','mpn','supplier_part','footprint_name','package'))

    refs = {r['ref'] for r in links if matches_part(r['pcb']) or
            (r['status']=='matched' and matches_part(r['schematic']))}
    matches = [p for p in board['pads'] if query and (p['ref'] in refs or query in (
        p['net'].casefold(), f"{p['ref']}.{p['pin']}".casefold()))]
    refs.update(p['ref'] for p in matches)
    related = {p['net'] for p in matches if p['net']}
    placements = [dict(ref=r,**pos) for r,pos in board['components'].items() if r in refs]
    selected = [r for r in links if r['ref'] in refs or matches_part(r.get('schematic',{}))
                or (not query and r['status'] in ('conflict','ambiguous'))]
    summaries = []
    for page in pages:
        summary = {k:v for k,v in page.items() if k not in ('parts','nets')}
        summary['net_labels'] = sorted(set(page['nets']) & related)
        summaries.append(summary)
    return dict(topology=board_topology(board,query),
                link_counts=dict(Counter(r['status'] for r in links)),links=selected,link_count=len(selected),
                match_count=len(matches),matches=matches,placements=placements,
                related=sorted({p['ref'] for p in board['pads'] if p['net'] in related}),pages=summaries)


class UnknownBoard(ValueError):
    pass


class SnapshotChanged(ValueError):
    def __init__(self, detail=None):
        super().__init__(detail or '工程或共享输入发生变化，快照已失效。请重新查询，勿沿用本轮结论。')


def _board_files(project):
    from reda.core.paths import engineering_files
    return {f.relative_to(project).as_posix():f for f in engineering_files(project,'.epcb2')}


class EngineeringSnapshot:
    """One in-memory index per task; validate live sources at evidence boundaries."""
    def __init__(self, project):
        self.project = Path(project).resolve()
        self.files = None
        self.all_boards = False
        self.boards = {}
        self.groups = {}
        self.sources = {}
        self.dependencies = {}
        self.record_heads = {}
        self.selections = {}
        self.stale = False
        self.shared_issue = None

    def _load(self, key):
        from reda.ops.evidence import correlate
        project = self.project
        cache = project / '.pipeline/boards'
        if cache.resolve() != cache:
            raise ValueError('索引目录无效')
        cache.mkdir(exist_ok=True)
        file = _checked(project,self.files[key])
        digest = driver.sha(file)
        board, reused = _read_index(cache,file,digest)
        manifest = _manifest(project,file)
        sources = {key:digest}
        profile = _checked(project,file.with_suffix('.topology.json'))
        if profile.is_file():
            sources[profile.relative_to(project).as_posix()] = driver.sha(profile)
            try:
                from reda.checks.datasheet import resolve_profile
                def register(path, digest):
                    sources[_checked(project,path).relative_to(project).as_posix()] = digest
                board['topology_profile'] = resolve_profile(load_json(profile),profile.parent,register)
            except ValueError as exc:
                raise ValueError(f'{profile.name}: {exc}') from exc
        pages, warnings = [], []
        board_id = board.get('board_id')
        if manifest:
            folder = file.parent.parent
            if folder not in self.groups:
                self.groups[folder] = (driver.sha(project/manifest), _sheets(project,folder,cache))
            sources[manifest], (candidates,errors,hashes) = self.groups[folder]
            sources.update(hashes)
            warnings.extend(errors)
            pages = [p for p in candidates if board_id and p.get('board_id')==board_id]
        if not pages:
            warnings.append('无可确认的同板原理图，仅提供 PCB 证据')
        self.sources.update(sources)
        snapshot = hashlib.sha256(json.dumps(sources,sort_keys=True).encode()).hexdigest()
        info = dict(file=key,manifest=manifest,board_id=board_id,sha256=digest,
                    snapshot=snapshot,cached=reused,components=len(board['components']),
                    nets=len(board['nets']),pins=len(board['pads']),warnings=warnings,
                    inventory=board.get('inventory',{}))
        self.boards[key] = (info,board,pages,correlate(board,pages))

    def board_files(self):
        if self.files is None:
            self.files = _board_files(_root(self.project))
        return list(self.files)

    def pin_selection(self,stage,revision):
        if self.selections.setdefault(stage,revision)!=revision:
            self.stale = True

    def selection(self,stage):
        from reda.pipeline.board_selection import resolve
        files = self.board_files()
        if security.denied_actions(self.project,stage,{'read'},include_approval=True):
            return dict(status='manual',versions=[],reason='请指定板文件。')
        data = resolve(self.project,files,stage=stage)
        if data.get('current'):
            self.all_boards = True
            self.pin_selection(stage,data['revision'])
        return data

    def drawing(self, key):
        if key not in self.board_files():
            raise UnknownBoard('指定的板文件不在项目索引中')
        if key not in self.boards:
            self._load(key)
        return self.boards[key]

    def query(self, query='', board_file='', *, full=False, stage=None):
        if not isinstance(query,str) or not isinstance(board_file,str):
            raise ValueError('请输入有效的查询文本与板文件')
        if self.files is None:
            self.files = _board_files(_root(self.project))
        if board_file and board_file not in self.files:
            raise UnknownBoard('指定的板文件不在项目索引中')
        self.all_boards |= not board_file
        selection = None
        if not board_file and stage is not None and self.files:
            decision = self.selection(stage)
            if decision.get('current'):
                board_file = decision['current']
                selection = dict(status='verified',role=decision['role'],count=len(self.files))
            elif decision['status'] in ('stale','conflict') or (decision.get('versions') and len(self.files)==1):
                # Do not parse a candidate on behalf of an ambiguous request.
                return dict(boards=[dict(file=f) for f in self.files],select='query again with board_file',
                            selection=dict(status=decision['status'],reason=decision['reason']))
        results = []
        for key in ([board_file] if board_file else self.files):
            security.checkpoint()
            info,board,pages,links = self.drawing(key)
            result = _lookup(board,pages,links,query.strip().casefold())
            if not full:
                for field, limit in (('matches',50),('links',50),('placements',50),('related',60)):
                    result[field] = result[field][:limit]
            results.append(dict(info,**result))
        results.sort(key=lambda b: (not b['placements'],not b['file'].startswith('engineering/')))
        return dict(boards=results,selection=selection) if selection else dict(boards=results)

    def pin_input(self, key, digest):
        if self.sources.setdefault(key,digest) != digest:
            self.stale = True

    def pin_record(self, key, version):
        if self.record_heads.setdefault(key,version)!=version:
            self.stale = True

    def reject_shared(self, error):
        self.stale = True
        self.shared_issue = error
        raise SnapshotChanged(str(error)) from error

    @property
    def active(self):
        return (self.stale or self.all_boards or bool(self.boards or self.sources or self.record_heads or self.selections)
                or any(versions or pending for versions,pending in self.dependencies.values()))

    def _current(self):
        from reda.pipeline import shared
        project = _root(self.project)
        if self.all_boards and _board_files(project).keys()!=self.files.keys():
            return False
        if self.selections:
            from reda.pipeline.board_selection import resolve
            from reda.pipeline.progress import reviewed_states
            states = reviewed_states(project)
            for stage,revision in self.selections.items():
                if (security.denied_actions(project,stage,{'read'},include_approval=True)
                        or resolve(project,self.board_files(),states=states,stage=stage).get('revision')!=revision):
                    return False
        for key,(info,*_) in self.boards.items():
            profile = _checked(project,self.files[key].with_suffix('.topology.json'))
            if profile.is_file() != (profile.relative_to(project).as_posix() in self.sources):
                return False
            if _manifest(project,_checked(project,self.files[key])) != info['manifest']:
                return False
        for folder,(_,(_,_,hashes)) in self.groups.items():
            if set(_documents(project,folder)) != {project/k for k in hashes}:
                return False
        for key,digest in self.sources.items():
            if driver.sha(_checked(project,project/key)) != digest:
                return False
        try:
            shared.check_inputs(project,self.dependencies,self.record_heads)
        except shared.InputChanged as exc:
            self.reject_shared(exc)
        return True

    def validate(self):
        if not self.active:
            return
        security.checkpoint()
        try:
            if not self.stale and self._current():
                return
        except (OSError,ValueError):
            pass
        self.stale = True
        raise SnapshotChanged(str(self.shared_issue) if self.shared_issue else None)


def index(project, query='', board_file='', *, stage=None):
    snapshot = EngineeringSnapshot(project)
    result = snapshot.query(query,board_file,stage=stage)
    snapshot.validate()
    return result


def copy_for_view(project, manifest, folder):
    project = _root(project)
    src = _checked(project,project/manifest)
    if Path(manifest).parts[0] not in ('engineering','candidates') or src.suffix.lower()!='.eprj3':
        raise ValueError('原生联动仅支持已导入的工程或候选副本')
    _copy_documents(src,folder)
    return folder/src.name


def move(project, args, *, snapshot=None):
    project = _root(project)
    relative = Path(args['manifest'])
    if (relative.anchor or len(relative.parts) != 3 or relative.parts[0] != 'engineering'
            or '..' in relative.parts or relative.suffix.lower() != '.eprj3' or relative.parent.name != relative.stem):
        raise ValueError('仅可编辑已导入工程的副本')
    src = _checked(project, project / relative)
    if not src.is_file():
        raise ValueError('未找到导入的工程清单')
    for file in src.parent.rglob('*'):
        _checked(src.parent, file)
    parse_eprj3.inspect_project(src)
    dest = _checked(project, project / 'candidates' / uuid4().hex / src.stem)

    def publish(result):
        with TemporaryDirectory(dir=project / '.pipeline') as tmp:
            folder = Path(tmp) / src.stem
            _copy_documents(Path(result['project']), folder)
            changed, = (folder / 'pcb').glob('*.epcb2')
            if driver.sha(changed) != result['after_sha256']:
                raise ValueError('候选副本与读回结果不一致')
            security.checkpoint()
            if snapshot is not None:
                snapshot.validate()
            dest.parent.mkdir(parents=True)
            folder.rename(dest)
            if snapshot is not None and snapshot.files is not None:
                candidate = dest/'pcb'/changed.name
                snapshot.files[candidate.relative_to(project).as_posix()] = candidate
        return dict(status='pass', candidate=(dest / src.name).relative_to(project).as_posix(),
                    changes=result['changes'], before=result['before_sha256'], after=result['after_sha256'])

    return driver.move_copy(src, args['ref'], float(args['x']), float(args['y']), publish=publish)

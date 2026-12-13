"""Import only EDA documents. Original files never become editing targets."""
import shutil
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
            if file.suffix.lower() not in ('.epcb2', '.esch2', '.ecfg') or not file.is_file():
                continue
            _checked(src.parent, file)
            target = folder / file.relative_to(src.parent)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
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


def index(project, query=''):
    if not isinstance(query, str):
        raise ValueError('请输入位号或网络名称')
    project = _root(project)
    cache = project / '.pipeline/boards'
    if cache.resolve() != cache:
        raise ValueError('索引目录无效')
    cache.mkdir(exist_ok=True)
    ref = query.strip().casefold()
    results = []
    for file in sorted(project.rglob('*.epcb2')):
        if any(part.casefold() in ('.pipeline', '.git') for part in file.relative_to(project).parts):
            continue
        _checked(project, file)
        digest = driver.sha(file)
        cached = cache / (digest + '.json')
        if cached.resolve() != cached:
            raise ValueError('索引路径无效')
        reused = cached.is_file()
        if reused:
            board = load_json(cached)
        else:
            board = parse_eprj3.read_pcb(file)
            if driver.sha(file) != digest:
                raise ValueError('PCB 正在变化，请重试')
            store(cached, board)
        matches = [p for p in board['pads'] if ref and ref in (
            p['ref'].casefold(), p['net'].casefold(), f"{p['ref']}.{p['pin']}".casefold())]
        related = {p['net'] for p in matches if p['net']}
        refs = {p['ref'] for p in matches}
        components = board['components']
        placements = [dict(ref=r, **point) for r, point in components.items() if r.casefold() == ref or r in refs]
        results.append(dict(file=file.relative_to(project).as_posix(), manifest=_manifest(project, file),
                            sha256=digest, cached=reused, components=len(components), nets=len(board['nets']),
                            pins=len(board['pads']), placements=placements[:50], match_count=len(matches),
                            matches=matches[:50], related=sorted({p['ref'] for p in board['pads'] if p['net'] in related})[:60]))
    # Match and imported manifest first: model receipts have a bounded excerpt.
    results.sort(key=lambda b: (not b['placements'], not b['file'].startswith('engineering/')))
    return {'boards': results}


def move(project, args):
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
            dest.parent.mkdir(parents=True)
            folder.rename(dest)
        return dict(status='pass', candidate=(dest / src.name).relative_to(project).as_posix(),
                    changes=result['changes'], before=result['before_sha256'], after=result['after_sha256'])

    return driver.move_copy(src, args['ref'], float(args['x']), float(args['y']), publish=publish)

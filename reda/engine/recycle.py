"""In-place archives and a desktop-only, snapshot-bound empty operation."""
import sqlite3
from contextlib import closing
from uuid import uuid4

from reda.core.config import config_home
from reda.core.arguments import reject_if, require
from reda.core import security
from reda.core.database import session as db_session
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json, store
from reda.core.locks import writer
from reda.core.paths import linked
from reda.pipeline import catalog


def hidden(project):
    return (project/'.pipeline/archived.json').exists()


def _project_dir(root, project):
    meta = project/'.pipeline'
    return (project.parent == root and project.is_dir() and not linked(project)
            and project.resolve() == project and not project.is_mount()
            and meta.is_dir() and not linked(meta) and (meta/'P0.json').is_file()
            and not linked(meta/'P0.json'))


def _entries(root):
    for project in sorted(root.iterdir()) if root.is_dir() else []:
        if not _project_dir(root, project):
            continue
        if hidden(project):
            yield dict(project=project.name, stage='', name=project.name, kind='project'), None
            continue
        custom,overrides = catalog.definitions(project)
        for key,card in custom.items():
            if card.get('archived'):
                yield dict(project=project.name, stage=key, name=card['name'], kind='custom',
                           template=card.get('template','review'), evidence=bool(catalog.retention(project,key))), custom
        for key,card in overrides.items():
            if key in catalog.BUILTINS and card.get('archived'):
                yield dict(project=project.name, stage=key, name=catalog.NAMES[catalog.BUILTINS.index(key)],
                           kind='builtin', evidence=bool(catalog.retention(project,key))), None


def entries(root):
    return [item for item,_ in _entries(root)]


def _archive_id(project):
    """Also identify archives made before archive_id was introduced."""
    meta = project/'.pipeline'
    marker = meta/'archived.json'
    reject_if(not marker.is_file() or linked(marker), '项目归档标记无效')
    state = load_json(meta/'P0.json')
    data = load_json(marker)
    reject_if(not isinstance(state, dict) or state.get('id') != 'P0'
              or not isinstance(data, dict) or data.get('archived') is not True, '项目或归档标记无效')
    stamp = marker.stat()
    return fingerprint([project.stat().st_ino, stamp.st_ino, stamp.st_mtime_ns, data])


def view(root):
    items = []
    for item,cards in _entries(root):
        items.append(item)
        project, stage = root/item['project'], item['stage']
        output = project/'stages'/stage
        path = project if not stage else (output if output.is_dir() else project/'.pipeline/catalog.sqlite3')
        item.update(path=str(path), retained='')
        try:
            if not stage:
                item['archive_id'] = _archive_id(project)
            elif item['kind'] == 'builtin':
                item['retained'] = '内置工序只能恢复'
            else:
                card = catalog.check_purge(project, stage, cards=cards)
                item['archive_id'] = card.get('archive_id', '')
        except (ValueError, OSError, sqlite3.Error) as exc:
            item['retained'] = str(exc) or '无法核实归档记录'
    return dict(root=str(root), items=items, snapshot=fingerprint([str(root), items]))


def _deletion_plan(project):
    """Inspect every entry before removing anything. Never descend into links."""
    config = config_home().resolve()
    reject_if(config.is_relative_to(project), '项目包含应用配置目录，不能清空')
    pending, plan = [project], []
    while pending:
        folder = pending.pop()
        reject_if(folder.resolve(strict=True) != folder or linked(folder), '项目包含目录链接，请先核对')
        for path in folder.iterdir():
            if linked(path) or (path.is_dir() and path.is_mount()):
                raise ValueError('项目包含链接或挂载点，请先核对：' + str(path.relative_to(project)))
            if path.is_dir():
                pending.append(path)
            plan.append(path)
    return reversed(plan)


def _remove_path(path):
    reject_if(path.parent.resolve(strict=True) != path.parent or linked(path), '目录结构已变化，请重新确认')
    if path.is_dir():
        path.rmdir()
    else:
        path.unlink()


def _remove_project(project, archive_id):
    meta = project/'.pipeline'
    locks = meta/'locks'
    stamp, marker = meta/'P0.json', meta/'archived.json'
    # Keep the archive discoverable on e.g. a sharing violation. The workspace
    # lock excludes restore/recreate while we release Windows' open write.lock.
    last = (locks/'write.lock', locks, stamp, marker, meta, project)
    with writer(project):
        reject_if(_archive_id(project) != archive_id, '项目已变化，请重新确认')
        plan = _deletion_plan(project)
        conversations = meta/'conversations.sqlite3'
        if conversations.exists():
            with db_session(conversations, readonly=True) as db:
                if db.execute('SELECT 1 FROM dispatches WHERE delivered IS NULL LIMIT 1').fetchone():
                    raise ValueError('仍有未完成的派单')
        records = {p: load_json(p) for p in (stamp, marker)}
        for path in plan:
            if path not in last:
                _remove_path(path)
    try:
        for path in last:
            _remove_path(path)
    except (OSError, ValueError):
        # A file may have appeared between the preview and final rmdir.
        if project.is_dir() and not linked(project) and project.resolve() == project:
            meta.mkdir(exist_ok=True)
            if not linked(meta):
                for path, data in records.items():
                    if not path.exists():
                        store(path, data)
        raise


def empty(root, request):
    reject_if(security.ACTIVE.get() is not None or not isinstance(request, dict)
              or set(request) != {'confirm', 'snapshot'} or request['confirm'] is not True, '请在回收站确认永久删除')
    removed, errors = [], []
    if not root.exists() and request['snapshot'] == view(root)['snapshot']:
        return dict(removed=removed, errors=errors)
    with writer(root):
        current = view(root)
        reject_if(current['snapshot'] != request['snapshot'], '回收站内容已变化，请重新核对后再清空')
        for item in current['items']:
            if item['retained']:
                continue
            project, stage = root/item['project'], item['stage']
            try:
                if not _project_dir(root, project) or hidden(project) != (item['kind'] == 'project'):
                    raise ValueError('归档状态已变化')
                locks = project/'.pipeline/locks'
                if any(p.is_symlink() or (p.exists() and linked(p)) for p in (locks, locks/'write.lock')):
                    raise ValueError('项目锁目录异常')
                with security.guard(project, stage or 'project', 'archive', 'recycle_empty', current['snapshot']):
                    if stage:
                        with writer(project):
                            catalog.purge(project, stage, archive_id=item['archive_id'])
                    else:
                        _remove_project(project, item['archive_id'])
                        security.retire_project(project)
                removed.append(dict(project=project.name, stage=stage))
            except (ValueError, OSError, sqlite3.Error) as exc:
                errors.append(dict(project=project.name, stage=stage, reason=str(exc)))
    return dict(removed=removed, errors=errors)


def change(project, stage, archive, confirm=False):
    require((project/'.pipeline/P0.json').is_file(), '项目不存在')
    with writer(project.parent), writer(project):
        if archive and (project/'.pipeline/conversations.sqlite3').exists():
            from reda.model.thread_store import connection
            with closing(connection(project)) as db:
                if db.execute('SELECT 1 FROM dispatches WHERE delivered IS NULL LIMIT 1').fetchone():
                    raise ValueError('请先处理未完成的派单')
        if not stage:
            marker = project/'.pipeline/archived.json'
            if archive:
                store(marker, {'archived': True, 'archive_id': uuid4().hex})
            elif marker.is_file():
                marker.unlink()
        else:
            reject_if(hidden(project), '项目已移入回收站')
            catalog.set_archived(project, stage, archive, confirm)
    return {'archived': archive}

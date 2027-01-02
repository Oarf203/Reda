"""Explicit desktop sharing within one workspace. Project indexes stay isolated."""
import re
from pathlib import Path

from reda.core import security
from reda.core.arguments import require
from reda.core.config import config_home
from reda.core.digest import encode, fingerprint, sha
from reda.core.jsonio import parse_json
from reda.core.locks import writer
from reda.engine import recycle
from reda.hardware_ir import modules, packages
from reda.references.catalog import Index


class Library(Index):
    @staticmethod
    def location(project):
        workspace = security.key(project.parent)
        return config_home()/'module-library'/sha(workspace.encode())


def sibling(project, name):
    require(isinstance(name,str) and name and Path(name).name==name and name not in ('.','..')
            and ':' not in name, '参考项目名无效')
    source = project.parent/name
    require(recycle._project_dir(project.parent,source) and not recycle.hidden(source), '参考项目不可用')
    return source


def _digest(key):
    require(isinstance(key,str) and re.fullmatch('[0-9a-f]{64}',key), '需要完整的模块或模块包摘要')
    return key


def inspect(project, key):
    _digest(key)
    try:
        item = modules.resolve(project,key,{})
        result = modules.review(project,item)
    except (security.AccessDenied,security.ApprovalRequired):
        raise
    except (ValueError,OSError) as exc:
        security.checkpoint()
        return dict(id=key,status='BLOCKED',blocked=[str(exc)],failures=[],unknown=[],authorized=False)
    return dict(result, **{k:item[k] for k in ('id','name','license','snapshot','ports','source','records',
                                               'undeclared','origin') if k in item},
                refs=sorted(item['components']), shareable=result['status']=='PASS' and 'origin' not in item)


def _build(project, key):
    models = {}
    item = modules.resolve(project, _digest(key), models)
    require('origin' not in item, '只可共享本项目原始模块，请从原来源复核')
    review = modules.review(project,item)
    require(review['status']=='PASS','，'.join(review['blocked']+review['failures']+review['unknown']))
    proofs = {}
    for record in item['records']:
        proof = modules.proof(project,item,record)
        require(proof, '模块验证证据变化')
        proofs[record['sha256']] = proof
    return packages.build(project,item,models[item['source']],proofs)


def _summary(package, key):
    item = package['module']
    return dict(package=key,name=item['name'],project=package['project'],snapshot=item['snapshot'],
                license=item['license'],level='L2',ports=item['ports'],refs=sorted(item['components']),
                source=package['source'],original=package['original'],authorized=False)


def preview(project, key):
    data = _build(project, key)
    return dict(_summary(data,fingerprint(data)), contents=data)


def _insert(db, kind, key, data):
    body = encode(data)
    db.execute('INSERT OR IGNORE INTO entries VALUES(?,?,?)',(kind,key,body))
    stored = db.execute('SELECT data FROM entries WHERE kind=? AND id=?',(kind,key)).fetchone()
    require(stored and stored[0]==body, '同摘要记录不一致，已停止写入')


def share(project, key, package):
    with writer(project):
        data = _build(project,key)
        require(fingerprint(data)==_digest(package), '共享内容已变化，请重新预览')
        with Library(project).database() as db:
            _insert(db,'shared',package,data)
            require(fingerprint(_build(project,key))==package, '共享期间证据变化，请重新预览')
            security.checkpoint()
    return _summary(data,package)


def catalog(project, query=''):
    require(isinstance(query,str) and len(query)<=160, '请提供有效模块关键词')
    results, errors = [], []
    with Library(project).database() as db:
        rows = db.execute("SELECT id,data FROM entries WHERE kind='shared' ORDER BY rowid DESC")
        for key, data in rows:
            security.checkpoint()
            try:
                item = parse_json(data)
                packages.mount(item,key)
                if query.casefold() in item['module']['name'].casefold():
                    results.append(_summary(item,key))
            except (ValueError,KeyError,TypeError,AttributeError,RecursionError,OverflowError):
                if len(errors)<10:
                    errors.append(dict(package=key,status='BLOCKED',authorized=False,
                                       blocked=['共享模块包已损坏，请在来源项目核对']))
            if len(results)>=100:
                break
    return errors+results


def _get(db, key):
    item = db.execute("SELECT data FROM entries WHERE kind='shared' AND id=?",(_digest(key),)).fetchone()
    require(item, '共享模块不可用，请刷新模块库')
    data = parse_json(item[0])
    return data, packages.mount(data,key)


def withdraw(project, package):
    with Library(project).database() as db:
        db.execute('BEGIN IMMEDIATE')
        data,_ = _get(db,package)
        require(data['project']==project.name, '仅来源项目可以撤回共享')
        db.execute("DELETE FROM entries WHERE kind='shared' AND id=?",(package,))
        security.checkpoint()
    return dict(package=package,withdrawn=True,authorized=False)


def install(project, package):
    """Pin a verified copy atomically. A later withdrawal affects only future imports."""
    library = Library(project)
    with library.database() as db:
        data,item = _get(db,package)
    source = sibling(project,data['project'])
    require(source!=project, '本项目已有原模块')
    with security.guard(source,'project','read','module_import_source',package), \
         security.guard(source,'project','analysis','module_import_check',package), writer(project):
        fresh = _build(source,data['original'])
        require(fingerprint(fresh)==package, '共享来源已变化，请重新共享')
        # Serialize withdrawal with the target commit. Never hold a database while asking permission.
        with library.database() as db:
            db.execute('BEGIN IMMEDIATE')
            _get(db,package)
            with Index(project).database() as target:
                _insert(target,'module_package',package,data)
                _insert(target,'module',item['id'],item)
                require(sibling(project,data['project'])==source and
                        fingerprint(_build(source,data['original']))==package, '导入期间来源变化，请重新共享')
                security.checkpoint()
    return dict(id=item['id'],name=item['name'],snapshot=item['snapshot'],origin=item['origin'],
                level='L2',authorized=False)


HANDLERS = {
    'module_inspect':inspect, 'module_share_preview':preview, 'module_share':share,
    'module_library':catalog, 'module_import':install, 'module_withdraw':withdraw,
}

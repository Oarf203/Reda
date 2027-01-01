"""Activation, rollback, review and lifecycle helpers for skill packages."""
import difflib
import json
from pathlib import Path
import re
import time

from reda.core.arguments import reject_if, require
from .dependencies import chain
from .manifest import Pack, header, scalar
from .scanner import (BUILTINS, SLUG, MAX_FILE, regular, walk, load_pack, scan, scan_report,
                      builtin)
from .storage import (db_path, database, user_only, install, unpack, catalog, full,
                      by_digest, audit, audit_log)

META_KEYS = ('name','title','description','version','license','manual','deps','tags',
             'keywords','stages','origin')
SUSPICIOUS = re.compile(
    r'(?i)(ignore\s+(all\s+)?(previous|prior)\s+instructions'
    r'|忽略(之前|以上|所有|前面).{0,8}(指令|规则|要求)'
    r'|system\s+prompt|developer\s+message|jailbreak'
    r'|绕过.{0,6}(权限|审批|授权)|rm\s+-rf\s+/|curl\s+https?://|wget\s+https?://'
    r'|powershell\s+-|bash\s+-c)')


def import_directory(root, names=None):
    """An explicit empty selection installs nothing. Omitted names select every valid package."""
    user_only()
    report = scan_report(root)
    if names is not None:
        require(isinstance(names,list) and all(isinstance(n,str) for n in names), '无效的技能名称列表')
        found = {item.meta['name']:item for item in report['items']}
        missing = set(names)-found.keys()
        if missing:
            raise ValueError('目录没有这些技能 '+'、'.join(sorted(missing)))
        report['items'] = [found[name] for name in names]
    install(report['items'],Path(root).resolve())
    return report


def test_version(name, digest=None):
    user_only()
    pack = by_digest(digest) if digest else catalog().get(name)
    require(pack, '未找到该技能')
    pack = full(pack)
    return dict(name=pack.meta['name'],digest=pack.digest,**self_test(pack))


def activate(digest):
    user_only()
    with database() as db:
        row = db.execute('SELECT name FROM packs WHERE digest=?',(digest,)).fetchone()
        require(row, '未导入该版本')
        result = _switch(db,row['name'],digest,via='activate')
        if result.get('changed'):
            audit(db,'activate',row['name'],digest,{'previous':result.get('previous')})
        return result


def _switch(db,name,digest,via='activate'):
    reject_if(name in builtin(), '内置硬件技能随程序发布')
    pool = catalog(db)
    before = pool[name].digest if name in pool else None
    if digest:
        row = db.execute('SELECT * FROM packs WHERE name=? AND digest=?',(name,digest)).fetchone()
        require(row, '未导入该版本')
        pool[name] = unpack(row,True)
    else:
        require(name in pool, '技能未激活')
        del pool[name]
    reject_if(len(pool)>128+len(builtin()), '最多同时激活 128 个外部技能')
    for key in pool:
        chain(pool,key)
    if before==digest:
        return dict(name=name,active=digest,changed=False)
    if digest:
        db.execute('INSERT OR REPLACE INTO active VALUES(?,?)',(name,digest))
    else:
        db.execute('DELETE FROM active WHERE name=?',(name,))
    db.execute('INSERT INTO history(name,digest,previous,at,via) VALUES(?,?,?,?,?)',
               (name,digest,before,int(time.time()),via))
    return dict(name=name,active=digest,previous=before,changed=True)


def deactivate(name):
    user_only()
    with database() as db:
        result = _switch(db,name,None,via='deactivate')
        if result.get('changed'):
            audit(db,'deactivate',name,result.get('previous') or '',{})
        return result


def rollback(name, digest=None):
    """Roll back to a chosen version or step back through activation history."""
    user_only()
    with database() as db:
        if digest is not None:
            require(isinstance(digest,str) and re.fullmatch('[a-f0-9]{64}',digest), '无效版本摘要')
            result = _switch(db,name,digest,via='rollback')
            audit(db,'rollback',name,digest,{'target':digest})
            return result
        row = db.execute('SELECT digest FROM active WHERE name=?',(name,)).fetchone()
        current = row['digest'] if row else None
        reject_if(current is None, '技能未激活，无法回退')
        step = db.execute(
            "SELECT previous FROM history WHERE name=? AND digest=? "
            "AND COALESCE(via,'activate')!='rollback' ORDER BY rowid DESC LIMIT 1",
            (name,current)).fetchone()
        require(step, '没有可回退的版本')
        target = step['previous']
        result = _switch(db,name,target,via='rollback')
        audit(db,'rollback',name,target or '',{'from':current,'to':target})
        return result


def uninstall(name, digest):
    """Remove an inactive snapshot that no active pack depends on."""
    user_only()
    with database() as db:
        row = db.execute('SELECT * FROM packs WHERE name=? AND digest=?',(name,digest)).fetchone()
        require(row, '未找到该版本')
        active = db.execute('SELECT digest FROM active WHERE name=?',(name,)).fetchone()
        reject_if(active and active['digest']==digest, '请先停用当前版本')
        db.execute('DELETE FROM packs WHERE digest=?',(digest,))
        pool = catalog(db)
        for key in list(pool):
            try:
                chain(pool,key)
            except ValueError:
                raise ValueError('该版本被其他已激活技能依赖，不能卸载')
        audit(db,'uninstall',name,digest,{})
        return dict(name=name,digest=digest,removed=True)


def versions(name):
    user_only()
    if name in builtin():
        pack = builtin()[name]
        return dict(active=pack.digest,versions=[dict(pack.meta,digest=pack.digest)],history=[])
    if not db_path().exists():
        return dict(active=None,versions=[],history=[])
    with database(False) as db:
        rows = db.execute('SELECT name,digest,meta,source,at FROM packs WHERE name=? ORDER BY rowid DESC',(name,))
        history = db.execute('SELECT digest,previous,at,COALESCE(via,\'activate\') AS via FROM history WHERE name=? ORDER BY rowid DESC',(name,))
        active = db.execute('SELECT digest FROM active WHERE name=?',(name,)).fetchone()
        return dict(active=active[0] if active else None,
                    versions=[dict(unpack(r).meta,digest=r['digest'],root=r['source'],at=r['at']) for r in rows],
                    history=[dict(row) for row in history])


def diff(name, old_digest, new_digest):
    """Compare two stored versions of the same skill."""
    user_only()
    old, new = by_digest(old_digest), by_digest(new_digest)
    reject_if(old.meta['name']!=new.meta['name'] or old.meta['name']!=name, '只能比较同一技能的版本')
    meta = {}
    for key in META_KEYS:
        before, after = old.meta.get(key), new.meta.get(key)
        if before!=after:
            meta[key] = dict(old=before,new=after)
    old_files, new_files = old.text, new.text
    added = sorted(set(new_files)-set(old_files))
    removed = sorted(set(old_files)-set(new_files))
    changed = sorted(k for k in set(old_files)&set(new_files) if old_files[k]!=new_files[k])
    texts = {}
    for file in changed:
        lines = list(difflib.unified_diff(
            old_files[file].splitlines(),new_files[file].splitlines(),
            fromfile='old/'+file,tofile='new/'+file,lineterm='',n=3))
        texts[file] = '\n'.join(lines[:400])
    return dict(name=name,old=old_digest,new=new_digest,meta=meta,
                files=dict(added=added,removed=removed,changed=changed),diff=texts)


def review(pack):
    """Non-executing review hints shown before activation."""
    text = pack.text
    scripts = sorted(f for f in text if f.startswith('scripts/') and f.endswith('.calc'))
    blocked = list(pack.meta.get('blocked',[]))
    license_name = str(pack.meta.get('license','unknown')).strip()
    license_known = license_name.lower() not in ('','unknown','unlicensed','none')
    warnings = []
    if blocked:
        warnings.append(f'含 {len(blocked)} 个未启用附件')
    if scripts:
        warnings.append(f'含 {len(scripts)} 个数值脚本')
    if not license_known:
        warnings.append('许可证未知，需人工核对')
    suspicious = []
    for file, content in sorted(text.items()):
        if not isinstance(content,str):
            continue
        for number, line in enumerate(content.splitlines(),1):
            if SUSPICIOUS.search(line):
                suspicious.append(dict(file=file,line=number,text=line.strip()[:160]))
                if len(suspicious)>=8:
                    break
        if len(suspicious)>=8:
            break
    if suspicious:
        warnings.append(f'发现 {len(suspicious)} 处需要人工确认的指令式文本')
    return dict(scripts=scripts,blocked=blocked,license_known=license_known,
                manual=bool(pack.meta.get('manual')),warnings=warnings,
                suspicious=suspicious)


def self_test(pack):
    """Run declarative calc cases from tests/cases.json without executing host code."""
    raw = pack.text.get('tests/cases.json')
    if raw is None:
        return dict(status='UNVERIFIED',cases=[],reason='未提供 tests/cases.json')
    try:
        cases = json.loads(raw)
    except ValueError:
        return dict(status='FAIL',cases=[],reason='tests/cases.json 不是有效 JSON')
    if not isinstance(cases,list) or not cases or len(cases)>64:
        return dict(status='FAIL',cases=[],reason='tests/cases.json 需要 1 至 64 条用例')
    from .numeric import numeric
    results, failed = [], False
    for index, case in enumerate(cases):
        label = f'#{index+1}'
        if not isinstance(case,dict):
            results.append(dict(case=label,status='FAIL',reason='用例格式无效'))
            failed = True
            continue
        file = case.get('file')
        params = case.get('params')
        expect = case.get('expect')
        if (not isinstance(file,str) or not file.startswith('scripts/') or not file.endswith('.calc')
                or file not in pack.text or not isinstance(params,dict)):
            results.append(dict(case=label,status='FAIL',reason='脚本或参数无效'))
            failed = True
            continue
        raw_params = json.dumps(params,ensure_ascii=False)
        wants_error = isinstance(expect,dict) and expect.get('error') is True
        expected = expect.get('value') if isinstance(expect,dict) else expect
        try:
            value = numeric(pack.text[file],raw_params)['value']
        except (ValueError,TypeError,KeyError,ZeroDivisionError) as exc:
            if wants_error:
                results.append(dict(case=label,status='PASS',file=file,expected='error',actual='error'))
            else:
                results.append(dict(case=label,status='FAIL',file=file,reason=str(exc)))
                failed = True
            continue
        if wants_error:
            results.append(dict(case=label,status='FAIL',file=file,reason='预期报错但计算成功',actual=value))
            failed = True
            continue
        if type(expected) not in (int,float) or type(value) not in (int,float):
            results.append(dict(case=label,status='FAIL',file=file,reason='缺少数值预期结果',actual=value))
            failed = True
            continue
        tolerance = 1e-9*max(1.0,abs(float(expected)))
        if abs(value-expected)>tolerance:
            results.append(dict(case=label,status='FAIL',file=file,expected=expected,actual=value))
            failed = True
        else:
            results.append(dict(case=label,status='PASS',file=file,expected=expected,actual=value))
    return dict(status='FAIL' if failed else 'PASS',cases=results,
                reason='部分用例未通过' if failed else '全部用例通过')


def updates(root):
    """Compare a library root with imported snapshots and active versions."""
    user_only()
    report = scan_report(root)
    rows = []
    if db_path().exists():
        with database(False) as db:
            for row in db.execute('SELECT name,digest,meta,at FROM packs ORDER BY rowid DESC'):
                rows.append(dict(row))
            active = {row['name']:row['digest'] for row in db.execute('SELECT name,digest FROM active')}
    else:
        active = {}
    by_name = {}
    for row in rows:
        by_name.setdefault(row['name'],[]).append(row)
    items = []
    for pack in report['items']:
        name = pack.meta['name']
        installed = by_name.get(name,[])
        digests = [row['digest'] for row in installed]
        if not installed:
            status = 'new'
        elif pack.digest in digests:
            status = 'same'
        else:
            status = 'update'
        items.append(dict(name=name,title=pack.meta['title'],version=pack.meta['version'],
                          license=pack.meta['license'],digest=pack.digest,status=status,
                          active=active.get(name)==pack.digest,active_digest=active.get(name),
                          installed=digests[:8]))
    return dict(root=report['root'],items=items,errors=report['errors'])


def record_audit(action,name='',digest='',detail=None):
    """Record a global management change outside a caller transaction."""
    if not db_path().exists():
        with database() as db:
            audit(db,action,name,digest,detail)
        return
    with database() as db:
        audit(db,action,name,digest,detail)


def recent_audit(limit=100):
    user_only()
    return audit_log(limit)

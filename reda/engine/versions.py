"""Local Git snapshots with a private index, scoped to a single Reda project."""
import os
from pathlib import Path
import tempfile
import sqlite3
import subprocess
from contextlib import closing


def checkpoint(folder, message):
    """Called under the project writer lock, including for nested EDA folders."""
    for root in (folder, *folder.parents):
        if (root / '.pipeline/P0.json').is_file():
            if (root / '.pipeline/version-policy.sqlite3').exists():
                result = _manage(root,'version_auto',{'message':message})
                if result['mode']=='full':
                    return result['history'][0]['id']
            break
    return None


def manage(project, action, args):
    if action in ('version_save','version_mode'):
        from reda.core.locks import writer
        with writer(project):
            return _manage(project, action, args)
    return _manage(project, action, args)


def _manage(project, action, args):
    state = project / '.pipeline'
    if not (state / 'P0.json').is_file() or state.resolve().parent != project:
        raise ValueError('请选择已初始化的项目')
    repo = state / 'versions.git'
    if repo.resolve().parent != state:
        raise ValueError('版本库路径无效')

    def git(*argv, optional=False):
        env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
        cmd = ['git','-c','core.hooksPath=NUL' if os.name=='nt' else 'core.hooksPath=/dev/null',
               '-c','user.name=Reda','-c','user.email=reda@localhost','-c','commit.gpgSign=false',
               '--git-dir='+str(repo),'--work-tree='+str(project), *argv]
        try:
            result = subprocess.run(cmd, cwd=project, env=env, capture_output=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Git 操作超时') from exc
        if result.returncode and not optional:
            raise ValueError(result.stderr.decode('utf8','replace')[:600])
        return result.stdout if not result.returncode else b''

    with closing(sqlite3.connect(state/'version-policy.sqlite3',timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS policy(mode TEXT NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT mode FROM policy').fetchone()
        mode=row[0] if row else 'latest'
        if action=='version_mode':
            mode=args.get('mode')
            if mode not in ('latest','full'):raise ValueError('未知保留方式')
            if mode=='full' and not (repo/'HEAD').exists():
                subprocess.run(['git','init','--bare',str(repo)],cwd=project,check=True,capture_output=True)
            db.execute('DELETE FROM policy');db.execute('INSERT INTO policy VALUES(?)',(mode,))
        if action=='version_save' or (action=='version_auto' and mode=='full'):
            if mode!='full':raise ValueError('请先启用全量记录')
            message=args.get('message','').strip() or '保存项目版本'
            if len(message)>200:raise ValueError('版本说明最多 200 字')
            # The Git directory lives inside the excluded runtime directory. Existing
            # repositories and parent worktrees retain their own index and references.
            git('add','-A','--','.',':(exclude).pipeline',':(exclude).git')
            tree=git('write-tree').strip().decode('ascii')
            parent=git('rev-parse','--verify','HEAD',optional=True).strip().decode('ascii')
            if not parent or tree != git('rev-parse','HEAD^{tree}').strip().decode('ascii'):
                commit=git('commit-tree',tree,*(['-p',parent] if parent else []),'-m',message).strip().decode('ascii')
                git('update-ref','HEAD',commit,parent or '0'*len(commit))
        history=[]
        if (repo/'HEAD').is_file() and git('rev-parse','--verify','HEAD',optional=True):
            for line in git('log','--format=%H%x09%aI%x09%s').decode('utf8','replace').splitlines():
                oid,date,subject=line.split('\t',2)
                history.append(dict(id=oid,date=date,message=subject))
        if action in ('version_files','version_preview','version_restore','version_diff'):
            oid=args.get('id','')
            if not any(h['id']==oid for h in history):raise ValueError('版本不存在')
            if action=='version_diff':
                changes=git('diff-tree','--root','--no-commit-id','--name-status','--no-renames','-r','-z',oid)
                fields=changes.decode('utf8','replace').rstrip('\0').split('\0')
                return [{'status':code,'path':path} for code,path in zip(fields[::2],fields[1::2])]
            entries=git('ls-tree','-rz',oid).split(b'\0'); blobs={}
            for entry in filter(None,entries):
                meta,name=entry.split(b'\t',1); _,kind,blob=meta.split()
                if action=='version_restore' and meta.split()[0] not in (b'100644',b'100755'):
                    raise ValueError('恢复仅支持普通工程文件')
                if kind==b'blob':blobs[name.decode('utf8')]=blob.decode('ascii')
            if action=='version_restore':
                output=Path(tempfile.mkdtemp(prefix='reda-restore-'+oid[:7]+'-')).resolve()
                for name,blob in blobs.items():
                    dest=(output/name).resolve()
                    if not dest.is_relative_to(output) or ':' in name or '\\' in name:
                        raise ValueError('无效快照路径')
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    with dest.open('xb') as stream:
                        stream.write(git('cat-file','blob',blob))
                    if git('hash-object','--no-filters',str(dest)).strip().decode('ascii')!=blob:
                        raise ValueError('恢复文件哈希不一致')
                return {'path':str(output),'count':len(blobs),'id':oid}
            if action=='version_files':return sorted(blobs)
            blob=blobs.get(args.get('path'))
            if not blob:raise ValueError('文件不在此版本中')
            size=int(git('cat-file','-s',blob))
            if size>32768:return {'text':f'文件大小 {size} 字节，超出历史预览上限'}
            data=git('cat-file','blob',blob)
            return {'text':'二进制文件' if b'\0' in data else data.decode('utf-8-sig','replace')}
        return {'mode':mode,'history':history}

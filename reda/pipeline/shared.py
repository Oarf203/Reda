"""Project contracts, pinned references and rework requests. All mutations are serialized."""
from contextlib import ExitStack, contextmanager
import json
import re
import sqlite3
from uuid import uuid4

from reda.core.arguments import InvalidArguments, RECORD_NOTE_LIMIT, RECORD_VALUE_LIMIT, require
from reda.core.database import session as db_session
from reda.pipeline import record_changes, shared_drafts, shared_graph
from reda.pipeline.catalog import ids


def _facts(heads, changes, refs, stage):
    """Effective requirements, distinct from both proposals and explicit citations."""
    facts = {key: dict(row, status='effective', source=row['owner'])
             for key, row in heads.items()
             if row['owner'] in ('P0', 'project') or re.match(r'^(?:REQ|需求)(?:$|[_.-]|\d)', key, re.I)}
    for ref in refs:
        if ref['stage'] == stage and ref['key'] in facts:
            facts[ref['key']]['cited_version'] = ref['version']
    for change in changes:
        fact = facts.get(change['key'])
        if not fact:
            continue
        if change['status'] == 'proposed' and change['base'] == fact['version']:
            fact['proposed_count'] = fact.get('proposed_count', 0) + 1
        if change['status'] in ('review', 'closed') and change['base'] + 1 == fact['version']:
            fact.update(source=change['origin'], change_id=change['id'], change_status=change['status'])
        if change['status'] == 'review' and any(s == stage for s, _ in change['pending']):
            fact['review_required'] = True
    return facts


class RecordExists(ValueError):
    """A first publication cannot replace an existing version."""


class InputChanged(ValueError):
    """The proposed write no longer has the shared inputs used to prepare it."""

    def __init__(self,message,**detail):
        super().__init__(message)
        self.detail = detail


def validate_new_key(key):
    if not isinstance(key,str) or not re.fullmatch(r'[\w.-]{1,80}',key):
        raise InvalidArguments('记录编号仅限 1–80 个字母、汉字、数字、下划线、点或短横线，不含空格或路径分隔符')


def text(args, key):
    value = args.get(key)
    limit = RECORD_VALUE_LIMIT if key=='value' else RECORD_NOTE_LIMIT
    if not isinstance(value, str) or not value.strip() or len(value)>limit:
        raise ValueError('缺少或过长的字段 '+key)
    return value.strip()


def inputs(project, stage):
    """Stage checks wait for any in-flight publication. Inference uses current_inputs instead."""
    if not shared_drafts.database_path(project).exists():
        return {}, []
    with _write_session(project, stage) as db:
        heads, refs, changes = _basis(db, True)
        _decisions(db)  # Preserve validation of decision records before sign-off.
        if stage != 'project':
            for change in changes:
                if change['key'] not in heads:
                    raise KeyError(change['key'])
        return _versions(stage, heads, refs, changes)


def input_versions(view, stage):
    heads = {r['key']:r['version'] for r in view['records']}
    return _versions(stage, heads, view['dependencies'], view['changes'])


def _versions(stage, heads, refs, changes):
    # The project overview lists every stage's citations, not the master's own inputs.
    versions = {r['key']:r['version'] for r in refs if r['stage']==stage}
    pending = {key for key,version in versions.items() if version != heads[key]}
    pending.update(key for c in changes if c['status']=='review' for owner,key in c['pending'] if owner==stage)
    # An unchanged intermediate output can still require a fresh downstream check.
    for change in changes:
        if change['status'] in ('review', 'closed') and any(s == stage for s, _ in change['affected']):
            versions['change:' + change['id']] = change['base'] + 1
    return versions, sorted(pending)


def _changes(db, *, summary=False):
    reviews = {}
    review_fields = 'change_id,stage,key,NULL AS evidence' if summary else '*'
    for row in db.execute(f'SELECT {review_fields} FROM reviews'):
        reviews.setdefault(row['change_id'],{})[row['stage'],row['key']] = row['evidence']
    fields = 'id,key,base,status,affected' if summary else '*'
    changes = []
    for row in db.execute(f'SELECT {fields} FROM changes ORDER BY rowid'):
        c = dict(row)
        reviewed = reviews.get(c['id'],{})
        c['affected'] = json.loads(c['affected'])
        c['pending'] = [pair for pair in c['affected'] if tuple(pair) not in reviewed]
        if not summary:
            c['reviews'] = [dict(stage=s,key=k,evidence=e) for (s,k),e in reviewed.items()]
        changes.append(c)
    return changes


def _require_version(key, version, heads):
    current = heads.get(key)
    if current != version:
        now = f'v{current}' if current is not None else '已不可用'
        raise InputChanged(f'共享输入 {key} 原为 v{version}，当前为 {now}。请重新查询并引用生效版本，再按新版生成。',
                           key=key,previous=version,current=current)


def _check_basis(dependencies, opened, heads, refs, changes):
    for key,version in opened.items():
        _require_version(key,version,heads)
    for stage,expected in dependencies.items():
        if _versions(stage,heads,refs,changes) != expected:
            for key,version in expected[0].items():
                if not key.startswith('change:'):
                    _require_version(key,version,heads)
            raise InputChanged(f'{stage} 的共享引用或待复核项已变化，请重新查询并核对变更。',stage=stage)


def _basis(db, dependencies):
    heads = dict(db.execute('SELECT key,max(version) FROM records GROUP BY key'))
    refs = db.execute('SELECT stage,key,version FROM refs').fetchall() if dependencies else []
    return heads, refs, _changes(db,summary=True) if dependencies else []


def _read_basis(path, dependencies):
    with db_session(path, readonly=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        return _basis(db, dependencies)


def current_inputs(project, stage):
    """Read a consistent input revision without creating or migrating a database."""
    path = shared_drafts.database_path(project)
    if not path.exists():
        return {}, []
    try:
        return _versions(stage,*_read_basis(path,True))
    except (sqlite3.Error,KeyError) as exc:
        raise InputChanged('共享输入已无法核对，请刷新项目后重新查询。') from exc


def pending_review(project, stage):
    return bool(current_inputs(project,stage)[1])


def check_inputs(project, dependencies, opened):
    """Read one consistent snapshot without taking the writer lock during inference."""
    if not (dependencies or opened):
        return
    path = shared_drafts.database_path(project)
    if not path.exists() and not opened and not any(v or p for v,p in dependencies.values()):
        return
    try:
        _check_basis(dependencies,opened,*_read_basis(path,dependencies))
    except (sqlite3.Error,KeyError) as exc:
        raise InputChanged('共享输入已无法核对，请刷新项目后重新查询。') from exc


def status_revision(project):
    """Shared views depend on every committed event and on the stage list."""
    path = shared_drafts.database_path(project)
    serial = 0
    if path.exists():
        try:
            with db_session(path, readonly=True) as db:
                serial = db.execute('SELECT coalesce(max(id),0) FROM events').fetchone()[0]
        except sqlite3.Error:
            return None  # Never substitute a cached view for an unreadable database.
    return [serial, *ids(project)]


def _decisions(db):
    decisions = {}
    for event in db.execute("SELECT body FROM events WHERE action='decide_change' ORDER BY id"):
        decision = json.loads(event['body'])['args']
        decisions[decision['id']] = decision['reason']
    return decisions


@contextmanager
def _write_session(project, stage):
    require(stage in (*ids(project), 'project'), '未知工序')
    with db_session(shared_drafts.database_path(project), timeout=10) as db:
        db.row_factory = sqlite3.Row
        db.executescript('''CREATE TABLE IF NOT EXISTS records(key TEXT,version INTEGER,owner TEXT,value TEXT,evidence TEXT,PRIMARY KEY(key,version));
        CREATE TABLE IF NOT EXISTS refs(stage TEXT,key TEXT,version INTEGER,evidence TEXT,PRIMARY KEY(stage,key));
        CREATE TABLE IF NOT EXISTS changes(id TEXT PRIMARY KEY,origin TEXT,key TEXT,base INTEGER,value TEXT,reason TEXT,evidence TEXT,status TEXT,affected TEXT);
        CREATE TABLE IF NOT EXISTS reviews(change_id TEXT,stage TEXT,key TEXT,evidence TEXT,PRIMARY KEY(change_id,stage,key));
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,stage TEXT,action TEXT,body TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);''')
        db.execute('BEGIN IMMEDIATE')
        yield db


def operate(project, stage, action='shared_status', args=None, *, turn_id=None, basis=None, desktop=False, revision=None):
    args = args or {}
    export_owner = None
    with ExitStack() as exports, _write_session(project, stage) as db:
        heads = {r['key']:dict(r) for r in db.execute('SELECT * FROM records ORDER BY version')}
        refs = [dict(r) for r in db.execute('SELECT * FROM refs')]
        changes = _changes(db)
        if basis is not None or action=='publish_record':
            # Validate under the same write lock as both the insert and the draft export.
            versions = {k:r['version'] for k,r in heads.items()}
            if basis is not None:
                _check_basis(*basis, versions, refs, changes)
            if action=='publish_record':
                for ref in refs:
                    if ref['stage']==stage:
                        _require_version(ref['key'],ref['version'],versions)
        if action == 'shared_status':
            decisions = _decisions(db)
            visible = {r['key'] for r in refs if r['stage']==stage}
            result = []
            for c in changes:
                c['decision_reason'] = decisions.get(c['id'])
                if stage=='project' or stage in (c['origin'],heads[c['key']]['owner']) or any(p[0]==stage for p in c['affected']):
                    result.append(c);visible.add(c['key'])
            if desktop:
                record_changes.describe(project,db,stage,heads,result)
            facts = _facts(heads, changes, refs, stage)
            # Handoffs snapshot records. Discoverability must not pin an input
            # or create a downstream review dependency without cite_record.
            visible.update(facts)
            tracked = {r['stage'] for r in refs} | {r['owner'] for r in heads.values()}
            extra = shared_graph.overview(db,heads,refs,changes) if stage=='project' else {}
            return dict(**extra,untracked_stages=[s for s in ids(project) if s not in tracked] if stage=='project' else [],
                        records=[v for k,v in heads.items() if stage=='project' or v['owner']==stage or k in visible],
                        # lookup_record already accepts any shared key. Advertise locators, not other
                        # agents' transcripts, proposed values or implicit downstream dependencies.
                        discoverable=[dict(key=k,version=v['version'],owner=v['owner'])
                                      for k,v in heads.items() if stage!='project' and v['owner']!=stage and k not in visible],
                        facts=list(facts.values()), changes=result,
                        dependencies=[r for r in refs if stage=='project' or r['stage']==stage])
        key = args.get('key','')
        if action=='publish_record':
            validate_new_key(key)
        head=heads.get(key)
        if action == 'lookup_record':
            if not head: raise ValueError('未知记录')
            row = db.execute('SELECT * FROM records WHERE key=? AND version=?',(key,args.get('version',head['version']))).fetchone()
            if not row: raise ValueError('未知版本')
            return dict(row,current_version=head['version'],historical=row['version']!=head['version'])
        if action == 'publish_record':
            if head:
                raise RecordExists(f"记录 {key} 已有版本 v{head['version']}，未重复发布")
            db.execute('INSERT INTO records VALUES(?,1,?,?,?)',(key,stage,text(args,'value'),text(args,'evidence')))
            export_owner = stage
            result={'key':key,'version':1}
        elif action in ('cite_record','request_change'):
            if not head or type(args.get('version')) is not int or args['version']!=head['version']:
                raise ValueError('记录版本已变化，请刷新')
            evidence=text(args,'evidence')
            if action=='cite_record':
                if head['owner']==stage: raise InvalidArguments('不能引用本工序自己的输出。查看正文用 lookup_record，修改已有记录用 request_change')
                if not any((r['stage'],r['key'])==(stage,key) for r in refs):
                    path = shared_graph.cycle(shared_graph.graph(heads,refs),stage,key,head['owner'])
                    if path:
                        raise ValueError('引用会形成循环，未保存。请核对依赖路径 '+path)
                db.execute('INSERT OR REPLACE INTO refs VALUES(?,?,?,?)',(stage,key,head['version'],evidence))
                refs = [r for r in refs if (r['stage'],r['key'])!=(stage,key)]
                refs.append(dict(stage=stage,key=key,version=head['version']))
                result={'cited':key,'version':head['version']}
            else:
                if turn_id:
                    # Same transaction as the proposal. A resumed frame must not create
                    # a second candidate if the previous receipt failed to reach it.
                    db.execute('''CREATE TABLE IF NOT EXISTS turn_proposals(
                        turn TEXT, stage TEXT, key TEXT, base INTEGER, change_id TEXT,
                        PRIMARY KEY(turn, stage, key, base))''')
                    slot = turn_id, stage, key, head['version']
                    prior = db.execute('''SELECT change_id FROM turn_proposals
                        WHERE turn=? AND stage=? AND key=? AND base=?''',slot).fetchone()
                    if prior:
                        raise ValueError('本轮同一基版已经提交提案 '+prior[0]+'，未重复提交')
                value, reason = text(args,'value'), text(args,'reason')
                diff = record_changes.difference(head,dict(value=value,evidence=evidence))
                only = (revision or {}).get('only')
                if only=='依据' and diff['body_changed'] or only=='正文' and diff['evidence_changed']:
                    raise InvalidArguments(f'用户只要求修改{only}，请保留另一项原文。')
                if revision and revision.get('require_body') and not diff['body_changed']:
                    raise InvalidArguments('用户要求修改正文，候选正文与基版相同。请核对原文后提交完整新正文。')
                result = dict(key=key, base=head['version'], difference=diff)
                if not (diff['body_changed'] or diff['evidence_changed']):
                    return dict(result,status='unchanged')
                cid = uuid4().hex[:16]
                db.execute('INSERT INTO changes VALUES(?,?,?,?,?,?,?,?,?)',
                           (cid,stage,key,head['version'],value,reason,evidence,'proposed','[]'))
                if turn_id:
                    db.execute('INSERT INTO turn_proposals VALUES(?,?,?,?,?)',(*slot,cid))
                result.update(id=cid,status='proposed',target_version=head['version']+1)
        elif action == 'resolve_cycle':
            from reda.core import security
            security.deny_if(stage!='project' or security.ACTIVE.get() is not None, '仅限用户在项目共享需求中确认解除历史循环引用')
            result = shared_graph.resolve(db,heads,refs,changes,args,text(args,'reason'))
        elif action == 'decide_change':
            c=next((c for c in changes if c['id']==args.get('id')),None)
            if stage!='project' or not c or c['status']!='proposed':raise ValueError('无待决定的变更')
            accepted=args.get('accept'); reason=text(args,'reason')
            if type(accepted) is not bool:raise ValueError('需要明确的变更决定')
            affected=[];status='rejected'
            if accepted:
                head=heads[c['key']];key=c['key']
                if head['version']!=c['base']:raise ValueError('提案依据的版本已过期')
                db.execute('INSERT INTO records VALUES(?,?,?,?,?)',(key,c['base']+1,head['owner'],c['value'],c['evidence']))
                export_owner = head['owner']
                affected = shared_graph.affected(key,heads,refs)
                status='review'
            db.execute('UPDATE changes SET status=?,affected=? WHERE id=?',(status,json.dumps(affected),c['id']))
            result={'id':c['id'],'status':status,'affected':affected,'reason':reason}
            if accepted:
                result.update(key=key,version=c['base']+1,difference=record_changes.difference(head,c))
        elif action=='review_output':
            c=next((c for c in changes if c['id']==args.get('id') and c['status']=='review'),None)
            if not c or [stage,key] not in c['pending']:raise ValueError('没有对应的待复核项')
            owner=heads[key]['owner']
            if any(s==owner for s,k in c['pending']):raise ValueError('上游尚未复核')
            if not any(r['stage']==stage and r['key']==key and r['version']==heads[key]['version'] for r in refs):raise ValueError('先引用当前生效版本')
            db.execute('INSERT INTO reviews VALUES(?,?,?,?)',(c['id'],stage,key,text(args,'evidence')))
            c['pending'].remove([stage,key])
            result={'id':c['id'],'pending':c['pending'],'resume_at':c['origin']}
        elif action=='resume_change':
            c=next((c for c in changes if c['id']==args.get('id')),None)
            if not c or c['status']!='review' or c['origin']!=stage or c['pending']:raise ValueError('须由发起工序在复核完成后恢复')
            if desktop:
                from reda.core.locks import writer
                exports.enter_context(writer(project))
                head = heads[c['key']]
                require(not c['affected'] and args['key']==c['key'] and type(args['version']) is int
                        and head['version']==args['version']==c['base']+1, '变更已过期或涉及下游复核')
                require(record_changes.export_status(project,db,head['owner']).get('export_verified'),
                        '当前草稿与生效记录不一致，请先核对')
            text(args,'evidence')
            db.execute("UPDATE changes SET status='closed' WHERE id=?",(c['id'],))
            result={'id':c['id'],'status':'closed','resume_at':stage}
        else:raise ValueError('未知共享记录操作')
        if export_owner:
            result['draft'] = exports.enter_context(shared_drafts.publish(project, db, export_owner, heads))
        db.execute('INSERT INTO events(stage,action,body) VALUES(?,?,?)',(stage,action,json.dumps(dict(args=args,result=result),ensure_ascii=False)))
    # Advance only the caller's own committed edit, never a subsequent writer's view.
    if basis is not None and action in ('cite_record','review_output'):
        basis[0][stage] = _versions(stage,versions,refs,changes)
    return result

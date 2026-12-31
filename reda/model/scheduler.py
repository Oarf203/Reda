"""Project-local DAG for read-only jobs. Stage checks and approvals stay independent.

Each batch member points at its current attempt. A waiting node reserves an ID
but has no job or dispatch until its dependencies finish. Keep old attempt IDs
so an explicit retry can never detach an obsolete job from its input checks.
"""
from contextlib import closing
import json
from uuid import uuid4

from reda.core import security
from reda.core.arguments import InvalidArguments
from reda.core.digest import policy_digest
from reda.core.jsonio import parse_json
from reda.core.locks import Busy
from reda.core.preferences import preferences
from reda.model import batches
from reda.model.thread_store import ACTIVE, connection
from reda.ops.workspace import EngineeringSnapshot, SnapshotChanged
from reda.pipeline import shared, stages


def _install(db):
    batches.install(db)
    db.execute('''CREATE TABLE IF NOT EXISTS stage_attempts(
        id TEXT PRIMARY KEY, epoch INTEGER NOT NULL, task TEXT NOT NULL,
        provider TEXT NOT NULL, sources TEXT)''')


def scheduled(db, job_id):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stage_attempts'").fetchone():
        return False
    return bool(db.execute('SELECT 1 FROM stage_attempts WHERE id=?',(job_id,)).fetchone())


def _enabled(project):
    if {'schedule_stages','delegate_background'}.intersection(preferences(project,'project')['disabled']):
        raise security.AccessDenied('工序调度或后台派工已停用')


def _digest(directory, tasks):
    # Deliberately disjoint from delegate_parallel's immutable input digest.
    return policy_digest(['schedule_stages', directory, tasks])


def _graph(directory, tasks):
    """Project the live order onto the requested stages, retaining the fork/join."""
    chosen = {directory[n][0]:n for n in tasks}
    layers = []
    for key,_ in directory.values():
        # Independent read-only research and architecture probes may share
        # a layer only when no requirements task was requested. A full batch
        # always runs research -> requirements -> architecture in that order.
        if key=='P0' and key not in chosen and layers and layers[-1]==['P1']:
            continue
        if key=='P2' and layers and layers[-1]==['P1']:
            layers[-1].append(key)
        else:
            layers.append([key])
    previous, graph = [], {}
    for layer in layers:
        selected = [k for k in layer if k in chosen]
        for key in selected:
            graph[key] = dict(number=chosen[key], parents=previous,
                              after=[chosen[k] for k in previous])
        if selected:
            previous = selected
    return graph


def _versions(project, graph, files=None):
    """Pin the stage, its declared files, shared references and upstream inputs."""
    versions = {}
    for key,node in graph.items():
        state = stages.read_stage(project,key)
        if state['id']!=key or state['status'] in ('skipped','running','checking'):
            raise ValueError(f"{node['number']} 已跳过、正在检查或记录不匹配")
        view = shared.operate(project,key)
        versions_in, pending = shared.input_versions(view,key)
        facts = sorted((r['key'],r['version']) for r in view.get('facts',[]))
        if pending:
            raise ValueError(f"{node['number']} 共享输入待复核")
        signature = batches.signature(project,key,files.get(key) if files else None)
        versions[key] = policy_digest([signature,state,versions_in,facts,
                                       [versions[k] for k in node['parents']]])
    return versions


def _members(db, batch):
    return {r['target']:dict(r) for r in db.execute('''
        SELECT m.*,a.epoch,a.task,a.provider,a.sources,j.state,d.result,d.delivered
        FROM batch_members m JOIN stage_attempts a USING(id)
        LEFT JOIN jobs j USING(id) LEFT JOIN dispatches d USING(id)
        WHERE m.batch=?''',(batch,))}


def _bind(db, batch, target, version, epoch, task, provider):
    identifier = uuid4().hex
    from . import team_budget
    team_budget.bind(db,identifier)
    db.execute('INSERT INTO stage_attempts VALUES(?,?,?,?,NULL)',(identifier,epoch,task,provider))
    db.execute('''INSERT INTO batch_members VALUES(?,?,?,?)
                  ON CONFLICT(batch,target) DO UPDATE SET id=excluded.id,inputs=excluded.inputs''',
               (batch,target,identifier,version))
    return identifier


def _load(db, project, identifier):
    _enabled(project)
    row = db.execute('''SELECT batch,digest FROM batch_members JOIN job_batches USING(batch)
                        WHERE id=?''',(identifier,)).fetchone()
    if not row:
        raise ValueError('任务已被新版本替代，请核对最新批次')
    members = _members(db,row['batch'])
    directory = stages.catalog.directory(project)
    tasks = {n:members[k]['task'] for n,(k,_) in directory.items() if k in members}
    if len(tasks)!=len(members) or row['digest']!=_digest(directory,tasks):
        raise ValueError('调度目录或任务已变化，请使用新批次')
    return _graph(directory,tasks), members


def _ancestors(graph, target):
    required = {target}
    for key in reversed(graph):
        if key in required:
            required.update(graph[key]['parents'])
    return {k:v for k,v in graph.items() if k in required}


def _sources_current(project, row):
    if not row['sources']:
        return False
    sources = json.loads(row['sources'])
    snapshot = EngineeringSnapshot(project)
    for key,version in sources.get('records',{}).items():
        snapshot.pin_record(key,version)
    for name,digest in sources['files'].items():
        if security.safe_path(project,name)!=project.resolve()/name:
            return False
        snapshot.pin_input(name,digest)
    for stage,version in sources.get('board_selections',{}).items():
        snapshot.pin_selection(stage,version)
    if sources['boards'] is not None and sorted(snapshot.board_files())!=sources['boards']:
        return False
    try:
        snapshot.validate()
    except SnapshotChanged:
        return False
    return True


def _current(project, target, graph, members, files=None):
    subset = _ancestors(graph,target)
    versions = _versions(project,subset,{target:files})
    for key in subset:
        row = members[key]
        if row['inputs']!=versions[key]:
            raise ValueError('工序或上游输入已变化，请重新提交调度')
        if key!=target and (row['state']!='done' or row['delivered'] is None or
                            not _sources_current(project,row)):
            raise ValueError('前置分析尚未完成或已失效')


class _Snapshot(EngineeringSnapshot):
    """Include even missing registered inputs and upstream revisions during inference."""
    def __init__(self, db, project, target, graph, members):
        super().__init__(project)
        self.db = db
        self.target, self.graph, self.members = target, graph, members
        self.saved = None

    def validate(self):
        super().validate()
        try:
            _enabled(self.project)
            _current(self.project,self.target,self.graph,self.members)
        except (ValueError,OSError) as exc:
            self.stale = True
            raise SnapshotChanged() from exc
        # Save any additional sources read by board_query before the conversation
        # commits 'done', so a simultaneous resubmit never sees an unpinned result.
        pins = json.dumps(dict(files=self.sources,records=self.record_heads,board_selections=self.selections,
                               boards=sorted(self.files) if self.all_boards else None))
        if pins != self.saved:
            with self.db:
                self.db.execute('UPDATE stage_attempts SET sources=? WHERE id=?',
                                (pins,self.members[self.target]['id']))
            self.saved = pins


def snapshot(db, project, identifier, job, files):
    graph, members = _load(db,project,identifier)
    target = job['target']
    row = members[target]
    if (row['id'],row['task'],row['provider'])!=(identifier,job['task'],job['provider']):
        raise ValueError('调度任务不匹配')
    # Policy epochs can survive unrelated edits. Check the target as well
    # as the project before entering the stage conversation.
    with security.session(project,target):
        security.ensure(row['epoch'])
    _current(project,target,graph,members,files)
    result = _Snapshot(db,project,target,graph,members)
    result.validate()
    return result


def _prepare(db, project, batch, graph, versions, tasks, providers, epoch):
    prior = _members(db,batch)
    invalid = set()
    for key,node in graph.items():
        row = prior.get(key)
        if row:
            stale = row['inputs']!=versions[key] or not invalid.isdisjoint(node['parents'])
            if row['state']=='done':
                stale = stale or row['delivered'] is None or not _sources_current(project,row)
            if row['state'] in ACTIVE:
                if stale:
                    raise Busy('旧版分析尚在执行，请等待完成或取消后重新调度')
                if row['epoch']!=epoch:
                    with security.session(project,key):
                        security.ensure(row['epoch'])
                continue
            if row['state'] in ('cancelled','rejected','expired') or (not stale and row['state']=='done'):
                continue
            if row['state'] is None:
                # No dispatch has used this reservation. Refresh it in place
                # instead of accumulating an orphan on every status check.
                db.execute('UPDATE stage_attempts SET provider=?,epoch=? WHERE id=?',
                           (providers[key],epoch,row['id']))
                db.execute('UPDATE batch_members SET inputs=? WHERE id=?',(versions[key],row['id']))
                continue
        invalid.add(key)
        _bind(db,batch,key,versions[key],epoch,tasks[node['number']],providers[key])
    return _members(db,batch)


def _dispatch(db, project, batch, graph, members, queue, launch):
    """Claim ready nodes under the same writer transaction as the dependency read."""
    items, jobs, done, starts = [], [], set(), []
    for key,node in graph.items():
        row = members[key]
        pending = [graph[k]['number'] for k in node['parents'] if k not in done]
        item = dict(number=node['number'],target=key,after=node['after'],status='waiting')
        items.append(item)
        if pending:
            item['waiting_for'] = pending
            continue
        if row['state']:
            state = row['state']
            if state=='done':
                done.add(key)
            item.update(id=row['id'],state=state,status=state,reused=True)
            jobs.append(dict(id=row['id'],target=key,state=state,reused=True))
            continue
        try:
            _current(project,key,graph,members)
            with security.session(project,key):
                job = queue(db,row['id'],key,row['task'],row['provider'],row['epoch'],project=project)
        except Busy as exc:
            item.update(status='blocked',reason=str(exc)[:200])
            continue
        jobs.append(job)
        item.update(status='queued',id=row['id'],state='queued')
        starts.append((item,job))
    db.commit()
    for item,job in starts:
        try:
            launch(db,project,job['id'])
        except OSError as exc:
            item.update(status='failed',state='failed',reason=str(exc)[:200])
            job['state'] = 'failed'
    active = any(r['status'] in ('queued','running') for r in items)
    blocked = any(r['status'] in ('blocked','failed','approval_required','ready_to_resume',
                                  'rejected','expired','cancelled','interrupted')
                  for r in items)
    if blocked:
        state = 'partial' if active or done else 'blocked'
    elif len(done)==len(graph):
        state = 'done'
    else:
        state = 'queued' if starts else 'existing'
    layers = []
    for item in items:
        if not layers or item['after']==layers[-1]:
            layers.append([])
        layers[-1].append(item['number'])
    return dict(state=state,batch=batch,scope='analysis',authorized=False,verification='UNVERIFIED',
                layers=layers,items=items,jobs=jobs)


def submit(project, tasks, directory, batch, *, provider, reconcile, queue, launch):
    active = security.ACTIVE.get()
    if active and (security.key(active[0])!=security.key(project) or active[1]!='project'):
        raise security.AccessDenied('只能由本项目主代理调度工序')
    _enabled(project)
    if isinstance(tasks,str):
        try:
            tasks = parse_json(tasks)
        except ValueError as exc:
            raise InvalidArguments('tasks 必须为无重复键的 JSON 对象') from exc
    current = stages.catalog.directory(project)
    if (not isinstance(tasks,dict) or not 1<=len(tasks)<=16 or directory!=current or
            any(n not in directory or not isinstance(t,str) or not t.strip() or len(t)>8000
                for n,t in tasks.items())):
        raise InvalidArguments('需要当前目录中 1–16 个不同工序编号和任务')
    from .review_status import validate_assignment
    for task in tasks.values():
        validate_assignment(task,directory)
    requested = batch
    batch = batches.batch_name(batch)
    graph = _graph(current,tasks)
    with security.session(project,'project'), security.guard(
            project,'project','dispatch','schedule_stages',
            dict(tasks=tasks,batch=requested,directory=directory)) as epoch:
        for key,node in graph.items():
            number = node['number']
            security.authorize(project,key,'dispatch','delegate_background',
                               dict(stage=number,task=tasks[number]))
        providers = {k:provider(project,k) for k in graph}
        versions = _versions(project,graph)
        with closing(connection(project)) as db, db:
            _install(db)
            db.execute('BEGIN IMMEDIATE')
            security.ensure(epoch)
            if directory!=stages.catalog.directory(project):
                raise ValueError('工序目录已变化，请刷新后重新调度')
            batches.reserve(db,batch,_digest(directory,tasks))
            ids = {r[0] for r in db.execute('SELECT id FROM batch_members WHERE batch=?',(batch,))}
            reconcile(db,project,members=ids)
            members = _prepare(db,project,batch,graph,versions,tasks,providers,epoch)
            return _dispatch(db,project,batch,graph,members,queue,launch)


def advance(db, project, identifier, queue, launch):
    """Only a successful worker can wake pending siblings or successors. Never retry here."""
    with security.session(project,'project'), db:
        db.execute('BEGIN IMMEDIATE')
        current = db.execute('''SELECT batch FROM batch_members JOIN jobs USING(id)
                                WHERE id=? AND state='done' ''',(identifier,)).fetchone()
        if not current:
            return
        graph, members = _load(db,project,identifier)
        _dispatch(db,project,current['batch'],graph,members,queue,launch)


def retry(db, project, job, queue, launch):
    """Explicit UI retry keeps the original approval root, but claims a new attempt."""
    graph, members = _load(db,project,job['id'])
    key = job['target']
    row = members[key]
    active = security.ACTIVE.get()
    if active and (security.key(active[0])!=security.key(project) or
                   (active[1]!='project' and (active[1]!=key or 'project' not in active[4]))):
        raise security.AccessDenied('派工身份不匹配')
    security.ensure(row['epoch'])
    _current(project,key,graph,members)
    number = graph[key]['number']
    security.authorize(project,key,'dispatch','delegate_background',dict(stage=number,task=row['task']))
    identifier = _bind(db,row['batch'],key,row['inputs'],row['epoch'],row['task'],row['provider'])
    result = queue(db,identifier,key,row['task'],row['provider'],row['epoch'],job['id'],project=project)
    db.commit()
    launch(db,project,identifier)
    return result

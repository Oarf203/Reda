"""Offline scenarios against the real tool registry, dispatcher and evidence readers."""
import codecs
import hashlib
import json
import threading
from unittest.mock import patch

from reda.core import security
from reda.model import adapters, library, native, orchestrator, recall, stage_tools
from reda.model.pages import Pages
from reda.model.tool_registry import InvalidArguments
from reda.ops import workspace
from reda.ops.edit_journal import PendingEdit
from reda.pipeline import stages


LAYOUT = 'placement.json'
REVIEW = 'reviews/P6.json'
READ = ('read_input', {'file':LAYOUT})
QUERY = ('board_query', {'query':'J0.1'})
MISS = ('board_query', {'query':'ABSENT'})
MOVE = ('move_candidate', dict(manifest='engineering/demo/demo.eprj3',ref='J0',x=10,y=12))
PUBLISH = ('publish_record', dict(key='CHIP',value='demo',evidence='fixture'))


def pcb(count=1, part='sample'):
    rows = [('DOCHEAD','',dict(docType='PCB'))]
    for i in range(count):
        ref = f'J{i}'
        rows.extend([('COMPONENT',ref,dict(x=i,y=2,angle=0,layerId=1)),
                     ('ATTR','d'+ref,dict(parentId=ref,key='Designator',value=ref)),
                     ('ATTR','m'+ref,dict(parentId=ref,key='Manufacturer Part',value=part)),
                     ('PAD_NET',json.dumps(['PAD_NET',ref,'1','pad']),dict(padNet='BUS'))])
    return '\n'.join(json.dumps(dict(type=t,id=k))+'||'+json.dumps(body)+'|' for t,k,body in rows)


def call(key,name,args):
    return dict(id=key,type='function',function=dict(name=name,arguments=json.dumps(args)))


def rejected(fn, error=ValueError):
    try:
        fn()
    except error:
        return True
    return False


def status(step):
    return step.get('code',step['status'])


class Turn:
    def __init__(self, project):
        self.project = project
        self.rounds = []
        self.metrics = {}

    def run(self, *batches, stage='P6', readonly=False, on_round=None, text=False, **options):
        def infer(ctx,guide):
            i = len(self.rounds)
            self.rounds.append(ctx)
            if on_round:
                on_round(i,ctx)
            if i>=len(batches):
                return dict(answer='fixture-final')
            batch = batches[i](ctx) if callable(batches[i]) else batches[i]
            if text:
                (name,args), = batch
                return dict(answer=json.dumps(dict(tool=name,args=args)))
            ids = [call(f'c{n+1+i*4}',*item) for n,item in enumerate(batch)]
            return dict(answer='',calls=batch,assistant=dict(role='assistant',tool_calls=ids))

        profile = dict(tool_mode='text' if text else 'native',batch_reads=True,**options)
        result = orchestrator.respond(self.project,stage,{},infer,None,readonly=readonly,profile=profile)
        self.steps = result.get('steps',[])
        self.metrics.update(rounds=len(self.rounds),attempts=sum(s['attempts'] for s in self.steps))
        return result

    @property
    def statuses(self):
        return [status(s) for s in self.steps]

    @property
    def wire(self):
        return self.rounds[-1]['_wire']

    @property
    def allowed(self):
        return self.rounds[0]['_allowed']


def selection(key,t):
    if key=='S1':
        t.run(stage='project')
        names = set(t.allowed)
        return dict(dispatch={'delegate','delegate_background'}<=names,
                    stage_tools=bool(names & {'board_query','read_input','move_candidate'}),probe='reda_probe' in names)
    if key in ('S2','S3'):
        catalogs = {s:stage_tools.catalog(s,t.project)['tools'] for s in stages.IDS}
        def owners(name):
            return [s for s,names in catalogs.items() if name in names]
        if key=='S2':
            return dict(stages=len(catalogs),move=owners('move_candidate'),dispatch=owners('delegate'),probe=owners('reda_probe'))
        return dict(netlist=owners('check_netlist'),drc=owners('check_drc'),
                    one_checker=all(sum(n.startswith('check_') for n in names)==1 for names in catalogs.values()))
    t.run(data_scope='stage')
    if key=='S4':
        return dict(remote_only=sorted(set(t.allowed)&{'memory_search','delegate','delegate_background'}),
                    query='board_query' in t.allowed,read='read_input' in t.allowed)
    inputs = t.rounds[0]['capabilities']['inputs']
    schema = native.definitions(['read_input'],{},inputs=inputs)[0]['function']['parameters']
    files = schema['properties']['file']['enum']
    return dict(same=files==inputs,layout=LAYOUT in files,other_stage='checks/voltage.json' in files)


def arguments(key,t):
    tools = native.definitions(['board_query','move_candidate'],{})
    a,b = call('a',*QUERY),call('b',*MISS)
    if key=='A1':
        raw = '{"query":"J0","query":"J1"}'
        a['function']['arguments'] = raw
        return dict(native_rejected=rejected(lambda:native.parse([a],tools)),
                    text_rejected=rejected(lambda:stage_tools.request_from('{"tool":"board_query","args":'+raw+'}')))
    if key=='A2':
        with patch.object(stage_tools,'execute') as execute,patch.object(recall,'retrieve') as retrieve:
            t.run([('memory_search',dict(kind='turns',offset=-1))],[('lookup_record',dict(key='x',version=True))],
                  [('shared_status',dict(extra='x'))],text=True)
        return dict(rejected=t.statuses.count('invalid_arguments'),executions=execute.call_count+retrieve.call_count)
    if key in ('A3','A4'):
        b = dict(b,id='a') if key=='A3' else call('b',*MOVE)
        return dict(rejected=rejected(lambda:native.parse_batch([a,b],tools,4)))
    def proposal(args):
        return native.parse_batch([call('a','board_query',args)],tools,1,allow_read_correction=True)
    with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
        t.run(proposal({'query':7}),proposal(QUERY[1]))
    return dict(statuses=t.statuses,executions=execute.call_count,net=t.steps[-1]['result']['boards'][0]['matches'][0]['net'])


def dispatch(key,t):
    if key=='D3':
        with patch.object(workspace,'_read_index',wraps=workspace._read_index) as load:
            t.run([QUERY,MISS])
        return dict(parallel=any(s.get('parallel') for s in t.steps),loads=load.call_count,statuses=t.statuses)
    if key=='D5':
        with patch.object(stage_tools,'execute') as execute:
            result = t.run([QUERY,MISS],max_tools=1)
        return dict(executions=execute.call_count,budget_stop='额度不足' in result['answer'])
    batch = [READ,('read_input',dict(file=REVIEW))]
    if key=='D4':
        batch = [QUERY,batch[0],('board_query',dict(query='BUS')),batch[1]]
    barrier = threading.Barrier(2,timeout=5)
    second = threading.Event()
    lock = threading.Lock()
    active = peak = 0
    identities,finished = [],[]
    original = stage_tools._execute

    def observe(project,stage,name,args,snapshot):
        nonlocal active,peak
        with lock:
            active += 1
            peak = max(peak,active)
            identities.append(security.ACTIVE.get())
        try:
            barrier.wait()
            if key=='D2' and args['file']==LAYOUT and not second.wait(5):
                raise RuntimeError('second read did not finish')
            value = original(project,stage,name,args,snapshot)
            if key=='D2':
                finished.append(value['excerpt'])
                second.set()
            return value
        finally:
            with lock:
                active -= 1

    with security.session(t.project,'P6','fixture'),patch.object(stage_tools,'_execute',side_effect=observe):
        identity = security.ACTIVE.get()
        t.run(batch)
    if key=='D2':
        return dict(finished=finished,results=[[m['tool_call_id'],json.loads(m['content'])['excerpt']] for m in t.wire[1:]])
    result = dict(peak=peak,completed=t.statuses.count('completed'))
    if key=='D1':
        return dict(result,identity=identities==[identity,identity])
    return dict(result,paired=sum(bool(s.get('parallel')) for s in t.steps))


def version(key,t):
    file = t.project/'demo.epcb2'
    if key in ('V1','V2'):
        layout = t.project/LAYOUT
        layout.write_bytes(b'a'*6000)
        def change(i,ctx):
            if i==1:
                if key=='V1': file.write_text(pcb(2))
                else: layout.write_bytes(b'a'*5999+b'b')
        result = t.run([QUERY] if key=='V1' else [QUERY,READ],on_round=change)
        return dict(reason=result.get('reason'),statuses=t.statuses,old_answer='fixture-final' in result['answer'])
    snapshot = workspace.EngineeringSnapshot(t.project)
    args = dict(query='BUS',board_file=file.name if key=='V4' else '')
    before = snapshot.query(**args)
    def invalid():
        return rejected(snapshot.validate,workspace.SnapshotChanged)
    if key=='V5':
        original = file.read_bytes()
        file.write_text(pcb(2))
        count = int(invalid())
        file.write_bytes(original)
        return dict(invalidations=count+invalid(),fresh_valid=bool(workspace.index(t.project,'BUS')['boards']))
    (t.project/'second.epcb2').write_text(pcb(2))
    if key=='V3': return dict(invalidated=invalid())
    return dict(valid=not invalid(),same=before==snapshot.query(**args))


def recovery(key,t):
    if key=='R5':
        with patch.object(workspace,'move',side_effect=PendingEdit('fixture-17','timeout')) as move:
            result = t.run([MOVE])
        return dict(writes=move.call_count,reason=result.get('reason'),rounds=len(t.rounds),
                    operation=t.steps[0]['result'].get('operation_id'))
    if key=='R3':
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            t.run([('read_input',dict(file='checks/placement.json'))])
        return dict(executions=execute.call_count,status=t.statuses[0])
    original = stage_tools.execute
    def fault(*args,**kwargs):
        if key=='R2' or (key=='R4' and args[2]=='board_query') or (key=='R1' and execute.call_count==1):
            raise TimeoutError('fixture')
        return original(*args,**kwargs)
    with patch.object(stage_tools,'execute',side_effect=fault) as execute:
        t.run([QUERY,READ] if key=='R4' else [QUERY],max_tools=2)
    if key=='R4':
        return dict(executions=execute.call_count,statuses=t.statuses,attempts=[s['attempts'] for s in t.steps])
    result = dict(executions=execute.call_count,attempts=t.steps[0]['attempts'],status=t.statuses[0])
    if key=='R1': result['retry'] = t.steps[0].get('retry_reason')
    return result


def pagination(key,t):
    part = '料号\\"甲'*970 if key=='P4' else 'demo'
    (t.project/'demo.epcb2').write_text(pcb(1 if key=='P4' else 86,part))
    pages = Pages()
    snapshot = workspace.EngineeringSnapshot(t.project)
    name = 'read_input' if key=='P3' else 'board_query'
    args = dict(file=LAYOUT) if key=='P3' else dict(query='BUS')
    field = dict(P1='matches',P2='related',P3='excerpt',P4='links',P5='matches')[key]
    def read(cursor=None,stage='P6',session=pages,**other):
        params = {**args,**other}
        if cursor: params['cursor'] = cursor
        result = stage_tools.execute(t.project,stage,name,params,pages=session,snapshot=snapshot)
        snapshot.validate()
        if len(json.dumps(result,ensure_ascii=False))>2100:
            raise ValueError('receipt too large')
        return result
    if key=='P3':
        source = codecs.BOM_UTF8 + ('中文𠀀\\"\n'*1000).encode()
        (t.project/LAYOUT).write_bytes(source)
    with patch.object(workspace,'_lookup',wraps=workspace._lookup) as lookup:
        results = [read()]
        if key=='P5':
            cursor = results[0]['next'][field]
            wrong = [dict(query='J1'),dict(stage='P4'),dict(session=Pages())]
            return dict(rejected=sum(rejected(lambda:read(cursor,**kw),InvalidArguments) for kw in wrong),
                        original_valid=read(cursor)['page']['field']==field)
        seen = set()
        while cursor := results[-1].get('next',{}).get(field):
            if cursor in seen or len(seen)>=63: raise RuntimeError('pagination stalled')
            seen.add(cursor)
            results.append(read(cursor))
    t.metrics['pages'] = len(results)
    if key=='P3':
        reconstructed = codecs.BOM_UTF8+''.join(r['excerpt'] for r in results).encode()
        contiguous = results[0]['start_byte']==3 and results[-1]['end_byte']==len(source) and all(
            p['end_byte']==q['start_byte'] for p,q in zip(results,results[1:]))
        return dict(exact=source==reconstructed,contiguous=contiguous,paged=bool(seen),
                    same_digest=all(r['sha256']==hashlib.sha256(source).hexdigest() for r in results))
    if key=='P4':
        fragments = [r['fragment'] for r in results if 'fragment' in r]
        raw = ''
        progress = True
        for f in fragments:
            progress &= bool(f['text']) and f['offset']==len(raw)
            raw += f['text']
        return dict(exact=json.loads(raw)['pcb']['mpn']==part,progress=progress,fragments=len(fragments)>1)
    values = [v for r in results for v in r['boards'][0][field]]
    refs = [f'J{i}' for i in range(86)]
    if key=='P1':
        return dict(count=len(values),ordered=[v['ref'] for v in values]==refs,lookups=lookup.call_count,paged=bool(seen))
    return dict(count=len(values),unique=len(set(values)),exact=set(values)==set(refs),paged=bool(seen))


def size(value):
    return len(json.dumps(value,ensure_ascii=False))


def context(key,t):
    if key=='C5':
        with patch.object(stage_tools,'execute') as execute:
            result = t.run([QUERY],max_tokens_total=100)
        return dict(executions=execute.call_count,stopped='未上报完整用量' in result['answer'])
    if key=='C4':
        with patch.object(stage_tools,'execute',return_value={'data':'\\"'*6000}):
            t.run([('shared_status',{})])
        raw = t.wire[-1]['content']
        value = json.loads(raw)
        return dict(valid=bool(value.get('excerpt')),bounded=len(raw)<=2200,truncated=value.get('truncated'))
    source = '0123456789'*2000
    (t.project/LAYOUT).write_text(source)
    if key=='C3':
        t.run([READ],text=True)
        last = t.rounds[-1]
        raw = recall.encode_context(dict(last,evidence='x'*20000,shared={'records':['x'*8000]},handoff='a'*3000))
        value = json.loads(raw)['receipts'][0]['result']
        return dict(complete=value==t.steps[0]['result'],bounded=len(raw)<=10000,next_page=bool(value['next']['excerpt']))
    def follow(ctx):
        value = json.loads(ctx['_wire'][-1]['content'])
        return [('read_input',dict(file=LAYOUT,cursor=value['next']['excerpt']))]
    t.run([READ],*([follow]*7),max_tools=8)
    wire = t.wire
    if key=='C1':
        full = list(wire)
        for i,s in enumerate(t.steps):
            full[i*2+1] = dict(full[i*2+1],content=json.dumps(s['result'],ensure_ascii=False))
        before = sum(size(full[:len(ctx['_wire'])]) for ctx in t.rounds)
        after = sum(size(ctx['_wire']) for ctx in t.rounds)
        t.metrics.update(full_chars=before,sent_chars=after,saved_pct=round(100*(1-after/before),2))
        data = ''.join(s['result']['excerpt'] for s in t.steps)
        return dict(saved_30pct=after<=before*.7,local_intact=bool(data) and data==source[:t.steps[-1]['result']['end_byte']],
                    recent_intact=wire[-4:]==full[-4:],pages=len(t.steps))
    payload = dict(model='offline',messages=[dict(role='system',content='test'),*wire])
    def body(protocol):
        return adapters.prepare(dict(protocol=protocol),payload,'')[2]
    chat = body('chat')['messages'][1:]
    responses = [m for m in body('responses')['input'] if m.get('role')!='system']
    messages = body('messages')['messages']
    expected = [(f'c{4*i+1}',r['content']) for i,r in enumerate(wire[1::2])]
    ids = [k for k,_ in expected]
    return dict(chat=[m['tool_calls'][0]['id'] for m in chat[::2]]==ids and
                     [(m['tool_call_id'],m['content']) for m in chat[1::2]]==expected,
                responses=[m['call_id'] for m in responses[::2]]==ids and
                          [(m['call_id'],m['output']) for m in responses[1::2]]==expected,
                messages=[m['content'][0]['id'] for m in messages[::2]]==ids and
                         [(m['content'][0]['tool_use_id'],m['content'][0]['content']) for m in messages[1::2]]==expected,
                compressed=len(expected)==8 and json.loads(wire[1]['content']).get('abridged') is True)


def permissions(key,t):
    if key=='G5':
        with security.session(t.project,'P6'),patch.object(stage_tools,'_execute') as write:
            result = t.run([PUBLISH])
            approvals = security.manage(t.project,'P6','security_view',{})['approvals']
        return dict(reason=result.get('reason'),rounds=len(t.rounds),pending=sum(a['state']=='pending' for a in approvals),writes=write.call_count)
    with patch.object(stage_tools,'execute') as execute:
        if key=='G1':
            t.run([QUERY],data_scope='question')
            return dict(exposed=t.allowed,executions=execute.call_count)
        if key=='G2':
            t.run([PUBLISH],readonly=True)
            return dict(advertised=PUBLISH[0] in t.allowed,executions=execute.call_count,status=t.statuses[0])
        if key=='G3':
            def disable(i,ctx):
                if not i: library.manage(t.project,'P6',dict(action='set',skills=[],disabled=['board_query']))
            t.run([QUERY],on_round=disable)
            return dict(executions=execute.call_count,status=t.statuses[0],removed='board_query' not in t.rounds[-1]['_allowed'])
        security.manage(t.project,'project','security_policy',dict(mode='read'))
        with security.session(t.project,'project'),security.session(t.project,'P6'):
            t.run([MOVE])
        return dict(move=MOVE[0] in t.allowed,check='check_review' in t.allowed,query=QUERY[0] in t.allowed,
                    executions=execute.call_count,status=t.statuses[0])


HANDLERS = dict(S=selection,A=arguments,D=dispatch,V=version,R=recovery,P=pagination,C=context,G=permissions)

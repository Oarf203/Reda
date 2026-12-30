"""One read-only hop from a transcript turn or a dispatch. Never infer causality from text."""
from . import turn_history as history, turn_evidence as evidence

LIMIT = 32
LEGACY_SCAN = 2048


class Trace:
    def __init__(self, project, db, stage):
        self.project, self.db, self.stage = project, db, stage
        self.allowed = history.readable_stages(project, stage)
        self.schema = history.tables(db)
        self.warnings = set()
        self.cache = {}
        self.floors = {}

    def candidates(self, stage, kind, key):
        """Use the write-time index plus bounded, exact candidate checks for legacy rows."""
        db = self.db
        source = 'turn_tools' if kind == 'sent' else 'turn_outcomes'
        if source not in self.schema:
            return []
        indexed = 'turn_refs' in self.schema
        ids = []
        if indexed:
            ids = [row[0] for row in db.execute("""SELECT r.turn_id FROM turn_refs r
                   JOIN turns t ON t.id=r.turn_id WHERE r.kind=? AND r.ref=? AND t.stage=?
                   ORDER BY r.turn_id DESC LIMIT ?""", (kind, str(key), stage, LIMIT+1))]
        old = """AND NOT EXISTS (SELECT 1 FROM turn_refs i WHERE i.kind='indexed'
                 AND i.ref='' AND i.turn_id=t.id)""" if indexed else ''
        if stage not in self.floors:
            floor = db.execute(f"""SELECT t.id FROM turns t WHERE t.stage=? {old}
                                ORDER BY t.id DESC LIMIT 1 OFFSET ?""", (stage, LEGACY_SCAN)).fetchone()
            self.floors[stage] = floor[0] if floor else 0
        if self.floors[stage]:
            self.warnings.add('partial')
        if kind=='continuation':
            test = ' OR '.join(f"json_extract(s.data,'$.{k}')=:key" for k in evidence.PARENTS)
            test = f'CASE WHEN json_valid(s.data) THEN ({test}) END'
        else:
            test = 'instr(s.data,:key)>0'
        # Narrow by stable stage and ID first. Only candidate tool JSON is decoded in Python.
        ids.extend(row[0] for row in db.execute(f"""SELECT t.id FROM turns t
            JOIN {source} s ON s.turn_id=t.id WHERE t.stage=:stage AND t.id>:floor {old}
            AND {test} ORDER BY t.id DESC LIMIT :limit""",
            dict(stage=stage, floor=self.floors[stage], key=key, limit=LIMIT+1)))
        if len(ids)>LIMIT:
            self.warnings.add('partial')
        return ids[:LIMIT]

    def turn(self, stage, tid):
        if stage not in self.allowed or not history.positive(tid):
            self.warnings.add('unavailable')
            return None
        key = (stage,tid)
        if key not in self.cache:
            if len(self.cache) >= 2*LIMIT:
                self.warnings.add('partial')
                return None
            rows = history.load(self.db,self.schema,stage,tid,tid)
            if not rows:
                self.warnings.add('unavailable')
                return None
            row, = rows
            row['number'] = history.segment_for(self.db,self.schema,stage,tid)
            row.setdefault('inherited',0)
            if row.get('incomplete'):
                self.warnings.add('incomplete')
            self.cache[key] = row
        return self.cache[key]

    @staticmethod
    def ref(turn, role, **extra):
        return dict(id=turn['id'], stage=turn['stage'], number=turn['number'], created=turn['created'],
                    question=turn['question'][:80], role=role, **extra)

    def related(self, turn):
        """Explicit answer/approval/retry edges must stay within one stable stage."""
        links = []
        stage, tid = turn['stage'], turn['id']
        outcome = turn.get('outcome',{})
        for field in evidence.PARENTS:
            if field in outcome:
                prior = outcome[field]
                if not history.positive(prior) or prior>=tid:
                    self.warnings.add('unavailable')
                elif source := self.turn(stage, prior):
                    links.append(self.ref(source,field))
        for child in self.candidates(stage,'continuation',tid):
            if child<=tid or not (row := self.turn(stage,child)):
                continue
            for field in evidence.PARENTS:
                prior = row.get('outcome',{}).get(field)
                if history.positive(prior) and prior==tid:
                    links.append(self.ref(row,field,reverse=True))
        if turn['inherited'] is None:
            return links
        seen = set()
        for step in turn.get('steps',[])[turn['inherited']:]:
            prior = step.get('reused_from_turn')
            if step.get('reused') and history.positive(prior) and prior<tid and prior not in seen:
                seen.add(prior)
                if source := self.turn(stage,prior):
                    links.append(self.ref(source,'reused_from_turn'))
        return links

    def dispatch(self, key):
        if 'dispatches' not in self.schema or not evidence.identifier(key):
            return None
        db = self.db
        row = db.execute('SELECT id,parent,target,origin,delivered FROM dispatches WHERE id=?',(key,)).fetchone()
        if (not row or row['parent'] not in self.allowed or row['target'] not in self.allowed
                or self.stage not in (row['parent'],row['target']) or row['target']==row['parent']
                or not history.positive(row['origin'])):
            return None
        item = dict(row)
        if not history.positive(item['delivered']):
            item['retired'] = item['delivered']==0
            item['delivered'] = None
        if 'jobs' in self.schema:
            job = db.execute('SELECT state,retry_of FROM jobs WHERE id=?',(key,)).fetchone()
            if job:
                item['state'] = job['state']
                # Only link retries which refer to the same agents and actual job rows.
                related = db.execute("""SELECT j.id,j.state,j.retry_of FROM jobs j JOIN dispatches d USING(id)
                    WHERE (j.id=? OR j.retry_of=?) AND d.parent=? AND d.target=? AND j.id<>? LIMIT ?""",
                    (job['retry_of'],key,item['parent'],item['target'],key,LIMIT+1)).fetchall()
                if len(related)>LIMIT:
                    self.warnings.add('partial')
                item['attempts'] = [dict(id=j['id'],state=j['state'],previous=j['id']==job['retry_of'])
                                    for j in related[:LIMIT] if evidence.identifier(j['id'])]
        return item

    def participants(self, item):
        key, parent, target = item['id'], item['parent'], item['target']
        links = []
        for tid in self.candidates(parent,'sent',key):
            turn = self.turn(parent,tid)
            if not turn:
                continue
            steps = turn.get('steps',[])
            for n, ref, owner, background in evidence.issued(steps, turn['inherited']):
                if ref!=key or background!=('state' in item) or owner!=target:
                    continue
                step = steps[n-1]
                links.append(self.ref(turn,'sent',step=n,status=step.get('code') or step.get('status')))
        if not links:
            item['origin_only'] = True
        children = {}
        for tid in self.candidates(target,'received',key):
            turn = self.turn(target,tid)
            if not turn:
                continue
            data = turn.get('outcome',{})
            if data.get('dispatch_id')==key and data.get('source')==('background' if 'state' in item else 'delegate'):
                children[tid] = self.ref(turn,'received',status=data.get('reason'))
        if 'resumed_receipts' in self.schema:
            row = self.db.execute('SELECT turn_id,delivered FROM resumed_receipts WHERE dispatch_id=?',(key,)).fetchone()
            if row and history.positive(row['delivered']) and (turn := self.turn(target,row['turn_id'])):
                if turn.get('outcome',{}).get('dispatch_id',key)==key:
                    children[turn['id']] = self.ref(turn,'resumed',delivered=row['delivered'])
                else:
                    self.warnings.add('unavailable')
        return links + [children[tid] for tid in sorted(children)]


    def tasks(self, turn):
        keys = {}
        outcome = turn.get('outcome',{})
        key = outcome.get('dispatch_id')
        if evidence.identifier(key) and outcome.get('source') in ('delegate','background'):
            keys[key] = ('target', turn['stage'], outcome['source']=='background')
        if 'resumed_receipts' in self.schema:
            for row in self.db.execute('SELECT dispatch_id FROM resumed_receipts WHERE turn_id=? LIMIT ?',
                                       (turn['id'],LIMIT)):
                if not key or key==row[0]:
                    keys.setdefault(row[0], ('target',turn['stage'],False))
        for _,ref,target,background in evidence.issued(turn.get('steps',[]),turn['inherited']):
            keys[ref] = ('parent',target,background)
        if len(keys)>LIMIT:
            self.warnings.add('partial')
        tasks = []
        for key in list(keys)[:LIMIT]:
            role, target, background = keys[key]
            item = self.dispatch(key)
            if not item or item[role]!=turn['stage'] or target!=item['target'] or background!=('state' in item):
                self.warnings.add('unavailable')
                continue
            item['links'] = self.participants(item)
            tasks.append(item)
        return tasks

    def messages(self, turn):
        if 'agent_messages' not in self.schema:
            return []
        links = []
        received = self.db.execute("""SELECT sender FROM agent_messages WHERE target=? AND received=?
                                     ORDER BY rowid LIMIT ?""",(turn['stage'],turn['id'],LIMIT))
        for row in received:
            if row[0] in self.allowed:
                links.append(dict(stage=row[0],incoming=True))
        for _,step,data in evidence.fresh(turn.get('steps',[]),turn['inherited']):
            if step.get('tool') not in ('send_message','followup_task') or data.get('state')!='sent':
                continue
            if not evidence.identifier(data.get('id')):
                continue
            row = self.db.execute('SELECT target,received FROM agent_messages WHERE id=? AND sender=?',
                                  (data['id'],turn['stage'])).fetchone()
            if not row or row['target'] not in self.allowed:
                self.warnings.add('unavailable')
            elif row['received'] is None:
                links.append(dict(stage=row['target'],pending=True))
            elif recipient := self.turn(row['target'],row['received']):
                links.append(self.ref(recipient,'message'))
        return links


def inspect(project, stage, args):
    """Always reload the selected original. Returned details contain no actionable checkpoint."""
    with history.reader(project, stage, args) as (db, identity):
        result = dict(history_id=identity,stage=stage,links=[],tasks=[],messages=[])
        graph = Trace(project, db, stage)
        if 'turns' not in graph.schema:
            raise ValueError('来源暂不可用')
        if 'dispatch_id' in args and 'turn_id' not in args:
            item = graph.dispatch(args['dispatch_id'])
            if not item:
                raise ValueError('来源暂不可用')
            item['links'] = graph.participants(item)
            result['tasks'].append(item)
        else:
            turn = graph.turn(stage,args.get('turn_id'))
            if not turn or ('number' in args and (not history.positive(args['number']) or args['number']!=turn['number'])):
                raise ValueError('轮次或工序已变化，请重新打开')
            result.update(turn=turn,links=graph.related(turn),tasks=graph.tasks(turn),messages=graph.messages(turn))
            history.protect([turn],graph.allowed)
        result['warnings'] = sorted(graph.warnings)
    if 'turn' in result:
        history.display(dict(turns=[turn]),project,stage)
    return result

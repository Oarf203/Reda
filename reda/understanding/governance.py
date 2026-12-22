"""Read-only projection into V's conflict frontier. No receipts, edits or approvals."""
from collections import OrderedDict
from copy import deepcopy

from reda.caba import conflicts
from reda.core.digest import fingerprint, encode
from reda.core.security import checkpoint
from reda.generation.catalog import observation


class Session:
    """Bounded per-owner cache of pure computations, not verdicts or permissions."""
    def __init__(self, limit=16*1024**2):
        self.limit = limit
        self._items = OrderedDict()
        self.size = 0
        self.computed = self.reused = 0

    def compute(self, kind, data, run):
        checkpoint()
        key = fingerprint(['understanding-1', kind, data])
        if key in self._items:
            self.reused += 1
            self._items.move_to_end(key)
            return deepcopy(self._items[key][1])
        result = run()
        self.computed += 1
        size = len(encode(result).encode())+128
        if size <= self.limit:
            while self._items and (self.size+size>self.limit or len(self._items)>=256):
                self.size -= self._items.popitem(last=False)[1][0]
            self._items[key] = (size,deepcopy(result))
            self.size += size
        return result


class Review:
    def __init__(self, sources):
        self.snapshot = fingerprint(sources)
        self.sources = {s['id']:s for s in sources}
        self.rows = []
        self.actions = {}

    def add(self, subject, method, sources, summary, *, status='unknown', hard=True,
            requires=(), action='request_visual_review', cost=1, impact=1):
        if status not in ('unknown','refuted','supported') or not set(sources)<=self.sources.keys():
            raise ValueError('判断来源或状态无效')
        if method in ('semantic_inference','graph_reconstruction_heuristic',
                      'vlm_proposal_unverified','retrieval_only','ocr') and status!='unknown':
            raise ValueError('候选不能自行升级')
        key = 'z'+str(len(self.rows)+1)
        row = dict(id=key,subject=subject,method=method,sources=list(sources),
                   summary=summary,status=status,hard=hard,requires=list(requires),
                   independence='not_established',snapshot=self.snapshot)
        self.rows.append(row)
        self.actions[key] = (action,cost,impact)
        return key

    def finish(self, budget):
        review = dict(snapshot=self.snapshot,changed=[],removed=[],evidence_log=[],cards={})
        for row in self.rows:
            key = row['id']
            claim = dict(target=row['subject'],criterion=row['method'],condition=row['summary'],
                         requires=row['requires'])
            review['cards'][key]=dict(verdict=row['status'],hard=row['hard'],claim=claim)
            if row['status']=='refuted':
                for source in row['sources']:
                    review['evidence_log'].append(dict(id=source,claim=key,reason='current',
                                                        evidence=dict(direction='refute')))
        graph = conflicts.analyze(review)
        experiments=[]
        for root in graph['root_causes']:
            name,cost,impact = self.actions[root]
            priority = 4 if root in graph['blockers'] else 1
            score = priority * impact * len(graph['impacts'][root])/cost
            experiments.append(dict(**observation(name,root),cost=cost,score=round(score,4),
                                    reason=review['cards'][root]['claim']['condition']))
        experiments.sort(key=lambda r:-r['score'])
        horizon=None
        if self.rows and len(self.rows)<=256:
            from reda.caba.horizon import schedule
            tasks=[dict(id=e['target'],claim_ids=[e['target']],cost=e['cost']) for e in experiments]
            claims=[dict(row,mass=self.actions[row['id']][2]) for row in self.rows]
            horizon=schedule(claims,tasks,budget,snapshot=self.snapshot)
            first={key:i for i,key in enumerate(horizon['sequence'])}
            experiments.sort(key=lambda e:first.get(e['target'],len(first)))
        for item in experiments:
            fits = item['cost']<=budget and (horizon is None or item['target'] in first)
            item['schedule']='suggested' if fits else 'deferred'
            if fits:
                budget -= item['cost']
        return dict(snapshot=self.snapshot,claims=self.rows,conflicts=graph,horizon=horizon,
                    experiments=experiments,authorized=False,release=False,
                    status='BLOCKED' if graph['blockers'] else 'REVIEW_ONLY')

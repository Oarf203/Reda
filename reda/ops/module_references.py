"""Desktop-only staging and explicit review of previously analyzed reference designs."""
from contextlib import nullcontext
from reda.core import security
from reda.core.arguments import require
from reda.core.digest import encode, fingerprint
from reda.core.jsonio import parse_json
from reda.core.locks import writer
from reda.hardware_ir import modules
from reda.references import module_input
from reda.references.catalog import Index
from .module_library import _digest, _insert


class _ReviewIndex(Index):
    """Read the cached evidence on the same connection as the pending module write."""
    def __init__(self,project,db):
        super().__init__(project)
        self.db = db

    def database(self):
        return nullcontext(self.db)


def _preview(project,index,/,comparison,id,file,name='',refs=None):
    model,origin,rating = module_input.inspect(project,comparison,id,file,index=index)
    require(isinstance(name,str) and len(name)<=160, '模块名称最长 160 字')
    name = name.strip() or rating['title']
    binding = {k:origin[k] for k in ('id','revision','file','sha256','license')}
    info = dict(schema='reda.module-draft.v1',name=name,origin=origin,binding=binding,
                level='L1' if model else 'L0',can_stage=bool(model),gates=rating['gates'],
                pending=rating['pending'],conflicts=rating['conflicts'],authorized=False)
    if model:
        chosen = sorted(model['components']) if refs is None else refs
        require(isinstance(chosen,list) and len(chosen)<=500 and all(isinstance(r,str) for r in chosen),
                '请限定至多 500 个器件的复用选区')
        item = modules.extract(model,chosen,name,license=origin['license'])
        info.update(snapshot=model['snapshot'],refs=sorted(chosen),nets=sorted(item['nets']),
                    boundary=item['undeclared'],branches=modules.detect(model)[:50])
    return dict(info,preview_id=fingerprint(info))


def preview(project,**params):
    return _preview(project,Index(project),**params)


def stage(project, preview_id, **params):
    with writer(project):
        data = preview(project,**params)
        require(data['can_stage'] and data.pop('preview_id')==_digest(preview_id),
                '参考受限、未匹配或预览已变化，请重新对比')
        with Index(project).database() as db:
            _insert(db,'module_draft',preview_id,data)
            fresh = _preview(project,_ReviewIndex(project,db),**params)
            require(fresh['preview_id']==preview_id, '存入待核区期间参考证据已变化')
            security.checkpoint()
            registered = db.execute("SELECT 1 FROM entries WHERE kind='module_promoted' AND id=?",
                                    (preview_id,)).fetchone()
    return dict(draft_id=preview_id,registered=bool(registered), **data)


def drafts(project,registered=False):
    require(type(registered) is bool, '请选择待核或已登记参考')
    with Index(project).database() as db:
        rows = db.execute("""SELECT a.id,a.data,b.data FROM entries a LEFT JOIN entries b
                          ON b.kind='module_promoted' AND a.id=b.id
                          WHERE a.kind='module_draft' AND (b.id IS NOT NULL)=?
                          ORDER BY a.rowid DESC LIMIT 100""",(registered,))
        results = []
        for key,data,marker in rows:
            draft = parse_json(data)
            require(fingerprint(draft)==key, '参考候选已损坏')
            if registered:
                mid = parse_json(marker)['id']
                item = _ReviewIndex(project,db).get('module',mid)
                require(item['id']==mid and fingerprint({k:v for k,v in item.items() if k!='id'})==mid
                        and all(item['origin'].get(k)==v for k,v in draft['origin'].items()),
                        '参考模块登记记录已变化')
                draft['registered'] = dict(id=mid,ports=item['ports'],review=item['origin'].get('review',''),
                                           records=[r['evidence'] for r in item['records']])
            results.append(dict(draft_id=key,**draft))
        return results


def _review(project,index,/,draft_id,ports=None,records=None,review=''):
    draft = index.get('module_draft',_digest(draft_id))
    require(fingerprint(draft)==draft_id and draft['can_stage'], '参考候选已损坏')
    ref = draft['origin']
    model,origin,rating = module_input.inspect(project,ref['comparison'],ref['id'],ref['file'],review,index=index)
    require(model and all(origin.get(k)==v for k,v in ref.items()), '参考来源已变化')
    stale = False
    if records is not None:
        records = modules.report_records(project,records)
        require(all(isinstance(r.get('evidence'),str) and r['evidence'].startswith('checks/') for r in records),
                '请使用当前项目 checks/ 下的接口报告')
        stale = any(r.get('snapshot')!=model['snapshot'] for r in records)
        if stale:
            records = []
    item = modules.extract(model,draft['refs'],draft['name'],ports=ports,records=records,
                           license=origin['license'])
    result = modules.review(project,item)
    if stale:
        result['unknown'].append('复核条件或参考版本已变化，请按下方新快照重新核验接口')
    if rating['reuse']!='pending_review':
        result.update(status='BLOCKED',level='L1')
    result.update(draft_id=draft_id,eligible=result['status']=='PASS',module_id=item['id'],
                  snapshot=model['snapshot'],ports=item['ports'],refs=draft['refs'],undeclared=item['undeclared'],
                  origin=origin,gates=rating['gates'],pending=rating['pending'],conflicts=rating['conflicts'])
    return dict(result,review_id=fingerprint(result)),item


def review(project,**params):
    return _review(project,Index(project),**params)[0]


def promote(project, review_id, license_confirmed, **params):
    require(license_confirmed is True, '请明确复核原许可与使用范围')
    with writer(project):
        result,item = _review(project,Index(project),**params)
        require(result['eligible'] and _digest(review_id)==result['review_id'],
                '参考复核未通过或证据变化，请重新检查')
        with Index(project).database() as db:
            _insert(db,'module',item['id'],item)
            # Only the latest pointer changes. Every approved version is immutable.
            db.execute("""INSERT INTO entries VALUES('module_promoted',?,?)
                       ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data""",
                       (result['draft_id'],encode(dict(id=item['id'],review_id=review_id))))
            fresh,_ = _review(project,_ReviewIndex(project,db),**params)
            require(fresh['eligible'] and fresh['review_id']==review_id, '登记期间复核材料已变化')
            security.checkpoint()
    return dict(id=item['id'],name=item['name'],origin=item['origin'],level='L2',authorized=False)


HANDLERS = {
    'module_reference_preview':preview, 'module_reference_stage':stage, 'module_drafts':drafts,
    'module_review':review, 'module_promote':promote,
}

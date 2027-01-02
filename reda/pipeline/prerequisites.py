from reda.core import security
from reda.core.digest import fingerprint


def upstream(root, *, cards=None):
    from reda.pipeline import evidence, stages
    cards = stages.card_snapshot(root) if cards is None else cards
    order = list(cards)
    hashes, cache, parents = {}, {}, []
    for key in order[:order.index('P4')]:
        row = stages.read_stage(root,key,cards=cards)
        if row['status'] != 'skipped':
            digest = stages.card_hash(root,key,stages.CARDS,card=cards[key]) if row['status']=='passed' else None
            item = evidence.check_evidence(root,row,cards[key],cache,parents,digest)
            if item['verification'] != 'PASS':
                raise ValueError('上游未验收 '+key)
            hashes[key] = fingerprint(row)
        parents.append(row)
    return hashes


def current_divider(root):
    """Return only verified model inputs, never arbitrary upstream prose."""
    from reda.pipeline import divider_report, shared, stages
    from reda.pipeline.evidence import REPORT, read_review_body
    if not root or not (root/REPORT).is_file() or not (root/'.pipeline/P1.json').is_file():
        return
    if 'P1' not in stages.catalog.ids(root) or stages.is_skipped(root,'P1'):
        return
    active = security.ACTIVE.get()
    if active:
        for stage in {'P1',active[1]}:
            security.deny_if(security.denied_actions(root,stage,{'read'},include_approval=True),
                             '请先核对调研分压要求的读取权限')
    _,body = read_review_body(root,REPORT)
    if not divider_report.has_section(body):
        return
    if shared.current_inputs(root,'P1')[1]:
        raise ValueError('分压复算的共享输入已变化，请先复核')
    return divider_report.verify(body)

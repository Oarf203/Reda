from reda.hardware_ir import checked
from reda.core.digest import fingerprint
from reda.ops import driver


def upstream(root):
    from reda.pipeline import stages
    order=stages.catalog.ids(root)
    hashes={}
    for s in order[:order.index('P4')]:
        v=stages.read_stage(root,s)
        if v['status']=='skipped':
            continue
        if v['status']!='passed' or v['template_sha256']!=stages.card_hash(root,s,stages.CARDS):
            raise ValueError('上游未验收 '+s)
        for k,h in v['artifacts'].items():
            if driver.sha(checked(root,k))!=h:
                raise ValueError('上游文件已变更 '+k)
        hashes[s]=fingerprint(v)
    return hashes

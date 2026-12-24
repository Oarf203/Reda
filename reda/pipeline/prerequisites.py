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

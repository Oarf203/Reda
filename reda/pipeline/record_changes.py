"""Compare stored fields independently. Only desktop views include the full changed lines."""
from difflib import SequenceMatcher
import sqlite3

from reda.core import security
from reda.core.database import session
from . import shared_drafts as drafts


def difference(before, after, *, full=False):
    body = before['value'] != after['value']
    evidence = before['evidence'] != after['evidence']
    summary = (('正文与依据均有变化' if evidence else '仅正文变化') if body else
               ('正文未改，仅依据变化' if evidence else '正文和依据均未改'))
    old, new = before['value'].splitlines(), after['value'].splitlines()
    added, removed = [], []
    if body:
        for tag, a, b, i, j in SequenceMatcher(None,old,new).get_opcodes():
            if tag!='equal':
                added.extend(new[i:j])
                removed.extend(old[a:b])
    def sample(lines):
        return lines if full else [line[:72] for line in lines[:2]]
    return dict(body_changed=body, evidence_changed=evidence, summary=summary,
                added_count=len(added), removed_count=len(removed),
                added=sample(added), removed=sample(removed))


def _sections(rows, key, version):
    versions = {r['key']:r['version'] for r in rows}
    versions[key] = version
    return [f'{k} v{v}' for k,v in sorted(versions.items())]


def _layout(project,db,owner,rows,key,version):
    result = dict(sections=_sections(rows,key,version))
    try:
        result['path'] = drafts._destination(project,owner,drafts.manifest(db,owner),rows)[0]
    except (ValueError,OSError):
        result['protected'] = True
    return result


def preview(project, stage, args):
    """Read-only, after checking the approval digest. Never take a path from the proposal."""
    key, base = args['key'], args.get('version',0)
    database = drafts.database_path(project)
    if not database.exists():
        return dict(sections=[key+' v1'], stale=bool(base))
    with session(database,readonly=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        head = db.execute('SELECT owner,version FROM records WHERE key=? ORDER BY version DESC LIMIT 1',(key,)).fetchone()
        if (head['version'] if head else 0)!=base:
            return dict(stale=True)
        owner = head['owner'] if head else stage
        if stage not in (owner,'project'):
            return dict(unavailable=True)
        rows = drafts.owner_rows(db,owner)
        result = _layout(project,db,owner,rows,key,base+1)
        if head:
            prior = next(r for r in rows if r['key']==key)
            candidate = {k:args[k].strip() for k in ('value','evidence')}
            result.update(difference=difference(prior,candidate,full=True),previous_evidence=prior['evidence'])
        return result


def export_status(project, db, owner):
    if security.denied_actions(project,owner,{'read'},include_approval=True):
        return {}
    entry = drafts.manifest(db,owner)
    if not entry:
        return {}
    try:
        valid = drafts.verified_bytes(project,owner,drafts.owner_rows(db,owner),entry) is not None
    except (OSError, ValueError):
        valid = False
    if entry['path'] not in drafts.targets(owner):
        return {}
    return dict(path=entry['path'], sha256=entry['sha256'], export_verified=valid)


def describe(project, db, stage, heads, changes):
    """Reconstruct even old proposals against their original base, never today's head."""
    exports = {}
    for item in changes:
        key, base = item['key'], item['base']
        head = heads[key]
        owner = head['owner']
        target = base+1
        item.update(owner=owner, target_version=target, current_version=head['version'],
                    stale=head['version']!=(base if item['status'] in ('proposed','rejected') else target))
        if stage not in ('project',owner):
            continue
        prior = db.execute('SELECT * FROM records WHERE key=? AND version=?',(key,base)).fetchone()
        if prior:
            item.update(difference=difference(prior,item,full=True), previous_evidence=prior['evidence'])
        if item['status']=='proposed' and not item['stale']:
            rows = sorted((r for r in heads.values() if r['owner']==owner),key=lambda r:r['key'])
            item.update(_layout(project,db,owner,rows,key,target))
        elif item['status'] in ('review','closed') and not item['stale']:
            if owner not in exports:
                exports[owner] = export_status(project,db,owner)
            item.update(exports[owner])

"""Explicit, short-lived model consent for a lead's synchronous delegates."""
import time

from reda.core import security
from reda.core.digest import policy_digest
from reda.core.preferences import preferences
from reda.pipeline import stages
from . import cloud_tasks, profiles, providers
from .project_security import _model


def _offer(db,project,thread,row,state):
    if (row['state']!='pending' or row['agent']!='project' or state['stage']!='project'
            or state['dispatch'] or state['task'] or not cloud_tasks.matches(row,state)
            or 'delegate' not in state['frame']['context'].get('capabilities',{}).get('tools',[])
            or 'delegate' in preferences(project,'project')['disabled']):
        return None
    path,route = security.key(project),state['route']
    config = providers.settings()
    model,resource = _model(config,route)
    if (row['project']!=path or resource!=row['resource'] or model['data_scope']=='question'
            or any(security.verdict(db,path,'project',a)=='deny' for a in ('dispatch','cloud'))):
        return None
    refs = dict(thread.execute('SELECT scope,profile FROM agents'))
    if state['payload'].get('once',profiles.assignment(config,refs,'project')[1])!=route:
        return None
    # A wider, existing grant already covers these agents. Do not ask again.
    covered = {r[0] for r in db.execute("""SELECT COALESCE(g.agent,a.agent)
        FROM approvals a LEFT JOIN approval_agents g ON g.approval=a.id
        WHERE a.project=? AND a.epoch=? AND a.expires>? AND a.state='project'
              AND a.action='cloud' AND a.resource=?""",(path,row['epoch'],int(time.time()),resource))}
    members = []
    directory = stages.catalog.directory(project)
    keys = {key for key,_ in directory.values()}
    for number,(key,title) in directory.items():
        if (key in covered or profiles.assignment(config,refs,key)[1]!=route or
                any(security.verdict(db,path,key,a)=='deny' for a in ('dispatch','analysis','cloud')) or
                security.verdict(db,path,key,'read')!='allow' or
                stages.is_skipped(project,key,cards=keys)):
            continue
        members.append(dict(agent=key,label=f'{number} {title}'))
    if not members:
        return None
    profile = policy_digest([route,config['profiles'][route]])
    # The offer cannot renew its original 30-minute approval. Bind both the
    # immutable keys and the display numbers the person actually reviewed.
    snapshot = policy_digest([path,row['id'],row['digest'],row['task'],row['epoch'],row['expires'],
                              state['last'],state['segment'],resource,profile,members])
    return dict(snapshot=snapshot,members=members),profile


def preview(db,project,thread,row,state):
    try:
        offer = _offer(db,project,thread,row,state)
    except (KeyError,ValueError,OSError,AttributeError,TypeError):
        # A missing or invalid profile must not hide the original request.
        return None
    return offer[0] if offer else None


def issue(db,project,thread,identifier,state,selection):
    """Called inside the same transaction that claims the pending checkpoint."""
    if (not isinstance(selection,dict) or set(selection)!={'snapshot','agents'}
            or not isinstance(selection['agents'],list) or not selection['agents']
            or not all(isinstance(a,str) for a in selection['agents'])
            or len(set(selection['agents']))!=len(selection['agents'])):
        raise ValueError('请明确选择本次允许的工序')
    row = db.execute('SELECT * FROM approvals WHERE id=?',(identifier,)).fetchone()
    offer = _offer(db,project,thread,row,state)
    if not offer or offer[0]['snapshot']!=selection['snapshot']:
        raise ValueError('工序名单或模型已变化，请刷新后重新选择')
    view,profile = offer
    selected = set(selection['agents'])
    members = [m for m in view['members'] if m['agent'] in selected]
    if len(members)!=len(selected):
        raise ValueError('选择了本次任务范围外的工序')
    db.executemany('INSERT INTO approval_delegates VALUES(?,?,?,?)',
                   ((identifier,m['agent'],m['label'],profile) for m in members))
    for member in members:
        security.log(db,row['project'],member['agent'],'security_decide',identifier,'sync_delegate')

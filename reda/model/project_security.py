"""Desktop-only, explicitly scoped project grants. Never a model tool."""
from pathlib import Path
import time
from urllib.parse import urlsplit
from uuid import uuid4

from reda.core import security
from reda.core.digest import policy_digest
from reda.model import adapters, profiles, providers
from reda.pipeline import catalog


DRAFTS = ('publish_record','cite_record','record_intent','prepare_design','draw_draft')
GRANT_DAYS = (1,7,30)
DATA_SCOPE = {'question':'仅当前问题','stage':'当前问题和工序上下文','full':'历史、记忆、工序上下文和问题'}


def _model(config,name):
    """Reconstruct transport._ask's exact resource from the current public profile."""
    profile = profiles.profile_fields(config['profiles'][name])
    expected = dict(name=name,binding=profiles.binding(config,name),
                    **{k:profile[k] for k in ('base_url','model','protocol','data_scope')})
    url = adapters.endpoint(profile['base_url'],profile['protocol'])
    if urlsplit(url).hostname in ('127.0.0.1','localhost','::1'):
        raise ValueError('本机模型无需云端授权')
    fields = (name,profile['model'],url,DATA_SCOPE[profile['data_scope']])
    if any(' · ' in field or not field.isprintable() for field in fields):
        raise ValueError('无法唯一标识云端模型，请检查配置名称和模型 ID')
    return expected,' · '.join(fields)


def _cloud_resource(selection):
    name = selection.get('name') if isinstance(selection,dict) else None
    config = providers.settings()
    if not isinstance(name,str) or not name or name not in config['profiles']:
        raise ValueError('请明确选择已配置的云端模型')
    expected,resource = _model(config,name)
    if selection != expected:
        raise ValueError('模型配置或外发范围已变化，请重新确认授权')
    return resource


def _validate(options):
    if not isinstance(options,dict) or set(options)-{'mode','drafts','cloud'}:
        raise ValueError('新项目安全选项无效')
    mode = options.get('mode')
    drafts = options.get('drafts',False)
    cloud = options.get('cloud')
    if mode not in ('read','plan','standard','auto') or type(drafts) is not bool:
        raise ValueError('请选择安全模式并明确确认草稿授权')
    if drafts and mode!='standard':
        raise ValueError('仅标准模式可单独预授权项目草稿')
    grants = [('project',name) for name in DRAFTS] if drafts else []
    if cloud is not None:
        grants.append(('cloud',_cloud_resource(cloud)))
    return dict(mode=mode,drafts=drafts,cloud=cloud),grants


def validate_project_security(options):
    """Preflight before creation. Return the choices, never an executable grant."""
    choices,_ = _validate(options)
    return choices


def _issue(db,path,epoch,expires,action,resource,agents,pending=()):
    """One revocation handle per resource; membership never follows future stages."""
    ident = uuid4().hex
    digest = policy_digest([action,resource,agents])
    db.execute("INSERT INTO approvals VALUES(?,?,'*',?,?,?,'','project',?,?)",
               (ident,path,action,resource,digest,expires,epoch))
    db.executemany('INSERT INTO approval_agents VALUES(?,?)',((ident,agent) for agent in agents))
    # Continuations look up the original agent, task and id, not the new grant.
    # Keep their shorter expiry; neither granting nor inspecting starts a job.
    for request in pending:
        db.execute("UPDATE approvals SET state='once',expires=MIN(expires,?) WHERE id=? AND state='pending'",
                   (expires,request))
        db.execute('INSERT INTO approval_links VALUES(?,?)',(request,ident))
        security.log(db,path,'*','security_decide',request,'covered:'+ident)
    security.log(db,path,'*',action,resource,'project')
    return ident


def initialize_project_security(project, options):
    """Call once after project creation. Policy and revocable grants commit together."""
    if security.ACTIVE.get():
        raise security.AccessDenied('仅允许用户在创建项目时设置授权')
    root = Path(project).resolve()
    marker = root/'.pipeline/P0.json'
    if marker.resolve()!=marker or not marker.is_file():
        raise ValueError('需要已创建的项目')
    options,grants = _validate(options)
    agents = ('project',*catalog.ids(root))
    path = security.key(root)
    with security.database() as db:
        now = int(time.time())
        epoch,stopped = db.execute('SELECT epoch,stopped FROM control').fetchone()
        if stopped:
            raise security.AccessDenied('已停止，不能初始化授权')
        if (db.execute('SELECT 1 FROM policy WHERE project=?',(path,)).fetchone() or
                db.execute('SELECT 1 FROM approvals WHERE project=? AND epoch=? AND expires>?',
                           (path,epoch,now)).fetchone()):
            raise ValueError('已有策略或审批，请在安全中心管理')
        db.execute("INSERT INTO policy VALUES(?,'*',?,'{}')",(path,options['mode']))
        security.log(db,path,'*','security_policy','project',options['mode'])
        for action,resource in grants:
            if security.verdict(db,path,'project',action)=='deny':
                raise security.AccessDenied('上级策略禁止此授权：'+action)
            _issue(db,path,epoch,now+security.PROJECT_TTL,action,resource,agents)
    return dict(ok=True,mode=options['mode'],grants=len(grants))


def _preview(db,root,path,epoch,now,issued):
    labels = {'project':'P0 项目主代理'}
    labels.update({key:f'{number} {name}' for number,(key,name) in catalog.directory(root).items()})
    policies = {agent:security._policies(db,path,agent) for agent in labels}
    resources = [('project',name) for name in DRAFTS]
    config = providers.settings()
    profiles_seen = []
    for name in config['profiles']:
        try:
            profile,resource = _model(config,name)
        except (ValueError,KeyError,TypeError,AttributeError):
            continue  # Local, incomplete or ambiguous profile: never offer it.
        profiles_seen.append(profile)
        resources.append(('cloud',resource))

    covered,pending = set(),{}
    for row in db.execute("""SELECT a.id,a.state,a.action,a.resource,COALESCE(g.agent,a.agent) AS member
            FROM approvals a LEFT JOIN approval_agents g ON g.approval=a.id
            WHERE a.project=? AND a.epoch=? AND a.expires>? AND a.state IN ('project','pending')
            ORDER BY a.rowid""",(path,epoch,now)):
        key = row['action'],row['resource'],row['member']
        if row['state']=='project':
            covered.add(key)
        else:
            pending.setdefault(key,[]).append(row['id'])
    offers = []
    for action,resource in resources:
        agents = []
        requests = []
        for agent,rules in policies.items():
            if action=='project' and any(mode in ('plan','read') for mode,_ in rules.values()):
                continue
            if security._effect(rules,action,True,resource)!='ask':
                continue
            key = action,resource,agent
            if key not in covered:
                agents.append(agent)
                requests.extend(pending.get(key,()))
        if agents:
            offers.append(dict(action=action,resource=resource,agents=agents,pending=requests))
    # Pin the reviewed project, exact profile binding, membership and pending IDs.
    snapshot = f'{issued}:' + policy_digest([issued,path,epoch,labels,profiles_seen,offers])
    return dict(snapshot=snapshot,agents=labels,offers=offers,days=GRANT_DAYS)


def project_grants(project,command,args):
    """Preview or commit a fixed set, never a caller-supplied tool or actor list."""
    if security.ACTIVE.get():
        raise security.AccessDenied('项目授权只能由用户在安全中心确认')
    root = Path(project).resolve()
    marker = root/'.pipeline/P0.json'
    if marker.resolve()!=marker or not marker.is_file() or (root/'.pipeline/archived.json').exists():
        raise ValueError('需要有效的当前项目')
    preview = command=='security_grant_preview'
    if command not in ('security_grant_preview','security_grant') or not isinstance(args,dict):
        raise ValueError('项目授权操作无效')
    if preview and args:
        raise ValueError('预览不能附带授权')
    path = security.key(root)
    with security.database() as db:
        now = int(time.time())
        epoch,stopped = db.execute('SELECT epoch,stopped FROM control').fetchone()
        if stopped:
            raise security.AccessDenied('已停止，不能添加项目授权')
        if preview:
            return _preview(db,root,path,epoch,now,now)
        if (set(args)!={'snapshot','days','drafts','cloud','confirm'} or args['confirm'] is not True or
                type(args['days']) is not int or args['days'] not in GRANT_DAYS or
                type(args['drafts']) is not bool or not (args['drafts'] or args['cloud'])):
            raise ValueError('请明确选择授权资源、有效期并确认')
        # After a grant expires the offered scope can become identical again;
        # a stale form must not renew it without fresh user confirmation.
        stamp = str(args['snapshot']).partition(':')[0]
        if not stamp.isdecimal() or len(stamp)>12 or not 0<=now-int(stamp)<=300:
            raise ValueError('预览已过期，请重新查看项目授权')
        view = _preview(db,root,path,epoch,now,int(stamp))
        if args['snapshot']!=view['snapshot']:
            raise ValueError('模型、工序或审批范围已变化，请重新查看项目授权')
        drafts = [item for item in view['offers'] if item['action']=='project']
        cloud = [item for item in view['offers'] if item['action']=='cloud' and item['resource']==args['cloud']]
        if (args['drafts'] and not drafts) or (args['cloud'] is not None and not cloud):
            raise ValueError('所选资源不可授权或已授权')
        selected = (drafts if args['drafts'] else []) + cloud
        expires = now + args['days']*86400
        ids = [_issue(db,path,epoch,expires,**item) for item in selected]
        return dict(ok=True,grants=len(ids),ids=ids,expires=expires)

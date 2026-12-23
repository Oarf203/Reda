"""Desktop-only security choices for a newly created project."""
from pathlib import Path
import time
from urllib.parse import urlsplit
from uuid import uuid4

from reda.core import security
from reda.core.digest import policy_digest
from reda.model import adapters, profiles, providers
from reda.pipeline import catalog


DRAFTS = ('publish_record','cite_record','record_intent','prepare_design','draw_draft')
DATA_SCOPE = {'question':'仅当前问题','stage':'当前问题和工序上下文','full':'历史、记忆、工序上下文和问题'}


def _cloud_resource(selection):
    """Reconstruct transport._ask's exact resource from the current public profile."""
    name = selection.get('name') if isinstance(selection,dict) else None
    config = providers.settings()
    if not isinstance(name,str) or not name or name not in config['profiles']:
        raise ValueError('请明确选择已配置的云端模型')
    profile = profiles.profile_fields(config['profiles'][name])
    expected = dict(name=name,binding=profiles.binding(config,name),
                    **{k:profile[k] for k in ('base_url','model','protocol','data_scope')})
    if selection != expected:
        raise ValueError('模型配置或外发范围已变化，请重新确认授权')
    url = adapters.endpoint(profile['base_url'],profile['protocol'])
    if urlsplit(url).hostname in ('127.0.0.1','localhost','::1'):
        raise ValueError('本机模型无需云端授权')
    fields = (name,profile['model'],url,DATA_SCOPE[profile['data_scope']])
    if any(' · ' in field or not field.isprintable() for field in fields):
        raise ValueError('无法唯一标识云端模型，请检查配置名称和模型 ID')
    return ' · '.join(fields)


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
            ident = uuid4().hex
            digest = policy_digest([action,resource,agents])
            db.execute("INSERT INTO approvals VALUES(?,?,'*',?,?,?,'','project',?,?)",
                       (ident,path,action,resource,digest,now+security.PROJECT_TTL,epoch))
            db.executemany('INSERT INTO approval_agents VALUES(?,?)',((ident,agent) for agent in agents))
            security.log(db,path,'*',action,resource,'project')
    return dict(ok=True,mode=options['mode'],grants=len(grants))

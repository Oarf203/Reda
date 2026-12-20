"""Reusable model assignments for newly created projects."""
from contextlib import closing
from reda.core.jsonio import load_json, store
from reda.model import providers
from reda.model.profiles import binding, binding_names
from reda.model.thread_store import connection
from reda.pipeline import stages

SCOPES = ('project', *stages.IDS)


def path():
    return providers.settings_path().with_name('project-model-scheme.json')


def get(config=None):
    if not path().exists():
        return {'mode': 'default', 'routes': {}}
    value = load_json(path())
    names = binding_names(config if config is not None else providers.settings())
    # Never silently replace a deleted assignment with another provider.
    routes = value['routes']
    if any(ref and ref not in names for ref in routes.values()):
        value['mode'] = 'default'
        value['needs_review'] = True
    value['routes'] = {scope: names.get(ref, '') for scope, ref in routes.items()}
    return value


def validate(routes, config):
    profiles = config['profiles']
    if not isinstance(routes, dict) or set(routes) != set(SCOPES):
        raise ValueError('请配置项目主代理和全部 13 道工序')
    for scope, profile in routes.items():
        if not isinstance(profile, str) or (profile not in profiles and (scope == 'project' or profile != '')):
            raise ValueError('模型配置已失效，请重新选择')


def save(data):
    mode = data.get('mode')
    if mode not in ('default', 'custom'):
        raise ValueError('未知模型方案')
    config = providers.settings()
    routes = get(config)['routes']
    if mode == 'custom':
        routes = data.get('routes')
        validate(routes, config)
    value = {'mode': mode, 'routes': {s:binding(config, p) for s,p in routes.items()}}
    path().parent.mkdir(parents=True, exist_ok=True)
    store(path(), value)
    return {'mode': mode, 'routes': routes}


def _apply_defaults(project):
    from reda.model.library import apply_defaults
    try:
        apply_defaults(project)
    except (OSError, ValueError):
        pass


def create(project, mode):
    if mode == 'default':
        result = stages.init(project)
        _apply_defaults(project)
        return result
    if mode != 'custom':
        raise ValueError('未知模型方案')
    config = providers.settings()
    scheme = get(config)
    if scheme.get('needs_review'):
        raise ValueError('方案中的模型已删除，请先重新保存项目模型方案')
    routes = scheme['routes']
    validate(routes, config)
    result = stages.init(project)
    _apply_defaults(project)
    with closing(connection(project)) as db, db:
        db.executemany("INSERT INTO agents(scope,profile,role) VALUES(?,?,'')",
                       ((s,binding(config,p)) for s,p in routes.items()))
    return result

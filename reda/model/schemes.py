"""Reusable model assignments for newly created projects."""
from contextlib import closing
from reda.core.jsonio import load_json, store
from reda.model import providers
from reda.model.thread_store import connection
from reda.pipeline import stages

SCOPES = ('project', *stages.IDS)


def path():
    return providers.settings_path().with_name('project-model-scheme.json')


def get():
    return load_json(path()) if path().exists() else {'mode': 'default', 'routes': {}}


def validate(routes):
    profiles = providers.settings()['profiles']
    if not isinstance(routes, dict) or set(routes) != set(SCOPES):
        raise ValueError('请配置项目主代理和全部 13 道工序')
    for scope, profile in routes.items():
        if not isinstance(profile, str) or (profile not in profiles and (scope == 'project' or profile != '')):
            raise ValueError('模型配置已失效，请重新选择')


def save(data):
    mode = data.get('mode')
    if mode not in ('default', 'custom'):
        raise ValueError('未知模型方案')
    routes = get()['routes']
    if mode == 'custom':
        routes = data.get('routes')
        validate(routes)
    value = {'mode': mode, 'routes': routes}
    path().parent.mkdir(parents=True, exist_ok=True)
    store(path(), value)
    return value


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
    routes = get()['routes']
    validate(routes)
    result = stages.init(project)
    _apply_defaults(project)
    with closing(connection(project)) as db, db:
        db.executemany("INSERT INTO agents(scope,profile,role) VALUES(?,?,'')", routes.items())
    return result

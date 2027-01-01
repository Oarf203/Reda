"""Stage templates: reusable rule cards with default skills and plugin switches."""
import re

from reda.core.arguments import reject_if, require
from reda.core.config import settings_path
from reda.core.jsonio import edit, optional_settings

DEFAULT = 'review'
KINDS = ('review', 'netlist', 'drc')


def _rule(kind, files, **extra):
    return dict(kind=kind, files=list(files), **extra)


def _builtin(tid, key, name, description, *files, kind='review', skills=('review',), **limits):
    # The installed rule cards in steps/ are checked independently against this contract.
    if key and kind=='review':
        files = (*files, f'reviews/{key}.json')
    return tid, dict(name=name, builtin=key, description=description, rule=_rule(kind, files, **limits),
                     skills=list(skills), disabled=[], tags=[tid,key] if key else [tid])


BUILTIN_TEMPLATES = dict([
    _builtin('research', 'P1', '调研和可行性分析', '根据项目想法调研来源、比较方案、判断可行性并列出风险，报告直接交给需求确认',
             'refs/refs.md', kind='handoff'),
    _builtin('spec', 'P0', '需求确认', '汇总调研结果、询问用户、明确验收标准，合并核对调研与需求后一次签认',
             'spec.md', skills=('spec',)),
    _builtin('architecture', 'P2', '架构选型', '系统方案、模块边界与接口', 'arch.md'),
    _builtin('power', 'P3', '电源树', '电源轨、工作区间与功耗余量', 'power.md'),
    _builtin('schematic', 'P4', '原理图', '原理图接线、网表与独立引脚意图', 'schematic.net', 'intent.json', kind='netlist'),
    _builtin('footprint', 'P5', '器件封装', '器件型号、封装与引脚对应', 'parts.csv'),
    _builtin('layout', 'P6', '布局', '器件布局、板框与去耦距离', 'placement.json', max_decoupling_mm=3.0),
    _builtin('routing', 'P7', '布线', '走线与网络一致性', 'routing.md'),
    _builtin('erc', 'P8', '电气检查', '电气规则检查与 DRC 报告', 'pcb-drc.json', kind='drc'),
    _builtin('dfm', 'P9', '可制造性', '制造约束与可采购性', 'dfm.md'),
    _builtin('manufacturing', 'P10', '制造包', '制造文件与交付清单', 'fab-manifest.json'),
    _builtin('prototype', 'P11', '首件验证', '首件测试条件、测量记录与验收差异',
             'first-article.md', skills=('spec','review')),
    _builtin('retrospective', 'P12', '复盘', '复盘结论、未解决问题与适用条件', 'review.md', skills=('handoff','review')),
    _builtin(DEFAULT, None, '通用评审', '自定义工序的默认评审模板', 'stages/{key}/result.md', 'stages/{key}/review.json'),
])

BUILTIN_KEYS = {spec['builtin']: tid for tid, spec in BUILTIN_TEMPLATES.items() if spec.get('builtin')}


def _config():
    return settings_path().with_name('capability-templates.json')


def user_templates():
    data = optional_settings(_config())
    result = {}
    for key, value in data.items():
        try:
            result[key] = _normalize(key, value, user=True)
        except ValueError:
            continue
    return result


def _check_name(value):
    require(isinstance(value, str) and 1 <= len(value.strip()) <= 40, '模板名称须为 1–40 字符')
    return value.strip()


def validate_rule(rule, key=None, strict=False):
    if key=='P1' and rule==_rule('handoff',['refs/refs.md']) and not strict:
        return _rule('handoff',['refs/refs.md'])
    reject_if(not isinstance(rule, dict) or rule.get('kind') not in KINDS, '工序规则类型无效')
    reject_if(set(rule) - {'kind', 'files', 'max_decoupling_mm'}, '工序规则包含未知字段')
    files = rule.get('files')
    if not isinstance(files, list) or not 1 <= len(files) <= 4 or not all(isinstance(f, str) for f in files):
        raise ValueError('工序规则需要 1–4 个输入文件')
    files = [f.replace('{key}', key) if key else f for f in files]
    for name in files:
        reject_if(not name or name.startswith('/') or '\\' in name or '..' in name.split('/'), '工序规则文件路径无效')
        if strict and key and not name.startswith(f'stages/{key}/'):
            raise ValueError('自定义工序规则文件必须位于 stages/' + key + ' 下')
    result = dict(kind=rule['kind'], files=files)
    if 'max_decoupling_mm' in rule:
        value = rule['max_decoupling_mm']
        reject_if(isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0, '去耦距离上限无效')
        result['max_decoupling_mm'] = value
    return result


def _check_prefs(spec):
    skills = spec.get('skills', [])
    disabled = spec.get('disabled', [])
    if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills) or len(skills) > 4:
        raise ValueError('模板默认技能须为不超过 4 个字符串')
    require(isinstance(disabled, list) and all(isinstance(s, str) for s in disabled), '模板默认插件须为字符串列表')
    return list(dict.fromkeys(skills)), list(dict.fromkeys(disabled))


def _normalize(tid, spec, user=False):
    require(isinstance(tid, str) and re.fullmatch(r'[a-z][a-z0-9-]{0,31}', tid), '模板编号须为小写字母、数字和连字符')
    require(isinstance(spec, dict), '模板格式无效')
    name = _check_name(spec.get('name'))
    rule = validate_rule(spec.get('rule'), None if user else spec.get('builtin'))
    skills, disabled = _check_prefs(spec)
    tags = spec.get('tags', [tid])
    require(isinstance(tags, list) and all(isinstance(t, str) for t in tags), '模板标签无效')
    return dict(id=tid, name=name, builtin=None if user else spec.get('builtin'),
                description=str(spec.get('description', ''))[:200], rule=rule,
                skills=skills, disabled=disabled, tags=list(dict.fromkeys([tid, *tags])),
                user=user)


def builtin_for(key):
    tid = BUILTIN_KEYS.get(key)
    return _normalize(tid, BUILTIN_TEMPLATES[tid]) if tid else None


def get(tid):
    if not isinstance(tid, str):
        return None
    tid = BUILTIN_KEYS.get(tid, tid)  # Pre-template defaults used the stable stage key.
    if tid in BUILTIN_TEMPLATES:
        return _normalize(tid, BUILTIN_TEMPLATES[tid])
    return user_templates().get(tid)


def list_all():
    return [_normalize(tid, spec) for tid, spec in BUILTIN_TEMPLATES.items()] + list(user_templates().values())


def rule_for(tid, key):
    template = get(tid)
    require(template, '未知工序模板')
    if template['builtin']:
        reject_if(key != template['builtin'], '内置模板只能用于对应内置工序')
        return dict(template['rule'])
    return validate_rule(template['rule'], key, strict=True)


def save_user(tid, spec):
    reject_if(tid in BUILTIN_TEMPLATES or tid in BUILTIN_KEYS, '不能覆盖内置模板')
    require(isinstance(spec, dict) and isinstance(spec.get('rule'), dict), '模板格式无效')
    rule = dict(spec['rule'])
    files = rule.get('files')
    if isinstance(files, list) and all(isinstance(f, str) for f in files):
        rule['files'] = [f if f.startswith('stages/{key}/') else 'stages/{key}/' + f.rsplit('/', 1)[-1]
                         for f in files]
    normalized = _normalize(tid, dict(spec, rule=rule), user=True)
    with edit(_config(),load=user_templates) as data:
        data[tid] = {k: normalized[k] for k in ('name', 'description', 'rule', 'skills', 'disabled', 'tags')}
    return normalized


def delete_user(tid):
    reject_if(tid in BUILTIN_TEMPLATES or tid in BUILTIN_KEYS, '不能删除内置模板')
    with edit(_config(),load=user_templates) as data:
        require(tid in data, '未找到该工序模板')
        del data[tid]
    return dict(id=tid, deleted=True)


def validate_rule_for(tid, key, rule):
    template = get(tid)
    require(template, '未知工序模板')
    return validate_rule(rule, key if template['builtin'] is None else None)

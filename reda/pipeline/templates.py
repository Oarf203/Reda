"""Stage templates: reusable rule cards with default skills and plugin switches."""
import json
import re

from reda.core.config import settings_path
from reda.core.jsonio import load_json, store
from reda.core.locks import exclusive

DEFAULT = 'review'
KINDS = ('review', 'netlist', 'drc')


def _rule(kind, files, **extra):
    return dict(kind=kind, files=list(files), **extra)


BUILTIN_TEMPLATES = {
    'research': dict(name='调研和可行性分析', builtin='P1', description='根据项目想法调研来源、比较方案、判断可行性并列出风险，报告直接交给需求确认',
                     rule=_rule('handoff', ['refs/refs.md']),
                     skills=['review'], disabled=[], tags=['research', 'P1']),
    'spec': dict(name='需求确认', builtin='P0', description='汇总调研结果、询问用户、明确验收标准，合并核对调研与需求后一次签认',
                 rule=_rule('review', ['spec.md', 'reviews/P0.json']),
                 skills=['spec'], disabled=[], tags=['spec', 'P0']),
    'architecture': dict(name='架构选型', builtin='P2', description='系统方案、模块边界与接口',
                         rule=_rule('review', ['arch.md', 'reviews/P2.json']),
                         skills=['review'], disabled=[], tags=['architecture', 'P2']),
    'power': dict(name='电源树', builtin='P3', description='电源轨、工作区间与功耗余量',
                  rule=_rule('review', ['power.md', 'reviews/P3.json']),
                  skills=['review'], disabled=[], tags=['power', 'P3']),
    'schematic': dict(name='原理图', builtin='P4', description='原理图接线、网表与独立引脚意图',
                      rule=_rule('netlist', ['schematic.net', 'intent.json']),
                      skills=['review'], disabled=[], tags=['schematic', 'P4']),
    'footprint': dict(name='器件封装', builtin='P5', description='器件型号、封装与引脚对应',
                      rule=_rule('review', ['parts.csv', 'reviews/P5.json']),
                      skills=['review'], disabled=[], tags=['footprint', 'P5']),
    'layout': dict(name='布局', builtin='P6', description='器件布局、板框与去耦距离',
                   rule=_rule('review', ['placement.json', 'reviews/P6.json'], max_decoupling_mm=3.0),
                   skills=['review'], disabled=[], tags=['layout', 'P6']),
    'routing': dict(name='布线', builtin='P7', description='走线与网络一致性',
                    rule=_rule('review', ['routing.md', 'reviews/P7.json']),
                    skills=['review'], disabled=[], tags=['routing', 'P7']),
    'erc': dict(name='电气检查', builtin='P8', description='电气规则检查与 DRC 报告',
                rule=_rule('drc', ['pcb-drc.json']),
                skills=['review'], disabled=[], tags=['erc', 'P8']),
    'dfm': dict(name='可制造性', builtin='P9', description='制造约束与可采购性',
                rule=_rule('review', ['dfm.md', 'reviews/P9.json']),
                skills=['review'], disabled=[], tags=['dfm', 'P9']),
    'manufacturing': dict(name='制造包', builtin='P10', description='制造文件与交付清单',
                          rule=_rule('review', ['fab-manifest.json', 'reviews/P10.json']),
                          skills=['review'], disabled=[], tags=['manufacturing', 'P10']),
    'prototype': dict(name='首件验证', builtin='P11', description='首件测试条件、测量记录与验收差异',
                      rule=_rule('review', ['first-article.md', 'reviews/P11.json']),
                      skills=['spec', 'review'], disabled=[], tags=['prototype', 'P11']),
    'retrospective': dict(name='复盘', builtin='P12', description='复盘结论、未解决问题与适用条件',
                          rule=_rule('review', ['review.md', 'reviews/P12.json']),
                          skills=['handoff', 'review'], disabled=[], tags=['retrospective', 'P12']),
    DEFAULT: dict(name='通用评审', builtin=None, description='自定义工序的默认评审模板',
                  rule=_rule('review', ['stages/{key}/result.md', 'stages/{key}/review.json']),
                  skills=['review'], disabled=[], tags=['review']),
}

BUILTIN_KEYS = {spec['builtin']: tid for tid, spec in BUILTIN_TEMPLATES.items() if spec.get('builtin')}


def _config():
    return settings_path().with_name('capability-templates.json')


def user_templates():
    path = _config()
    if not path.exists():
        return {}
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    result = {}
    for key, value in data.items():
        try:
            result[key] = _normalize(key, value, user=True)
        except ValueError:
            continue
    return result


def _check_name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 40:
        raise ValueError('模板名称须为 1–40 字符')
    return value.strip()


def validate_rule(rule, key=None, strict=False):
    if key=='P1' and rule==_rule('handoff',['refs/refs.md']) and not strict:
        return _rule('handoff',['refs/refs.md'])
    if not isinstance(rule, dict) or rule.get('kind') not in KINDS:
        raise ValueError('工序规则类型无效')
    if set(rule) - {'kind', 'files', 'max_decoupling_mm'}:
        raise ValueError('工序规则包含未知字段')
    files = rule.get('files')
    if not isinstance(files, list) or not 1 <= len(files) <= 4 or not all(isinstance(f, str) for f in files):
        raise ValueError('工序规则需要 1–4 个输入文件')
    files = [f.replace('{key}', key) if key else f for f in files]
    for name in files:
        if not name or name.startswith('/') or '\\' in name or '..' in name.split('/'):
            raise ValueError('工序规则文件路径无效')
        if strict and key and not name.startswith(f'stages/{key}/'):
            raise ValueError('自定义工序规则文件必须位于 stages/' + key + ' 下')
    result = dict(kind=rule['kind'], files=files)
    if 'max_decoupling_mm' in rule:
        value = rule['max_decoupling_mm']
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError('去耦距离上限无效')
        result['max_decoupling_mm'] = value
    return result


def _check_prefs(spec):
    skills = spec.get('skills', [])
    disabled = spec.get('disabled', [])
    if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills) or len(skills) > 4:
        raise ValueError('模板默认技能须为不超过 4 个字符串')
    if not isinstance(disabled, list) or not all(isinstance(s, str) for s in disabled):
        raise ValueError('模板默认插件须为字符串列表')
    return list(dict.fromkeys(skills)), list(dict.fromkeys(disabled))


def _normalize(tid, spec, user=False):
    if not isinstance(tid, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', tid):
        raise ValueError('模板编号须为小写字母、数字和连字符')
    if not isinstance(spec, dict):
        raise ValueError('模板格式无效')
    name = _check_name(spec.get('name'))
    rule = validate_rule(spec.get('rule'), None if user else spec.get('builtin'))
    skills, disabled = _check_prefs(spec)
    tags = spec.get('tags', [tid])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError('模板标签无效')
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
    if tid in BUILTIN_TEMPLATES:
        return _normalize(tid, BUILTIN_TEMPLATES[tid])
    if tid in BUILTIN_KEYS:  # legacy default keyed by builtin stage key
        return get(BUILTIN_KEYS[tid])
    data = user_templates().get(tid)
    return data


def list_all():
    result = []
    for tid, spec in BUILTIN_TEMPLATES.items():
        result.append(_normalize(tid, spec))
    for tid, spec in user_templates().items():
        result.append(spec)
    return result


def rule_for(tid, key):
    template = get(tid)
    if not template:
        raise ValueError('未知工序模板')
    if template['builtin']:
        if key != template['builtin']:
            raise ValueError('内置模板只能用于对应内置工序')
        return dict(template['rule'])
    return validate_rule(template['rule'], key, strict=True)


def save_user(tid, spec):
    if tid in BUILTIN_TEMPLATES or tid in BUILTIN_KEYS:
        raise ValueError('不能覆盖内置模板')
    if not isinstance(spec, dict) or not isinstance(spec.get('rule'), dict):
        raise ValueError('模板格式无效')
    rule = dict(spec['rule'])
    files = rule.get('files')
    if isinstance(files, list) and all(isinstance(f, str) for f in files):
        rule['files'] = [f if f.startswith('stages/{key}/') else 'stages/{key}/' + f.rsplit('/', 1)[-1]
                         for f in files]
    normalized = _normalize(tid, dict(spec, rule=rule), user=True)
    data = user_templates()
    data[tid] = {k: normalized[k] for k in ('name', 'description', 'rule', 'skills', 'disabled', 'tags')}
    path = _config()
    path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive(path.with_suffix('.lock')):
        store(path, data)
    return normalized


def delete_user(tid):
    if tid in BUILTIN_TEMPLATES or tid in BUILTIN_KEYS:
        raise ValueError('不能删除内置模板')
    data = user_templates()
    if tid not in data:
        raise ValueError('未找到该工序模板')
    del data[tid]
    path = _config()
    with exclusive(path.with_suffix('.lock')):
        store(path, data)
    return dict(id=tid, deleted=True)


def validate_rule_for(tid, key, rule):
    template = get(tid)
    if not template:
        raise ValueError('未知工序模板')
    return validate_rule(rule, key if template['builtin'] is None else None)

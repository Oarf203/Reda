"""Render a draft for the existing spec.md reader without granting approval."""
from html import escape
import re

from . import LABELS


def _quote(text):
    return re.sub(r'([\\`*_\[\]|!])',r'\\\1',escape(' '.join(text.split()),quote=False))


def _value(item):
    op,value = item['operator'],item['value']
    if type(value) is bool:
        return '优先' if op=='prefer' else ('需要' if value else '不需要')
    if op=='range':
        left,right = item.get('exclusive',(False,False))
        text = ('(' if left else '[')+f'{value[0]}, {value[1]}'+(')' if right else ']')
    else:
        prefix = {'eq':'','approx':'约 ','max':'≤ ','min':'≥ ','lt':'< ','gt':'> '}[op]
        text = prefix+(' × '.join(map(str,value)) if isinstance(value,list) else str(value))
    return (text+' '+item['unit']).strip()


def render(draft):
    state = '存在冲突，暂停检索' if draft['conflicts'] else '待人工复核'
    lines = [f'# 需求规格草案 · {state}', '', '## 用户原话', '',
             '> '+_quote(draft['source']['text']), '', '## 已提取的条件', '']
    for key,item in draft['fields'].items():
        lines.append(f"- {LABELS[key]}：{_value(item)}")
    if draft['conflicts']:
        lines.extend(['','## 冲突或无效条件',''])
        for conflict in draft['conflicts']:
            quotes = dict.fromkeys(i['evidence']['quote'] for i in conflict['items'])
            lines.append(f"- 待核实 · {LABELS[conflict['field']]}："+'；'.join(map(_quote,quotes)))
    if draft['unparsed']:
        lines.extend(['','## 需要人工解释的原话',''])
        lines.extend('- 待解释 · '+_quote(e['quote']) for e in draft['unparsed'])
    if draft['pending']:
        lines.extend(['','## 待确认',''])
        lines.extend('- 待确认 · '+item['question'] for item in draft['pending'])
    return '\n'.join(lines)+'\n'

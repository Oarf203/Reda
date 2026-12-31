"""Bounded user choices. No question or answer is an executable grant."""
import json
from reda.core.arguments import InvalidArguments
from reda.core.digest import fingerprint

NAME = 'ask_user_question'
GROUP_SIZE = 4
DESCRIPTION = ('向用户澄清需求或比较方案。questions 为 1–4 项数组，每项含 question，'
               '可选 impact、options（2–4 个 {label,description?}）、recommended（选项原文）、reason、multi（布尔）。'
               'recommended 必须逐字匹配一个 label 并给出 reason，否则省略这两项。允许自填。不得询问授权、密钥或签认。')


def parameters():
    def string(n):
        return dict(type='string',minLength=1,maxLength=n)
    def obj(properties,*required):
        return dict(type='object',properties=properties,required=list(required),additionalProperties=False)
    option = obj(dict(label=string(64),description=string(180)),'label')
    question = obj(dict(question=string(240),impact=string(180),multi=dict(type='boolean'),
                        recommended=string(64),reason=string(180),
                        options=dict(type='array',minItems=2,maxItems=4,items=option)),'question')
    return obj(dict(questions=dict(type='array',minItems=1,maxItems=4,items=question)),'questions')


def _text(value,limit):
    if (not isinstance(value,str) or not value.strip() or len(value)>limit or
            any(not c.isprintable() and c not in '\n\r\t' for c in value)):
        raise InvalidArguments(f'请输入 1–{limit} 个可见字符')
    return value.strip()


def validate(args, *, omit_invalid_recommendation=False):
    # Never accept an answer, approval, identity or free-form command from a model.
    if not isinstance(args,dict) or set(args)!={'questions'}:
        raise InvalidArguments('ask_user_question 仅接受 questions 数组')
    questions = args['questions']
    if not isinstance(questions,list) or not 1<=len(questions)<=4:
        raise InvalidArguments('请一次提问 1–4 项')
    result = []
    for q in questions:
        if (not isinstance(q,dict) or set(q)-{'question','impact','options','recommended','reason','multi'}
                or type(q.get('multi',False)) is not bool):
            raise InvalidArguments('请检查问题字段和多选标记')
        item = dict(question=_text(q.get('question'),240))
        if any(old['question']==item['question'] for old in result):
            raise InvalidArguments('同一问题只能提交一次')
        for field in ('impact','reason'):
            if field in q:
                item[field] = _text(q[field],180)
        if 'options' in q:
            if not isinstance(q['options'],list) or not 2<=len(q['options'])<=4:
                raise InvalidArguments('请给出 2–4 个备选项，纯填空请省略 options')
            options, labels = [],set()
            for raw in q['options']:
                opt = dict(label=raw) if isinstance(raw,str) else raw
                if not isinstance(opt,dict) or set(opt)-{'label','description'}:
                    raise InvalidArguments('选项仅含 label 和可选 description')
                label = _text(opt.get('label'),64)
                if label in labels:
                    raise InvalidArguments('选项不能重名')
                labels.add(label)
                options.append(dict(label=label))
                if 'description' in opt:
                    options[-1]['description'] = _text(opt['description'],180)
            item.update(options=options,multi=q.get('multi',False))
            if 'recommended' in q:
                recommended = _text(q['recommended'],64)
                if recommended in labels and item.get('reason'):
                    item['recommended'] = recommended
                elif omit_invalid_recommendation:
                    # Keep the user's choice open. Never infer a label or a reason.
                    item.pop('reason',None)
                else:
                    raise InvalidArguments('推荐项须匹配 label 并说明 reason')
        elif q.get('multi') or 'recommended' in q:
            raise InvalidArguments('多选或推荐需要提供选项')
        result.append(item)
    return dict(questions=result)


def for_dialogue(args):
    """Repair one oversized request as at most two independently valid groups."""
    items = args.get('questions') if isinstance(args,dict) else None
    if (not isinstance(items,list) or set(args)!={'questions'}
            or not GROUP_SIZE<len(items)<=2*GROUP_SIZE):
        return validate(args,omit_invalid_recommendation=True)
    result = []
    for start in (0,GROUP_SIZE):
        group = validate(dict(questions=items[start:start+GROUP_SIZE]),omit_invalid_recommendation=True)
        result.extend(group['questions'])
    if len({q['question'] for q in result})!=len(result):
        raise InvalidArguments('同一问题只能提交一次')
    return dict(questions=result)


def visible(state):
    offset = len(state.get('group_answers',[]))
    return state['questions'][offset:offset+GROUP_SIZE]


def bind(items):
    return [dict(q,id='q'+str(i+1)) for i,q in enumerate(items)]


def key(q):
    return fingerprint({k:v for k,v in q.items() if k!='id'})


def answers(items,values,*,allow_proposal=False):
    if not isinstance(values,dict) or set(values)!={q['id'] for q in items}:
        raise ValueError('答复与待回答问题不匹配，请刷新')
    rows = []
    for q in items:
        value = values[q['id']]
        row = dict(question=q['question'],status='user_draft')
        if 'field' in q:
            row['field'] = q['field']
        if not isinstance(value,dict) or len(value)!=1:
            raise ValueError('每题请提交一种答复')
        if 'text' in value:
            row['text'] = _text(value['text'],500)
        elif 'selected' in value:
            picks = value['selected']
            options = q.get('options',[])
            if (not isinstance(picks,list) or not 1<=len(picks)<=(len(options) if q.get('multi') else 1)
                    or any(type(i) is not int or not 0<=i<len(options) for i in picks)
                    or len(set(picks))!=len(picks)):
                raise ValueError('选项无效，请重新核对')
            row['selected'] = [options[i]['label'] for i in picks]
            row['text'] = '、'.join(row['selected'])
        elif allow_proposal and value.get('propose') is True:
            row.update(status='unknown',text='请 Reda 拟案，列出假设，仍待确认')
        elif value.get('defer') is True:
            row['text'] = '待定'
        else:
            raise ValueError('请填写答复或明确选择待定')
        if row['text'] in ('暂不回答','待定','以后决定','不确定','不知道','跳过'):
            row['status'] = 'unknown'
        rows.append(row)
    return rows


def apply(frame,rows):
    """Finish the existing native pair or text receipt in place, never call the tool twice."""
    step = frame['receipts'][-1]
    context = frame['context']
    context['user_inputs'] = (context.get('user_inputs',[])+rows)[-12:]
    if step['tool']==NAME:
        step.update(status='completed',result=dict(answers=rows,status='completed'))
        if frame['wire'] and frame['wire'][-1].get('role')=='tool':
            frame['wire'][-1]['content'] = json.dumps(step['result'],ensure_ascii=False)
    if not frame['wire']:
        from .receipts import text_receipts
        context['receipts'] = text_receipts(frame['receipts'])
    frame['first_turn'] = False
    frame['redirect'] = False


def display(rows):
    return '\n'.join(r['question']+' → '+r['text'] for r in rows)

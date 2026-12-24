"""T-03/04. Reusable question keys and bounded, offline reference discovery."""
import re
from reda import requirements
from reda.core import security
from reda.core.digest import fingerprint

EN = dict(breathing='breathing LED', led='LED', blink='blinking LED', usb_c='USB-C',
          inverter='inverter', full_bridge='full bridge', unipolar_spwm='unipolar SPWM',
          digital_pi='digital PI', charging='charger', lithium='Li-ion',
          temperature_humidity='temperature humidity', oled='OLED', loss_budget='power loss',
          bluetooth='Bluetooth', wifi='Wi-Fi', wireless='wireless', low_power='low power',
          fan='fan', ntc='NTC thermistor')
TOPOLOGIES = {'full_bridge','unipolar_spwm','digital_pi'}
DEFER = {'不确定','不知道','以后决定','待定','暂不回答','跳过'}


def example():
    return dict(text='做一块 Type-C 供电的呼吸灯，单板 10 元以内，尽量小。')


def _questions(raw, answers):
    fields = raw['fields']
    pending = {p['field']:p['question'] for p in raw['pending']}
    items = {}
    def ask(key, title, effect, quotes=None):
        if key in items:
            return
        items[key] = dict(field=key, question=title, impact=effect, quotes=quotes or [])
    for conflict in raw['conflicts']:
        k = conflict['field']
        ask(k, pending[k], '条件不一致；请修改原话后复核。', list(dict.fromkeys(
            x['evidence']['quote'] for x in conflict['items'])))
    if 'function' in pending:
        ask('function', pending['function'], '决定检索方向和必要模块')
    if (fields.get('usb_c',{}).get('value') and not {'runtime_h','capacity_mah'} & fields.keys()
            and not re.search('只接线|仅插电|拔线后|拔掉.*[亮灭]|无需续航', raw['source']['text'])):
        run = '亮' if any(fields.get(k,{}).get('value') for k in ('led','breathing','blink')) else '工作'
        ask('runtime', f'只接线使用，还是拔线后也要{run}？若要续航，电源由什么提供？',
            '决定是否考虑储能、充电和保护')
    if 'isolation' in pending:
        ask('isolation', pending['isolation'], '限制拓扑、供电域与安全间距')
    if 'cost_cny' in fields:
        quoted = fields['cost_cny']['evidence'][0]['quote']
        if not (re.search('含板|含焊接|物料成本|元件成本|仅元件',raw['source']['text'])
                and re.search(r'\d+\s*[块片套]',raw['source']['text'])):
            ask('pricing', '预算仅算元件，还是含板和焊接？预计做几块？', '决定报价阶梯与固定费用分摊', [quoted])
    for key in ['input_v','output_w','load_range','output_v','board_mm',*pending]:
        if key not in pending or key == 'controller':
            continue
        if key == 'board_mm':
            ask(key, '外壳和接口位置固定吗？能提供最大长宽高或开孔图吗？', '决定板框、插拔方向与限高')
        elif key == 'unparsed':
            ask(key, pending[key], '仅作为原话保留，不自动转为规格', [p['quote'] for p in raw['unparsed']])
        else:
            ask(key, pending[key], '用于筛选候选和确定验收方法')
    replies, unknown, questions = {}, [], []
    for key, item in items.items():
        related = {'runtime':['usb_c','lithium','charging'], 'pricing':['cost_cny'],
                   'input_v':['usb_c','charging','battery_v'], 'brightness':['color','led'],
                   'board_mm':['usb_c','oled']}.get(key,[])
        token = fingerprint([item,[(k,fields[k]['value'],fields[k]['operator'])
                                  for k in [key,*related] if k in fields]])
        item['token'] = token
        answer = answers.get(key, '')
        if isinstance(answer, dict):
            answer = answer.get('text','') if answer.get('token') == token else ''
        if not isinstance(answer, str) or len(answer)>500:
            raise ValueError('每项答复限 500 字')
        answer = answer.strip()
        if answer:
            deferred = answer in DEFER
            replies[key] = dict(text=answer, token=token, status='unknown' if deferred else 'user_draft')
            if deferred or key in {c['field'] for c in raw['conflicts']}:
                unknown.append(key)
        else:
            unknown.append(key)
            questions.append(item)
    if 'runtime' in items and 'runtime' not in replies:
        # Keep the unknown on record, but don't ask about voltage until the user
        # has selected a source. Explicit contradictions always stay first.
        questions = [q for q in questions if q['field']!='input_v' or q['quotes']]
    return questions[:3], replies, unknown


def _draft_fields(raw, replies):
    """Only parse answers for the corresponding missing field. Never sign them."""
    fields = {}
    blocked = {c['field'] for c in raw['conflicts']}
    for key, prefix in [('input_v','输入'),('output_v','输出'),('output_w','输出功率'),
                        ('board_mm','板尺寸'),('period_s','呼吸周期'),('cost_cny','成本')]:
        if key in raw['fields'] or key in blocked or replies.get(key,{}).get('status')!='user_draft':
            continue
        value = replies[key]['text']
        answer = requirements.parse(prefix+value if value[:1].isdigit() else value)
        if not answer['conflicts'] and not answer['unparsed'] and key in answer['fields']:
            fields[key] = dict(answer['fields'][key],status='user_draft',reply=value)
    return fields


def _queries(raw, parts):
    fields = raw['fields']
    terms = [(k, requirements.FEATURES[k][0], EN[k]) for k in EN if fields.get(k,{}).get('value') is True]
    search = requirements._search(fields, False) or {}
    voltage = search.get('voltage','')
    result = []
    def add(kind, zh, en, v=''):
        if not zh or len(zh)>160 or len(en)>160:
            return
        result.append(dict(kind=kind, query=zh, english=en, voltage=v))
    add('system',' '.join(x[1] for x in terms),' '.join(x[2] for x in terms),voltage)
    if not isinstance(parts,list) or len(parts)>8:
        raise ValueError('最多指定 8 个完整料号')
    for part in parts:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/+~-]{1,63}',part):
            raise ValueError('请输入完整订货料号')
        add('part',part,part)
    for kind in ('module','topology'):
        for k, zh, en in terms:
            if (k in TOPOLOGIES) == (kind=='topology'):
                add(kind,zh,en)
    return result


def rank(rows):
    """Prefer useful evidence, then diverse representative topologies; no votes by mirrors."""
    def order(r):
        return (bool(r['conflicts']), r['scope']!='system_review', not r['measured'],
                -(r.get('score') or 0), -len(r['matched']), not r['cached'], r['id'])
    seen, topologies, first, later = set(), set(), [], []
    for row in sorted(rows, key=order):
        tags = {(key,row[key]) for key in ('digest','upstream','id') if row.get(key)}
        duplicate = bool(tags & seen)
        seen.update(tags)
        if duplicate:
            continue
        key = (row['scope'], tuple(row['branches']))
        (later if key in topologies else first).append(row)
        topologies.add(key)
    return sorted(first+later, key=lambda r:(bool(r['conflicts']), r['scope']!='system_review'))


def _lookup(index, lookup, query, raw):
    from reda.references import analysis, service
    result = lookup(query['query'],query['voltage'])
    system = requirements._search(raw['fields'],False) or {}
    envelope = service.parse_voltage(system.get('voltage',''))
    records = index.get_many(('candidate','analysis'), [x['id'] for x in result['candidates']])
    rows = []
    for hit in result['candidates']:
        cid = hit['id']
        c = records['candidate',cid]
        report = records.get(('analysis',cid),{})
        if query['kind']=='part':
            # Token matching in the legacy service is deliberately fuzzy. Never
            # count a nearby suffix as an exact part match.
            evidence = index.get('retrieval-v1',cid,{})
            text = ' '.join([c['title'],c['tags'],*(f['path'] for f in c['files']),
                             *(b['text'] for b in evidence.get('boards',[]))])
            token = r'(?<![A-Za-z0-9_+~-])'+re.escape(query['query'])+r'(?![A-Za-z0-9_+~-])'
            if not re.search(token,text,re.I):
                continue
        # Even for a narrower module hit keep the system conflict visible.
        # Otherwise a later, easier query could hide a known supply mismatch.
        rating = analysis.evaluate(c,report,query['query'],envelope)
        digests = sorted(f['sha256'] for f in c['files'] if f.get('sha256') and f['kind'] in ('pcb','netlist','project','manual'))
        # A full keyword match is still only a review candidate. Other hard limits
        # (e.g. isolation or output rating) need their own evidence.
        verified = (query['kind']=='system' and rating['reuse']=='pending_review'
                    and result['voltage'] and rating['breakdown']['function']['points']==25
                    and not raw.get('draft')
                    and not raw['conflicts'] and not raw['unparsed']
                    and all((k in EN and r['value'] is True) or k=='input_v' for k,r in raw['fields'].items()))
        scope = 'research_only' if c['policy']=='research_only' else 'system_review' if verified else 'module_review'
        rows.append(dict(**hit, scope=scope, upstream=c['origin'], revision=c['revision'],
                         matched_path=query['kind'],
                         digest=fingerprint(digests) if digests else None, search=result['search'],
                         branches=rating['branches'], score=rating['score'], conflicts=rating['conflicts'],
                         pending=rating['pending'], gates=rating['gates']))
    return rows, result['warnings']


def explore(project, actor, queries, raw, limit):
    from reda.references.catalog import Index
    if project is None or not (project/'.pipeline/P0.json').is_file():
        raise ValueError('本地检索需要已初始化项目')
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError('检索轮数须为 1–8')
    from reda.references.service import local_search
    index = Index(project)
    lookup = None
    seen, rows, log, warnings = set(), [], [], []
    stagnant = 0
    reason = 'queries_exhausted'
    for query in queries:
        if len(log)>=limit:
            reason = 'budget_exhausted'
            break
        security.checkpoint()
        with security.guard(project,actor,'analysis','reference_search',query):
            if lookup is None:
                lookup = local_search(project,index)
            hits, issues = _lookup(index,lookup,query,raw)
        warnings.extend(issues)
        rows = rank(rows+hits)
        useful = {r.get('digest') or r['upstream'] for r in rows if not r['conflicts']}
        gained = useful-seen
        seen.update(useful)
        log.append(dict(query=query['query'], added=len(gained)))
        stagnant = 0 if gained else stagnant+1
        if any(r['scope']=='system_review' for r in rows):
            reason = 'local_match'
            break
        if stagnant>=2:
            reason = 'no_new_evidence'
            break
    return dict(rounds=log, stop=reason, candidates=rows[:20], warnings=warnings,
                gap=None if reason=='local_match' else '尚缺完整适配证据，不代表不存在设计。')


def preview(raw):
    return dict(questions=_questions(raw,{})[0], queries=_queries(raw,[]), authorized=False)


def evaluate(params, *, project=None, actor='project'):
    if set(params)-{'text','answers','parts','local','limit'}:
        raise ValueError('仅允许本地检索，不接受链接或外发参数')
    raw = requirements.parse(params['text'])
    answers = params.get('answers',{})
    if not isinstance(answers,dict):
        raise ValueError('answers 需要问题编号到答复的映射')
    questions, replies, unknown = _questions(raw,answers)
    draft = _draft_fields(raw,replies)
    search_context = dict(raw,fields={**raw['fields'],**draft},draft=bool(replies or params.get('parts')))
    queries = _queries(search_context,params.get('parts',[]))
    result = dict(status='CONFLICT' if raw['conflicts'] else 'DRAFT', questions=questions,
                  fields=raw['fields'], draft_fields=draft, conflicts=raw['conflicts'], replies=replies, unknown=unknown,
                  queries=queries, outbound=0, authorized=False, snapshot=raw['source']['sha256'])
    if params.get('local') is True:
        result.update(explore(project,actor,queries,search_context,params.get('limit',4)))
    return result

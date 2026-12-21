"""X-03/04/21/22: bounded, read-only review of an untrusted JSON case library.

See example() for the schema. as_of is the inclusive replay date, never wall time.
Sources are opaque locators, not files to open. Context tags match literally:
a missing tag requires clarification, a different tag excludes the case.
Reviews, measurements and waivers are *declarations*, not verifier receipts.
"""
from datetime import date
from fractions import Fraction
import re


# Trigger by block role, not by a diagnosis. These are prompts, not design limits.
_MODES = {
    'mcu': ('主控无法启动', [4, 50, 52], '供电时序、复位释放或启动配置可能不匹配',
            '比对芯片启动表与上下拉，标注电源、复位及 BOOT 采样时刻。'),
    'power': ('电源跌落或过热', [14, 29, 33, 36, 38], '负载阶跃可能暴露供电与回流瓶颈',
              '从电源引脚沿去耦和回流走一圈，标出窄颈及压降测点。'),
    'analog': ('模拟采样偏差', [16, 35, 41], '参考源和采样回流可能受开关电流干扰',
               '叠加采样、参考与开关回路，查找共享阻抗并列出误差预算。'),
    'interface': ('接口通信不稳', [10, 22, 24, 42, 54], '保护支路、端接和换层可能打断回流',
                  '沿连接器至接收端核对保护支路、端接和参考层切换。'),
    'clock': ('时钟起振或抖动风险', [15, 41, 54], '负载和干扰路径可能影响时钟',
              '核对晶体负载条件，检查两端走线与开关节点的邻近关系。'),
    'thermal': ('温升超出预算', [17, 37, 38, 56], '功耗、铜面与外壳散热条件可能不匹配',
                '列出最热工况、热源到环境的路径及待实测温度点。'),
    'assembly': ('贴装方向或空间冲突', [20, 45, 49], '封装方向、焊盘或返修空间可能不符',
                 '对照同版封装图、贴片坐标与装配模型复核方向和净空。'),
    'test': ('调试点不可达', [4, 21, 50, 62], '屏蔽罩或夹具可能遮挡探针',
             '把关键测试网络与探针、夹具净空逐点对应。'),
    'supply': ('缺料导致停产', [3, 51, 63], '单一来源或生命周期变化可能阻断采购',
               '核对有日期的交期和生命周期记录，再查替代料引脚及应用条件。'),
    'isolation': ('绝缘边界未闭合', [12, 44, 55, 66], '几何检查不能单独确认绝缘适用性',
                  '请安规负责人确认适用要求、工况与域边界，单列验证任务。'),
}
_KEY = re.compile(r'[a-z][a-z0-9_.-]{0,47}')
_TOP = 8


def _fields(obj, required='', optional=''):
    needed = set(required.split())
    allowed = needed.union(optional.split())
    if (type(obj) is not dict or len(obj) > len(allowed)
            or not needed <= obj.keys() <= allowed):
        raise ValueError('经验记录字段缺失或未声明：' + required)


def _text(value, limit=128):
    if (type(value) is not str or not 0 < len(value) <= limit
            or value.strip() != value or not value.isprintable()):
        raise ValueError('经验记录需要有界、非空且无控制字符的文本')
    return value


def _key(value):
    if not _KEY.fullmatch(_text(value, 48)):
        raise ValueError('编号和上下文键须为小写英文标识符')
    return value


def _rows(data, name, cap):
    rows = data.get(name, [])
    if type(rows) is not list or len(rows) > cap:
        raise ValueError(f'{name} 须为列表且不超过 {cap} 条')
    result = {}
    for row in rows:
        if type(row) is not dict:
            raise ValueError('经验记录须为对象')
        key = _key(row.get('id'))
        if key in result:
            raise ValueError(f'{name} 编号重复')
        result[key] = row
    return result


def _tags(obj):
    if type(obj) is not dict or len(obj) > 12:
        raise ValueError('上下文最多 12 个标签')
    return {_key(k): _text(v, 64) for k, v in obj.items()}


def _subjects(items):
    if type(items) is not list or not 1 <= len(items) <= 12:
        raise ValueError('范围须含 1～12 个节点')
    nodes = [_text(i, 64) for i in items]
    if len(set(nodes)) != len(nodes):
        raise ValueError('节点重复')
    return sorted(nodes)


def _date(value):
    value = _text(value, 10)
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError('请使用 YYYY-MM-DD 日期')
    return result


def _review(row, today, *, earliest=None):
    """Return a reason to withhold even provisional use, not approval authority."""
    if 'review' not in row:
        return '缺人工复核'
    review = row['review']
    _fields(review, 'reviewer decision on expires')
    reviewer = _text(review['reviewer'], 64)
    if review['decision'] not in ('approved', 'rejected'):
        raise ValueError('未知复核意见')
    on, expires = _date(review['on']), _date(review['expires'])
    if expires < on:
        raise ValueError('复核到期日不得早于复核日')
    if review['decision'] == 'rejected':
        return '记录为人工驳回'
    if reviewer.casefold() == row.get('requester', '').casefold():
        return '申请人不能自行复核'
    if today is None:
        return '缺复核基准日'
    if on > today or (earliest and on < earliest):
        return '复核时间与记录不符'
    if today > expires:
        return '复核已过期'
    return ''


def _card(key, title, rules, subjects, reason, todo, *, status='unknown',
          level='experience', risk='high', cost=1, **extra):
    return dict(id='experience.' + key, title=title, rules=list(rules), status=status,
                level=level, reason=reason, next=todo, subjects=list(subjects),
                risk=risk, cost=cost, **extra)


def _cases(rows, blocks, context, today, complete=False):
    ranked, matches = [], {}
    for key, row in rows.items():
        _fields(row, 'id block kind context snapshot source symptom cause change remaining', 'review')
        role = _text(row['block'])
        if role not in _MODES or row['kind'] not in ('case', 'counterexample'):
            raise ValueError('未知案例角色或类型')
        tags = _tags(row['context'])
        if not tags:
            raise ValueError('案例须限定适用上下文')
        for field in ('snapshot', 'source', 'symptom', 'cause', 'change', 'remaining'):
            _text(row[field])
        review = _review(row, today)
        shared = context.keys() & tags.keys()
        if role not in blocks or not shared or any(context[k] != tags[k] for k in shared):
            matches[key] = '案例场景不匹配'
            continue
        missing = sorted(tags.keys() - shared)
        gap = '缺少条件 ' + '、'.join(missing) if missing else ''
        matches[key] = gap or review
        counter = row['kind'] == 'counterexample'
        description = '历史反例' if counter else '历史案例'
        note = '；'.join(filter(None, [gap, review or '复核信息在期但未验真']))
        reason = (f"{description} {row['snapshot']}：{row['symptom']}；疑因：{row['cause']}；"
                  f"改动：{row['change']}；余险：{row['remaining']}。{note}；不作本版判定。")
        extra = {'question': f"本版的 {missing[0]} 是什么？"} if gap else {}
        todo = ('先确认缺失条件，再人工复核案例适用性。' if gap else
                '核对原始记录并重新复核，不直接沿用改动。' if review else
                '在本版对应节点尝试复现，独立核验原因和改动效果。')
        card = _card('case.' + key, description + '适用性', _MODES[role][1], blocks[role],
                     reason, todo, source='案例申报：' + row['source'],
                     status='unknown' if gap or review or counter else 'advice',
                     risk='high' if counter else 'medium', **extra)
        rank = (bool(gap), not counter, len(missing), -len(shared), bool(review), key)
        ranked.append((rank, card))
    cards = [card for _, card in sorted(ranked)[:None if complete else _TOP]]
    if not complete and len(ranked) > _TOP:
        cards.append(_card('case_limit', '案例候选已截断', [58, 66], [],
                           f'匹配 {len(ranked)} 条，仅展示前 {_TOP} 条，未列项不代表无风险。',
                           '补充场景条件或按功能块分批复核。', level='decision'))
    return cards, matches


def _reading(row):
    _fields(row, 'snapshot target metric unit condition kind source on value', 'uncertainty')
    for field in ('snapshot', 'target', 'metric', 'unit', 'condition', 'source'):
        _text(row[field])
    if row['kind'] not in ('measured', 'simulated', 'estimated'):
        raise ValueError('未知测量来源')
    for field in ('value', 'uncertainty'):
        if field in row:
            n = row[field]
            if type(n) not in (float, int) or not (-1e12 <= n <= 1e12) or (field == 'uncertainty' and n < 0):
                raise ValueError('测量值须有界且有限，不确定度不得为负')
    return _date(row['on'])


def _feedback(row, cases, matches, blocks, snapshot, today):
    _fields(row, 'id case change rollback direction before after', 'review')
    case = cases.get(_key(row['case']))
    if case is None or row['direction'] not in ('lower', 'higher'):
        raise ValueError('改版反馈须指向已知案例并声明目标方向')
    change, rollback = _text(row['change']), _text(row['rollback'])
    a, b = row['before'], row['after']
    start, end = _reading(a), _reading(b)
    review = _review(row, today, earliest=end)
    reasons = []
    if matches[row['case']]:
        reasons.append(matches[row['case']])
    if change != case['change']:
        reasons.append('改动与所引案例不一致')
    if not snapshot or a['snapshot'] != case['snapshot'] or b['snapshot'] != snapshot or snapshot == a['snapshot']:
        reasons.append('前后快照未与案例和本版分别绑定')
    if (a['target'] not in blocks.get(case['block'], [])
            or any(a[k] != b[k] for k in ('target', 'metric', 'unit', 'condition'))):
        reasons.append('节点、指标、单位或工况不可比')
    if not today or start > end or end > today:
        reasons.append('缺基准日或采样时序不符')
    if a['source'] == b['source']:
        reasons.append('前后记录定位重复')
    if a['kind'] != 'measured' or b['kind'] != 'measured':
        reasons.append('仿真或估算不能代替实测')
    if 'uncertainty' not in a or 'uncertainty' not in b:
        reasons.append('缺测量不确定度')
    if review:
        reasons.append(review)
    status, risk = 'unknown', 'high'
    todo = '核对原始记录，在同工况复测并由人工复核改动和回滚点。'
    if reasons:
        note = '仅作线索：' + '；'.join(reasons)
    else:
        # Compare exact JSON decimal values. Touching intervals are inconclusive.
        delta = Fraction(str(b['value'])) - Fraction(str(a['value']))
        width = Fraction(str(a['uncertainty'])) + Fraction(str(b['uncertainty']))
        detail = (f"{b['metric']}：{a['value']}±{a['uncertainty']} → "
                  f"{b['value']}±{b['uncertainty']} {b['unit']}")
        if abs(delta) <= width:
            note = detail + '，申报区间重叠，方向未决'
            todo = '复核测量误差与分辨率，再做同工况重复测量。'
        elif (delta > 0) == (row['direction'] == 'higher'):
            note = detail + '，按申报区间有改善线索'
            status, risk = 'conditional', 'medium'
            todo = '请独立核验原始测量和其他改动后再决定是否采纳案例。'
        else:
            note = detail + '，申报趋势与目标相反，疑似退化'
            status = 'conflict'
            todo = '人工复测反例并对照回滚点排查退化，不自动回滚。'
    return _card('feedback.' + row['id'], '改版反馈可信性', [56, 57, 66],
                 sorted({a['target'], b['target']}),
                 f"{change}（回滚点：{rollback}）。{note}；自报数据不证明效果或因果。",
                 todo, level='verification', status=status, risk=risk, cost=2,
                 source=f"申报：{a['source']} → {b['source']}")


def _binding(row):
    rules = row['rules']
    if (type(rules) is not list or not 1 <= len(rules) <= 12
            or any(type(r) is not int or not 1 <= r <= 66 for r in rules)
            or len(set(rules)) != len(rules)):
        raise ValueError('豁免须限定不重复的规则编号 1～66')
    snapshot, basis, scope = (_text(row[k]) for k in ('snapshot', 'basis', 'scope'))
    subjects = _subjects(row['subjects'])
    if any('*' in item or item in ('?', '全部') for item in (snapshot, basis, scope, *subjects)):
        raise ValueError('豁免须逐项限定范围，不允许通配符')
    return snapshot, basis, scope, sorted(rules), subjects


def _waivers(findings, requests, snapshot, today):
    fields = 'id snapshot basis scope rules subjects '
    bindings = {}
    for key, row in findings.items():
        _fields(row, fields + 'level')
        if row['level'] not in ('hard', 'conditional', 'objective', 'experience', 'verification', 'decision'):
            raise ValueError('未知判据类型')
        bindings[key] = _binding(row)
    for key, row in requests.items():
        _fields(row, fields + 'finding requester rationale mitigation', 'review')
        binding = _binding(row)
        target = _key(row['finding'])
        requester = _text(row['requester'], 64)
        rationale, mitigation = _text(row['rationale']), _text(row['mitigation'])
        review = _review(row, today)
        status = 'conflict'
        if target not in bindings:
            note = '未找到原判据'
        elif binding[0] != snapshot or binding != bindings[target]:
            note = '快照、依据、适用范围、规则或节点不完全一致'
        elif findings[target]['level'] in ('hard', 'verification'):
            note = '硬约束或验证义务不能以此记录替代'
        else:
            note = '范围相符'
            status = 'unknown' if review else 'conditional'
        note += '；' + (review or '复核申报在期，身份与依据未验真')
        if 'review' in row:
            record = row['review']
            note += f"（申报复核人：{record['reviewer']}，有效至 {record['expires']}）"
        yield _card('waiver.' + key, '豁免须人工复核', sorted(set(binding[3]) | {64}),
                    binding[4], f'{requester} 对 {target}（{binding[0]}，{binding[2]}）：'
                    f'{rationale}；补偿：{mitigation}。'
                    f'{note}；不授权豁免，不改变原结论。',
                    '由独立负责人核对原判据、版本、补偿验证和到期日，记录书面决定。',
                    status=status, level='decision', source='申报依据：' + binding[1])


def evaluate(data, *, complete=False):
    """Bound related cases unless paginating. Validate even off-context records."""
    _fields(data, optional='as_of snapshot context blocks cases feedback findings waivers')
    today = _date(data['as_of']) if 'as_of' in data else None
    snapshot = _text(data['snapshot']) if 'snapshot' in data else None
    context = _tags(data.get('context', {}))
    raw = data.get('blocks', {})
    if type(raw) is not dict or len(raw) > len(_MODES) or not raw.keys() <= _MODES.keys():
        raise ValueError('功能块类型无效')
    blocks = {k: _subjects(v) for k, v in raw.items()}
    cards = []
    if not blocks:
        cards.append(_card('profile', '待识别失效场景', [1, 2, 58], [],
                           '未声明功能块，不能推断无失效风险。', '补充功能框图与对应位号。',
                           question='哪些功能块及节点需要优先排查？', risk='medium'))
    for role in sorted(blocks):
        title, rules, why, todo = _MODES[role]
        cards.append(_card('mode.' + role, title, rules, blocks[role],
                           '潜在失效：' + why + '，尚未确认发生。', todo,
                           status='advice', source='内置失效模式', cost=2))
    cases = _rows(data, 'cases', 64)
    selected, matches = _cases(cases, blocks, context, today, complete)
    cards.extend(selected)
    seen = set()
    for row in _rows(data, 'feedback', 8).values():
        cards.append(_feedback(row, cases, matches, blocks, snapshot, today))
        after = row['after']
        pair = (row['before']['source'], after['source'], after['target'],
                after['metric'], after['condition'])
        if pair in seen:
            raise ValueError('同一对原始记录的同项读数不可重复计入反馈')
        seen.add(pair)
    cards.extend(_waivers(_rows(data, 'findings', 32), _rows(data, 'waivers', 8), snapshot, today))
    return cards


def example():
    """Synthetic declarations only; review dates are inclusive and explicit."""
    def review():
        return dict(reviewer='复核员乙', decision='approved', on='2026-03-09', expires='2026-06-30')

    def reading(version, value):
        return dict(snapshot=version, target='U1', metric='峰值跌落', unit='mV',
                    condition='台架A/25°C/阶跃1', kind='measured', source=version + '/记录1',
                    on='2026-03-08', value=value, uncertainty=3)

    def binding():
        return dict(snapshot='demo-r2', basis='项目指引v2/去耦布局/第3条',
                    scope='主控供电/顶层/工况A', rules=[14], subjects=['U1', 'C2'])

    return dict(
        as_of='2026-03-10', snapshot='demo-r2', context={'rail': '3V3', 'load': 'MCU'},
        blocks={'power': ['U1', 'C2'], 'mcu': ['U1']},
        cases=[dict(id='droop', block='power', kind='counterexample', snapshot='demo-r1',
                    context={'rail': '3V3', 'load': 'MCU'}, source='示例台架/旧版记录',
                    symptom='负载切换时复位', cause='去耦回路过长', change='调整去耦位置',
                    remaining='高温工况未复测', review=review())],
        feedback=[dict(id='move', case='droop', change='调整去耦位置', rollback='demo-r1/布局',
                       direction='lower', before=reading('demo-r1', 86), after=reading('demo-r2', 48),
                       review=review())],
        findings=[dict(id='power.loop.0', level='conditional', **binding())],
        waivers=[dict(id='layout', finding='power.loop.0', requester='设计员甲',
                      rationale='连接器限位', mitigation='补做负载阶跃测试', **binding())])

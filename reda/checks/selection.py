"""Conditional door-light behavior, input margins and itemized cost. No device is certified."""
from decimal import Decimal

from reda.core.arguments import bounded, require
from reda.core.contracts import assessment
from reda.core.digest import fingerprint


def _interval(pair):
    require(isinstance(pair,list) and len(pair)==2,'请提供 [下限,上限]')
    for value in pair:
        bounded(value,0,1_000_000,message='上下限须为 0 至 1000000 之间的有限数值')
    require(pair[0]<=pair[1],'下限不能超过上限')
    return pair


def totals(costs):
    """Line prices are per unit in yuan. Never multiply a quoted line total again."""
    require(isinstance(costs,list) and 1<=len(costs)<=100,'需要 1–100 行单价')
    sums = {k:[0,0] for k in ('required','optional','spare')}
    for row in costs:
        require(isinstance(row,dict) and not row.keys()-{'unit','qty','group','name'},'费用行字段无效')
        group,qty = row.get('group','required'),row.get('qty',1)
        require(isinstance(group,str) and group in sums and type(qty) is int and 1<=qty<=10000,'请核对费用分组或数量')
        for i,value in enumerate(_interval(row.get('unit'))):
            cents = Decimal(str(value))*100
            require(cents==int(cents),'单价最多保留到分')
            sums[group][i] += int(cents)*qty
    sums['all'] = list(map(sum,zip(*sums.values())))
    return {group:[v/100 for v in pair] for group,pair in sums.items()}


def _states(c, fail, unknown):
    kind, near, contact = c.get('kind','unknown'), c.get('near_when'), c.get('contact')
    require(kind in ('series','controller','unknown') and near in ('open','closed',None)
            and contact in ('NO','NC',None),'核对连接方式、磁铁靠近时的门位置和触点规格')
    expected, observed = c.get('expected'), c.get('observed')
    for pair in (expected,observed):
        require(pair is None or isinstance(pair,list) and len(pair)==2 and all(type(b) is bool for b in pair),
                '门开、门关状态须为两个布尔值')
    rows = []
    for i,door in enumerate(('open','closed')):
        close = door==near if near else None
        on = None
        if kind=='series' and close is not None and contact:
            on = close==(contact=='NO')
        elif kind=='controller' and observed:
            on = observed[i]
        want = expected[i] if expected else None
        rows.append(dict(door=door,near=close,on=on,expected=want))
        if on is not None and want is not None and on!=want:
            fail.append(('开门' if i==0 else '关门')+'动作与目标相反')
    if any(r['on'] is None or r['expected'] is None for r in rows):
        unknown.append('缺少开关目标、串联条件或成品实际开关逻辑，不能由触点名推断控制器行为')
    return rows


def _power(c, sweep, fail, unknown):
    supplied, rated = c.get('supply_v'), c.get('input_v')
    source = c.get('rating_source','')
    require(isinstance(source,str) and len(source)<=240,'请给出输入额定范围的来源')
    for pair in (supplied,rated):
        if pair is not None:
            _interval(pair)
    if not supplied or not rated or not source.strip():
        unknown.append('需核对实际供电范围与接入端的额定输入依据，不能用标称电压代替')
        return None
    result = sweep(dict(formula='a-b',bounds=dict(a=[0,1e6],b=[0,1e6]),
                        cases=dict(low=dict(a=supplied[0],b=rated[0]),high=dict(a=rated[1],b=supplied[1]))))
    if min(result['values'].values())<0:
        fail.append('供电范围超出额定输入范围')
    return result['values']


_CONDITIONS = ('door','hold','immediate','stick')


def _options(rows, keys, compare):
    """Rank only on the specified hard conditions. Keep cell count a preference."""
    require(isinstance(rows,dict) and 1<=len(rows)<=32,'需要 1–32 个候选')
    require(isinstance(keys,list) and 1<=len(keys)<=4 and all(k in _CONDITIONS for k in keys)
            and len(keys)==len(set(keys)),'必选条件限 door、hold、immediate、stick，不可为空或重复')
    criteria = {k:dict(min=.5,max=1,weight=0,prefer='max') for k in keys}
    criteria['cells'] = dict(min=1,max=100,weight=1,prefer='min')
    options = {}
    for name,row in rows.items():
        require(isinstance(row,dict) and not row.keys()-{*_CONDITIONS,'cells'},'请核对候选条件字段')
        require(all(row.get(k) is None or type(row[k]) is bool for k in _CONDITIONS),'条件为真、假或缺失')
        cells = row.get('cells')
        require(cells is None or type(cells) is int and 1<=cells<=100,'电池节数无效')
        options[name] = {k:int(row[k]) for k in keys if row.get(k) is not None}
        options[name]['cells'] = cells
    # A preference is never a gate. Compare it only when every candidate supplies it.
    if any(v['cells'] is None for v in options.values()):
        del criteria['cells']
        criteria[keys[0]]['weight'] = 1
        for row in options.values():
            del row['cells']
    return compare(dict(criteria=criteria,options=options))


def review(data, sweep, compare):
    fields = data.keys()-{'model','source'}
    require(fields and fields<={'costs','options','circuit','required'} and ('required' not in fields or 'options' in fields),
            '选型核对需要 circuit、options 或 costs，required 仅适用于 options')
    source = data.get('source','')
    require(isinstance(source,str) and len(source)<=240,'条件来源须为不超过 240 字的文本')
    failures, unknown, results = [], [], {}
    if not source.strip():
        unknown.append('缺少条件来源')
    if 'costs' in data:
        results['totals'] = totals(data['costs'])
    if 'circuit' in data:
        c = data['circuit']
        require(isinstance(c,dict) and not c.keys()-{'kind','contact','near_when','expected','observed',
                'supply_v','input_v','rating_source'},'请核对 circuit 字段')
        results['states'] = _states(c,failures,unknown)
        results['kind'] = c.get('kind','unknown')
        results['margin_v'] = _power(c,sweep,failures,unknown)
    if 'options' in data:
        keys = data.get('required',list(_CONDITIONS))
        ranked = _options(data['options'],keys,compare)
        results.update(required=keys,options=ranked['options'],ranking=ranked['ranking'])
        if not ranked['ranking']:
            incomplete = any(o['status']=='UNVERIFIED' for o in ranked['options'].values())
            (unknown if incomplete else failures).append('没有已满足全部硬条件的候选')
    return assessment(failures,unknown,model='selection',source=source,inputs=data,revision=fingerprint(data),
                      scope='仅核对给定条件。串联通路不保证亮度，行价合计不是报价。来源、实物和安装仍须核实。',
                      authorized=False,**results)

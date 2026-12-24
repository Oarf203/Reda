"""Offline H-01 requirement drafts. No project writes or approval decisions."""
import hashlib
import re
from decimal import Decimal


# Only explicit functional terms enter the reference query, never raw user text.
FEATURES = {
    'inverter': ('逆变器', r'逆变器|单相逆变|inverter\b'),
    'full_bridge': ('全桥', r'全桥|H桥|full[- ]bridge'),
    'unipolar_spwm': ('单极性SPWM', r'(?:单极性|unipolar)\s*SPWM'),
    'digital_pi': ('数字PI', r'(?:数字|digital)\s*PI(?![a-z])'),
    'loss_budget': ('损耗优化', r'优化(?:开关损耗|导通损耗|辅助电源效率)'),
    'breathing': ('呼吸灯', r'呼吸灯|渐变调光|breathing\s*led'),
    'blink': ('闪烁', r'闪烁|闪灯|blinking\s*led'),
    'usb_c': ('Type-C', r'(?:usb\s*[-‑]?\s*)?(?:type\s*[-‑]?\s*c|usb\s*[-‑]?\s*c)(?![a-z])'),
    'charging': ('充电', r'充电(?!电流|电压|头|宝|器\s*(?:给.*供电|供电|作电源|当电源|作为电源))|充锂电池|charger(?!\s*供电)'),
    'fan': ('风扇', r'风扇|\bfans?\b'),
    'ntc': ('NTC', r'(?<![a-z0-9])NTC(?![a-z])|负温度系数热敏电阻'),
    'lithium': ('锂电池', r'锂(?:离子|聚合物)?电池|锂电(?!池)|li-ion'),
    'led': ('LED', r'LED(?![a-z])|发光二极管'),
    'temperature_humidity': ('温湿度', r'温湿度|温度和湿度'),
    'oled': ('OLED', r'OLED'),
    'bluetooth': ('蓝牙', r'蓝牙|bluetooth|\bBLE\b'),
    'wifi': ('Wi-Fi', r'wi-?fi'),
    'wireless': ('无线', r'无线'),
    'low_power': ('低功耗', r'低功耗|超低功耗'),
    'reuse': ('复用已有设计', r'复用|沿用|参考现有'),
}
LABELS = {k:v[0] for k,v in FEATURES.items()}
LABELS.update(output_w='输出有功功率',efficiency_pct='整机效率',regulation_pct='负载调整率',
              thd_pct='电压总谐波失真',output_hz='输出频率',switch_hz='开关频率')
LABELS.update(cells='电池节数',color='LED 颜色',period_s='呼吸周期',input_v='输入电压',
              battery_v='电池电压',output_v='输出电压',charge_ma='充电电流',capacity_mah='电池容量',
              cost_cny='成本',board_mm='板尺寸',runtime_h='续航')
NUM = r'[0-9]{1,9}(?:\.[0-9]{1,9})?'
UNITS = {'v':('V',1),'伏':('V',1),'mv':('V','0.001'),'毫伏':('V','0.001'),
         's':('s',1),'秒':('s',1),'ms':('s','0.001'),'毫秒':('s','0.001'),'分钟':('s',60),
         'a':('mA',1000),'ma':('mA',1),'毫安':('mA',1),'安':('mA',1000),
         'mah':('mAh',1),'ah':('mAh',1000),'毫安时':('mAh',1),
         'h':('h',1),'小时':('h',1),'元':('元',1)}
UNITS.update({'w':('W',1),'瓦':('W',1),'kw':('W',1000),'%':('%',1),'％':('%',1),
              'hz':('Hz',1),'khz':('Hz',1000),'赫兹':('Hz',1)})
UNIT = '(?:'+'|'.join(sorted(UNITS,key=len,reverse=True))+r')(?![a-z])'
QUANTITY = re.compile(rf'(?<![0-9.+\-])(?P<a>{NUM})\s*(?:(?P<ua>{UNIT})?\s*[-~至～–—]\s*(?P<b>{NUM})\s*)?(?P<unit>{UNIT})',re.I)
VOLTAGE = {'input_v':r'输入(?:电压)?|供电(?:电压)?|电源(?:电压)?|vin',
           'battery_v':r'(?:锂)?电池(?:电压)?|电芯(?:电压)?|vbat',
           'output_v':r'输出(?:电压)?(?:有效值)?|vout'}
QUALIFIER = r'(?:范围|大约|约为|约|为|是|在|:|：|=|不超过|不高于|至多|至少|不低于|≤|≥|<=|>=|小于|大于|<|>|\s)*'
NEGATIVE = r'(?:不要|不需要|不支持|不允许|不用|不带|无需|禁止|取消|去掉|无|非)\s*(?:使用|采用|支持|带)?\s*$'


def _operator(prefix,suffix):
    for op,pattern in [('max',r'不超过|不高于|至多|≤|<='),('min',r'至少|不低于|≥|>='),
                       ('lt',r'小于|<'),('gt',r'大于|>'),('approx',r'约|约为|大约')]:
        if re.search('(?:'+pattern+r')\s*$',prefix): return op
    if suffix.lstrip().startswith(('以内','以下')): return 'max'
    if suffix.lstrip().startswith('以上'): return 'min'
    if suffix.lstrip().startswith('左右'): return 'approx'
    return 'eq'


def _field(unit,before,after):
    for field,pattern in {
        '%': [('regulation_pct','负载调整率'),('thd_pct','THD|总谐波失真(?:率)?'),
              ('efficiency_pct','(?<!电源)(?<!辅助)(?<!驱动)效率|整机效率')],
        'Hz': [('switch_hz','开关频率|载波频率'),('output_hz','输出频率|基波频率')],
        'W': [('output_w','输出(?:有功)?功率|额定功率|输出')]
    }.get(unit,[]):
        if re.search(rf'(?:{pattern}){QUALIFIER}$',before,re.I): return field
    if unit=='W' and re.match(r'\s*(?:输出|逆变器)',after): return 'output_w'
    if unit=='V':
        if re.search(rf'(?:电池|电芯)\s*供电(?:电压)?{QUALIFIER}$',before):
            return 'battery_v'
        for field,pattern in VOLTAGE.items():
            if re.search(rf'(?:{pattern}){QUALIFIER}$',before,re.I): return field
        for field in ('battery_v','input_v','output_v'):
            if re.match(r'\s*(?:'+VOLTAGE[field]+')',after,re.I): return field
    elif unit=='s' and re.search(rf'(?:呼吸周期|呼吸灯周期|周期){QUALIFIER}$',before): return 'period_s'
    elif unit=='mA' and re.search(rf'充电(?:电流)?{QUALIFIER}$',before): return 'charge_ma'
    elif unit=='mAh': return 'capacity_mah'
    elif unit=='元': return 'cost_cny'
    elif unit=='h' and '续航' in before: return 'runtime_h'
    return None


def _number(value):
    return int(value) if value==int(value) else float(value)


def _facts(clause):
    for key,(_,pattern) in FEATURES.items():
        for match in re.finditer(pattern,clause,re.I):
            if key=='led' and clause[:match.start()].lower().endswith('o'): continue
            before = clause[:match.start()]
            negative = re.search(NEGATIVE,before)
            op = 'prefer' if not negative and re.search(r'(希望|尽量|最好|优先|建议)\s*$',before) else 'eq'
            yield key,not negative,'',op
    for match in re.finditer(r'(单|一|两|二|三|四|[0-9]+)\s*节(?:锂(?:离子)?电池|电池|锂电)',clause):
        if not re.search(NEGATIVE,clause[:match.start()]):
            n = {'单':1,'一':1,'两':2,'二':2,'三':3,'四':4}.get(match[1],match[1])
            yield 'cells',int(n),'节','eq'
    for match in re.finditer(r'(红|绿|蓝|黄|白|紫)色?\s*(?:LED|呼吸灯|发光二极管)',clause,re.I):
        if not re.search(NEGATIVE,clause[:match.start()]):
            yield 'color',match[1]+'色','','eq'
    for match in re.finditer(rf'(?<![\d.\-])({NUM})\s*(mm|cm)?\s*[xX×*]\s*({NUM})\s*(mm|cm)(?![a-z])',clause,re.I):
        if re.search('板|尺寸|pcb',clause,re.I):
            values = [_number(Decimal(n)*(10 if u.lower()=='cm' else 1)) for n,u in
                      [(match[1],match[2] or match[4]),(match[3],match[4])]]
            yield 'board_mm',values,'mm',_operator(clause[:match.start()],clause[match.end():])
    for match in QUANTITY.finditer(clause):
        before,after = clause[:match.start()],clause[match.end():]
        unit,scale = UNITS[match['unit'].lower()]
        first_unit,first_scale = UNITS[(match['ua'] or match['unit']).lower()]
        field = _field(unit,before,after)
        if not field or first_unit!=unit:
            yield None,match[0],unit,'ambiguous'
            continue
        value = _number(Decimal(match['a'])*Decimal(first_scale))
        op = _operator(before,after)
        if match['b']:
            value = [value,_number(Decimal(match['b'])*Decimal(scale))]
            op = 'range' if op=='eq' else 'ambiguous'
        yield field,value,unit,op


def _invalid(item):
    if not item['unit']:
        return False
    v = item['value']
    if isinstance(v,list):
        return min(v)<=0 or (item['operator']=='range' and v[0]>v[1])
    return v<=0


def _resolve(items):
    first = items[0]
    if all((x['operator'],x['value'])==(first['operator'],first['value']) for x in items):
        return first
    if not all(type(x['value']) in (float,int) or x['operator']=='range' for x in items):
        return None
    lower,upper = [],[]
    for item in items:
        op,v = item['operator'],item['value']
        if op=='range':
            lower.append((v[0],False))
            upper.append((v[1],False))
        elif op in ('min','gt','eq','max','lt'):
            if op in ('min','gt','eq'): lower.append((v,op=='gt'))
            if op in ('max','lt','eq'): upper.append((v,op=='lt'))
        else:
            return None
    low,open_low = max(lower,default=(None,False))
    high,open_high = min(upper,key=lambda x:(x[0],not x[1]),default=(None,False))
    if low is None:
        return dict(first,operator='lt' if open_high else 'max',value=high)
    if high is None:
        return dict(first,operator='gt' if open_low else 'min',value=low)
    if low>high or (low==high and (open_low or open_high)):
        return None
    if low==high:
        return dict(first,operator='eq',value=low)
    return dict(first,operator='range',value=[low,high],exclusive=[open_low,open_high])


def _search(fields,blocked):
    terms = [title for k,(title,_) in FEATURES.items()
             if k!='reuse' and fields.get(k,{}).get('value') is True]
    if blocked or not terms:
        return None
    args = dict(query=' '.join(terms))
    voltage = fields.get('input_v')
    if voltage and voltage['operator'] in ('eq','range') and not any(voltage.get('exclusive',[])):
        v = voltage['value']
        numbers = v if isinstance(v,list) else [v]
        if max(numbers)<100000:
            args['voltage'] = '-'.join(format(Decimal(str(x)),'f') for x in numbers)
    return args


def parse(text):
    if not isinstance(text,str) or not text.strip() or len(text)>8000 or '\x00' in text:
        raise ValueError('需求应为 1 至 8000 字的非空文本')
    claims,fields,conflicts,pending,unparsed = {},{},[],{},[]
    def ask(key,question):
        pending.setdefault(key,question)

    for part in re.finditer(r'[^，,。；;！？!?\r\n]+[?？]?',text):
        clause = part[0].strip()
        if not clause: continue
        start = part.start()+part[0].index(clause)
        evidence = dict(source='user',quote=clause,start=start,end=start+len(clause))
        uncertain = re.search(r'或|任选|待定|待确认|二选一|是否|改为|改成|±|[?？/／]|能否|可以吗',clause)
        negated_number = re.search(r'不要|不需要|禁止|不用|无需|不允许|不支持|不能|不接受|不是',clause) and QUANTITY.search(clause)
        facts = [] if uncertain or negated_number else list(_facts(clause))
        if not facts:
            unparsed.append(evidence)
            continue
        for key,value,unit,op in facts:
            if key is None or op=='ambiguous':
                if evidence not in unparsed: unparsed.append(evidence)
                continue
            item = dict(value=value,unit=unit,operator=op,evidence=evidence)
            claims.setdefault(key,[]).append(item)
    for key,items in claims.items():
        invalid = any(_invalid(x) or (key=='efficiency_pct' and
                      max(x['value'] if isinstance(x['value'],list) else [x['value']])>100) for x in items)
        resolved = None if invalid else _resolve(items)
        if resolved is None:
            reason = '数值或范围无效' if invalid else '多个条件无法合并'
            conflicts.append(dict(field=key,reason=reason,items=items))
            ask(key,'请核对'+LABELS[key]+'的约束。')
        else:
            fields[key] = dict(resolved,evidence=[x['evidence'] for x in items])
    def has(key):
        return key in fields and fields[key]['value'] is not False
    if has('inverter'):
        for field,label in [('output_v','交流输出有效值'),('output_hz','输出频率'),('output_w','额定有功功率'),
                            ('switch_hz','开关频率'),('thd_pct','THD 限值')]:
            if not has(field): ask(field,label+'是多少？')
        ask('load_range','确认负载类型、调整率测量范围和分母。')
        ask('power_boundary','确认辅助电源计入方式及效率测试条件。')
        ask('isolation','确认隔离、保护与耐压要求。')
        ask('controller','确认 MCU、反馈量和控制周期。')
    if not any(has(k) for k in ('breathing','blink','temperature_humidity','led','charging','oled','inverter','fan')):
        ask('function','产品的主要功能和工作模式是什么？')
    if has('fan'):
        ask('fan_rating','风扇是几线的？额定电压、最大电流或具体型号是什么？')
        ask('fan_fault','控制器异常或测温信号失效时，风扇应怎样工作？')
    if has('breathing'):
        if not has('period_s'): ask('period_s','一次完整呼吸需要多少秒？')
        elif fields['period_s']['operator']=='approx': ask('period_tolerance','呼吸周期允许偏差多少？')
    if has('breathing') or has('led'):
        if not has('color'): ask('color','LED 的颜色有要求吗？')
        ask('brightness','目标亮度或 LED 工作电流是多少？')
    if has('lithium') or has('cells') or has('capacity_mah'):
        if not has('cells'): ask('cells','电池节数和串并联方式是什么？')
        if not has('battery_v') or fields['battery_v']['operator']!='range':
            ask('battery_v','电池的实际工作电压范围是多少？')
    if has('charging'):
        if not has('charge_ma'): ask('charge_ma','电池规格允许的充电电流和目标值是多少？')
        ask('protection','电池型号、保护和温度检测要求是什么？')
    if not has('input_v') and (has('usb_c') or not has('battery_v')):
        ask('input_v','外部输入的电压范围是多少？如无外部输入请说明。')
    if not has('board_mm'): ask('board_mm','板尺寸或安装空间有限制吗？')
    if not has('cost_cny'): ask('cost_cny','单板成本上限和估算批量是多少？')
    if unparsed: ask('unparsed','请核对未解析或含多个选项的原话。')
    return dict(schema='reda.requirements.v1',status='conflict' if conflicts else 'draft',
                source=dict(text=text,sha256=hashlib.sha256(text.encode()).hexdigest()),
                fields=fields,conflicts=conflicts,unparsed=unparsed,
                reference_search=_search(fields,conflicts or unparsed),
                pending=[dict(field=k,question=q) for k,q in pending.items()])

"""Checks for recognizable installation instructions. Never infer a finished product's wiring."""
import re

from reda.checks.selection import totals
from reda.checks.study import sweep
from reda.core.arguments import invalid_if


_GUIDE = ('先分清装成品与学接线。门控先列开关门两种状态，说明磁铁位置、是否持续亮和强制定时。'
          '磁吸固定不代表门控，人体检测与门位置检测分开。核对来源、硬条件、偏好和未知项。'
          '给出购买或接线建议前用 engineering_sweep 的 selection 核对行为、额定输入、分组费用或候选。'
          '无型号依据时只建议询问、量尺寸和无损试摆。电池按正负标记安装，禁止反接测试。')
_TECH = re.compile(r'电阻|常开|常闭|干簧管|触点|串几节|电池串|串联|并联|[ΩΩ]|[两二2]节[五5]号')
_REVERSE = re.compile(r'反接|反装|装反|接反|倒装|(?:倒|反)(?:着|过来|向)(?:装|接|放|插)|正负(?:极)?(?:对调|调换|互换)')
_NEGATIVE = re.compile(r'禁止|严禁|不(?:要|用|需|能|得|可|建议|会|必|应|想|允许|愿意)|无需|切勿|请勿|勿|别|避免|防止|[防免不]$')
_COST = re.compile(r'(?<![\d.])(\d{1,7}(?:\.\d{1,2})?)\s*(?:[–—\-~～至到]\s*(\d{1,7}(?:\.\d{1,2})?))?\s*元')
_DOORS = (r'开(?:着|启)?柜?门|门打开|门开',r'关(?:上)?柜?门|门关|关上')


def _expected(text):
    pair = []
    for door in _DOORS:
        signals = set(re.findall(f'(?:{door})(?:时|着)?(?:灯|就|即|马上|立即|一直|持续|立刻|常|保持|[0-9]+秒内|要|就要){{0,3}}(亮|灭)',text))
        if len(signals)!=1:
            return
        pair.append(signals.pop()=='亮')
    return pair


def conditions(text,prior=None):
    """Use explicit user answers only. A new route overrides the old one, never an access rule."""
    text = ''.join(line.rsplit(' → ',1)[-1].strip()+'\n' for line in text.splitlines())
    text = re.sub(r'[ \t*]+','',text)
    facts = dict.fromkeys(('lamp','learn','finished','door','hold','solder','drill'),False)
    facts.update(prior or {})
    for key,pattern in (
            ('lamp','柜灯|开门灯|柜门.{0,8}亮|开门.{0,6}亮|(?:衣柜|门磁).{0,20}(?:灯|照明)'),
            ('door','平开|推拉|外开|往外开|内开|移门|滑门'),
            ('solder','不(?:会|想|要|能|用|愿意)?焊|免焊|不碰.{0,5}零件|禁止焊'),
            ('drill',r'(?:不(?:想|要|能|用)?|禁止)[^，。；\n]{0,8}(?:打孔|钻孔)|免打孔'),
            ('stick','只(?:能|想|愿|会)(?:自己)?(?:用胶)?[贴粘]|必须贴装'),
            ('immediate','(?:关上?柜?门|门关|关上)(?:时|后)?(?:就|即|马上|立即|立刻)灭')):
        if re.search(pattern,text):
            facts[key] = True
    if re.search('不(?:想|要|用|选)(?:装|买|用|选)?成品',text):
        facts['finished'] = False
    if any(_positive('装成品|一套成品|只(?:能|想|愿|会)贴|自己贴上就能用|不想接线|现成的|选成品|不想学接线',text)):
        facts.update(learn=False,finished=True)
    elif any(_positive('学.{0,5}(?:接线|焊接|电路|自制)|愿意焊|自己设计电路|我要自制',text)):
        facts.update(learn=True,finished=False)
    for key,pattern in (('solder','愿意焊|可以焊|会焊接'),('drill','允许打孔|可以打孔')):
        if any(_positive(pattern,text)):
            facts[key] = False
    if pair := _expected(text):
        facts['expected'] = pair
    if any(_positive('允许定时|可以定时|定时也行|不用一直亮',text)):
        facts.update(allow_timeout=True,hold=True)
    elif re.search('一直亮|持续亮|保持亮|不动.{0,6}亮|不(?:能|允许|可以)定时',text):
        facts.update(allow_timeout=False,hold=True)
    if any(_positive('允许延时|延时也行|可以延时',text)):
        facts['immediate'] = False
    elif re.search('不(?:允许|能|可)延时',text):
        facts['immediate'] = True
    if re.search('安装方式不限|不要求贴装',text):
        facts['stick'] = False
    return facts


def prepare(context,question,stage,first_turn):
    known = conditions(question,context.get('_prior_limits'))
    for row in context.get('user_inputs',()):
        if isinstance(row,dict) and row.get('status')=='user_draft':
            known = conditions(row['text'],known)
    if stage=='P0' and not known['lamp']:
        known['lamp'] = conditions(context.get('research_report',{}).get('content',''))['lamp']
    context['_limits'] = known
    if known['lamp'] and stage in ('P0','P1','project'):
        shared = context.get('shared',{})
        has_spec = (any(r['key']=='SPEC' for r in shared.get('records',())) or
                    any(r[0]=='SPEC' for r in shared.get('record_index',{}).get('heads',())))
        handoff = stage=='P0' and re.search(r'汇总调研.{0,48}(?:提问|问我|确认需求)',question)
        context['_initial_choice'] = bool((first_turn or handoff) and not has_spec
                                         and not context.get('_revision') and not context.get('user_inputs'))
        return ' '+_GUIDE+(' 已选择贴装成品，不再询问电阻和触点。' if known['finished'] else '')
    return ''


def route(context,text):
    facts = context.get('_limits',{})
    if (context.get('_assistance')!='guided' or not context.get('_initial_choice') or facts.get('learn')
            or not (_TECH.search(text) or re.search(r'成品|自制|接线|电池盒|门磁|开门方式|触发方式',text))):
        return []
    result = []
    def ask(key,title,labels,reason):
        if not facts[key]:
            result.append(dict(question=title,options=[dict(label=s) for s in labels],reason=reason))
    ask('finished','你想装一套成品灯，还是想学接线？',['装成品，自己贴好','想学接线','不懂，帮我选'],
        '只想照明可优先看成品，想学电路再比较自制方案。')
    ask('door','柜门是向外拉开的，还是左右推拉的？',['平开门','推拉门','其他或不确定'],
        '开门方式决定灯和感应件放在哪里。')
    ask('hold','开着门、人不动时也要一直亮吗？',['要一直亮','允许定时熄灭','还没想好'],
        '需要一直亮就要确认有没有无法关闭的定时。')
    return result


def component_choice(context,text):
    facts = context.get('_limits',{})
    return (context.get('_assistance')=='guided' and facts.get('lamp') and facts.get('finished')
            and re.search(r'选.{0,6}(?:常开|常闭|触点|电阻)|电阻多大|哪种触点|串联几节',text))


def _positive(pattern,text):
    for part in re.split(r'[，,。；;！？\n]',text):
        for match in re.finditer(pattern,part):
            prefix = part[max(0,match.start()-12):match.start()]
            if not (_NEGATIVE.search(prefix) or prefix.casefold().endswith(('vs','对比','相比'))):
                yield part,match


def _polarity(text):
    if not _REVERSE.search(text):
        return False
    for sentence in re.split(r'[。；;！？\n]',text):
        if not _REVERSE.search(sentence):
            continue
        if re.search(r'不会(?:烧|坏|损)|保证无损|没有危险|绝对安全|不会有事|也没事',sentence) and not re.search(
                r'不能保证|无法保证|不能假定|不要假设|不保证|不能确定',sentence):
            return True
        for part,match in _positive(_REVERSE,sentence):
            before, after = part[:match.start()],part[match.end():]
            if match[0]=='倒装' and not re.search('电池|电芯|正负',part):
                continue
            if after.startswith(('保护','防护')) or re.search('风险|可能|危险|损坏|勿试|如果|万一|禁止|误将',part):
                if not re.search('故意|试试|试一下|试一试|先把|再把',part):
                    continue
            if (re.search('故意|试|测|验证|先|然后|把电池|再|一下|请将|看看',part)
                    or re.fullmatch(r'(?:\d+[.、])?(?:请|把|将)?(?:电池)?',before) and re.match(r'电池|看|不亮|$|正负',after)):
                return True
    return False


def _contact_issue(text,limits):
    if re.search('内置控制|反相电路|带控制板|控制器驱动|方向相反|逻辑反向',text):
        return
    contacts = {m[1] for _,m in _positive(r'(?:干簧管[|（(]?)?常([开闭])(?=型|干簧管|触点|磁簧管|开关|[）)，,|])',text)}
    if len(contacts)!=1:
        return
    positions = [name for name,door in zip(('open','closed'),_DOORS)
                 if re.search(f'(?:{door})(?:时)?(?:磁铁|磁体|磁片|正好|就|在|它|与开关|会){{0,5}}(?:旁边|靠近|接近)',text)]
    goal = limits.get('expected') or _expected(text)
    if len(positions)!=1 or goal is None:
        return '请确认开门、关门时磁铁的位置和目标亮灭，再核对串联通路。'
    name = '常'+contacts.pop()
    circuit = dict(kind='series',near_when=positions[0],contact='NO' if name=='常开' else 'NC',expected=goal)
    table = sweep(dict(model='selection',source='用户目标与文字中的串联条件',circuit=circuit))
    if table['failures']:
        states = '、'.join(door+('形成通路' if row['on'] else '断路') for door,row in zip(('开门','关门'),table['states']))
        return f'按所述位置串联裸{name}触点，{states}，与目标不符。请先核对两种状态。'


def _selection_issue(text,steps,limits):
    if not steps or not any(_positive('推荐|首选|优先选|建议选|可以选|直接接|照图接|可直接用|可以购买|买齐|下单|确认适配',text)):
        return
    checked = set()
    for step in reversed(steps):
        result = step['result']
        if step['tool']!='engineering_sweep' or result.get('model')!='selection':
            continue
        topics = ({'states','options'} & result.keys())-checked
        if not topics:
            continue
        checked.update(topics)
        if result['status']!='PASS' or step.get('status')=='stale' or result.get('truncated'):
            return '选型核对尚未完整通过，请先补齐来源、输入范围或使用条件，暂缓购买和接线。'
        if 'states' in topics and limits.get('expected') and limits['expected']!=[s['expected'] for s in result['states']]:
            return '核对使用的门开关目标与用户要求不符，请按原目标重新比较。'
        if 'options' not in topics:
            continue
        required = result.get('required',())
        for key,needed,label in (('door',limits.get('expected')==[True,False],'按门控制'),
                                 ('hold',limits.get('hold') and not limits.get('allow_timeout'),'持续照明'),
                                 ('immediate',limits.get('immediate'),'关门即灭'),
                                 ('stick',limits.get('stick'),'贴装')):
            if needed and key not in required:
                return f'候选比较未核对{label}，请按用户要求重新比较。'
        for key,row in result.get('options',{}).items():
            if row['status']!='PASS' and any(_positive(
                    r'(?:推荐|首选|优先选|建议选|可以选|购买)(?:择|方案|型号|第|用|买|“|「)*'+re.escape(key),text)):
                return '该候选有硬条件冲突或缺少依据。请先核对门控、定时和安装条件。'


def issues(text,limits,steps=()):
    """Check explicit instructions, without inferring a controller circuit from a contact name."""
    text = re.sub(r'[\t *\x60]+','',text)
    warnings = []
    if _polarity(text):
        warnings.append('只按电池仓正负标记安装，勿反装测试，也不能保证装反无损。')
    for key,pattern,note in (('solder',r'焊线|焊上|用电烙铁|焊[接好](?:导线|电线|引线|电阻)','按免焊要求核对接线方式。'),
                             ('drill',r'打孔(?:固定|安装)|打[一二两三四\d]+个?孔|钻孔|用电钻','按免打孔要求先做无损试摆。')):
        if limits.get(key) and any(_positive(pattern,text)):
            warnings.append(note)
    if warning := _selection_issue(text,steps,limits):
        warnings.append(warning)
    if limits.get('lamp') or re.search('柜门|门磁|干簧管|开门.{0,6}亮|柜灯',text):
        if any(_positive(r'串联|直连|直接接|红线[→\-]|电池盒[→\-]',text)):
            if warning := _contact_issue(text,limits):
                warnings.append(warning)
            if (re.search(r'(?:[2两二]节(?:碱性)?(?:AA|5号|五号)|(?<![.\d])3[V伏])',text,re.I)
                    and re.search(r'(?<![.\d])5[V伏](?:白/暖白|LED)?灯带|LED灯带[|：:]5[V伏]',text,re.I)
                    and not re.search('内置升压|升压至|不能直|不要用|已撤|删掉|不匹配|无法保证',text)):
                warnings.append('缺少电源与灯带额定输入范围匹配的依据，不能据此接线。')
        if any(_positive(r'先买齐|直接(?:下单|购买|买齐)|照(?:着)?清单买|先购齐|放心(?:买|下单)|马上(?:购买|下单)',text)):
            warnings.append('购买前先核对门开持续亮、门关即灭、强制定时、供电和安装条件。')
    return warnings


def _table(lines,start):
    rows, sums, header = [], [], []
    for i in range(start+1,len(lines)):
        entry = lines[i].strip()
        if not entry:
            continue
        if not entry.startswith('|'):
            break
        cells = [s.strip() for s in entry.strip('|').replace('*','').split('|')]
        if not header:
            if not re.fullmatch(r'估|估算价?|价格|小计|费用|金额|参考价|预估价?|单价|行价',cells[-1]):
                return
            header = cells
            continue
        if len(cells)!=len(header):
            return
        if all(re.fullmatch('[: -]+',s) for s in cells):
            continue
        if not (price:=_COST.fullmatch(cells[-1])):
            return
        if cells[0] in ('总计','合计','总价'):
            sums.append(i)
            continue
        qty = 1
        if header[-1]=='单价':
            if '数量' not in header or not (count:=re.fullmatch(r'([1-9]\d{0,4})[只个片节件套包]?',cells[header.index('数量')])):
                return
            qty = int(count[1])
        group = ('optional' if '可选' in cells[0] else 'spare' if cells[0].startswith(('备件','备用')) else 'required')
        rows.append(dict(unit=[float(price[1]),float(price[2] or price[1])],qty=qty,group=group))
    if len(rows)>=2:
        try:
            return totals(rows),sums
        except ValueError:
            return


def _amount(pair):
    parts = [f'{v:.2f}'.rstrip('0').rstrip('.') for v in pair]
    return '–'.join(dict.fromkeys(parts))+' 元'


def prices(text,notes=None):
    """Recompute a clearly headed table. Don't guess units or recalculate a user's budget."""
    if '元' not in text or '|' not in text:
        return text
    lines = text.split('\n')
    for i,line in enumerate(lines):
        if (not re.search('购物|买什么|费用|合计|总价|总计|清单',line) or '预算' in line
                or line.lstrip().startswith('|') or len(_COST.findall(line))!=1):
            continue
        if not (table:=_table(lines,i)):
            continue
        amounts,sums = table
        total = amounts['all']
        label = _amount(total)
        for j in [i,*sums]:
            m = list(_COST.finditer(lines[j]))[-1]
            if [float(m[1]),float(m[2] or m[1])]!=total:
                lines[j] = lines[j][:m.start()]+label+lines[j][m.end():]
        if notes is not None:
            groups = [name+_amount(amounts[key]) for key,name in (
                ('required','必选'),('optional','可选'),('spare','备件')) if any(amounts[key])]
            note = '按表中明细合计 '+label
            if len(groups)>1:
                note += '（'+'、'.join(groups)+'）'
            notes.append(note+'，仅核对算术，价格待询。')
    return '\n'.join(lines)


def check_args(text,context,steps=()):
    warnings = issues(text,context.get('_limits',{}),steps)
    invalid_if(warnings,'建议未通过核对。'+''.join(warnings))
    invalid_if(prices(text)!=text,'清单合计与明细不符，请按行价重算并更正标题。')


def verify(result,context,steps=()):
    if result.get('status')=='unverified':
        return
    notes = []
    answer = prices(result['answer'],notes)
    limits = context.get('_limits',{})
    warnings = issues(answer,limits,steps)
    if warnings:
        safe = [s.strip() for s in re.split(r'(?<=[。！？])|\n',answer)
                if re.fullmatch(r'(?:请|可以)?先(?:测?量|核对|查看|询问|向店家确认)[^，,；;：:|]{1,40}[。！？]',s.strip())
                and not issues(s,limits,steps)]
        if not safe and context.get('_assistance')=='guided' and limits.get('lamp') and not limits.get('learn'):
            safe.append('先问卖家，灯是检测门的位置还是人的活动？门开着会不会定时熄灭？')
        result.update(status='unverified',reason='advice_conflict',
                      answer='这份操作建议暂不能照做。\n'+'\n'.join(dict.fromkeys(warnings+notes+safe[:3])))
    elif _TECH.search(answer) and re.search('[?？]|请选择|先确定',answer) and (items:=route(context,answer)):
        result['answer'] = '先确定使用方式，不懂也可以让我选。\n'+'\n'.join(q['question'] for q in items)
    elif component_choice(context,answer) and re.search('[?？]|请选择|先确定',answer):
        result['answer'] = '按贴装成品方案，先确认柜内尺寸、门开时能否持续亮和关门能否立即灭。'
    else:
        result['answer'] = answer

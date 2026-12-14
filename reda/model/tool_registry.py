"""Local tool contracts shared by model declarations and execution."""
from dataclasses import dataclass
import sys

from reda.checks import engineering
from reda.core import security


@dataclass(frozen=True)
class Tool:
    description: str
    fields: str = ''
    group: str = 'stage'
    batch: bool = False
    full_only: bool = False
    retry_read: bool = False


TOOLS = {
    'delegate': Tool('按 stage_directory 显示编号派工，等待工序答复。','stage task','master',full_only=True),
    'delegate_background': Tool('将只读分析入队，任务编号不代表完成。','stage task','master',full_only=True),
    'memory_search': Tool('检索历史，不代表当前版本。kind 选 records、changes、notes 或 turns；仅 turns 支持消息 id。offset 从 0 开始。',
                          'kind query? offset? id?','memory',batch=True,full_only=True),
    'read_input': Tool('读取本工序登记的 UTF-8 输入。续读保持 file 不变，cursor 取 next.excerpt。','file cursor?',batch=True,retry_read=True),
    'board_query': Tool('按位号、PCB 引脚 U2.3、网络、型号、料号或封装精确查询。留空看拓扑概览，按位号或网络查支路和引脚证据，用 U1.2 -> GND 查同网或电阻路径。多板时用返回的相对路径 board_file 指定板。仅 matched 确认实例，标签不证明引脚连通，拓扑推断不证明铜箔导通和实际波形。按需续读时保持原参数，cursor 取 next 中对应字段的值；fragment 为单条 JSON 分片。',
                        'query? board_file? cursor?',batch=True,retry_read=True),
    'move_candidate': Tool('仅移动工程副本器件，manifest 为 engineering 下的清单，坐标单位 mil。',
                           'manifest ref x y','P6'),
    'find_lessons': Tool('检索本工序的历史经验。','query',batch=True),
    'save_lesson': Tool('从已闭环变更保存工序经验。','id topic condition method exception evidence'),
    'shared_status': Tool('读取共享记录、变更和待复核状态。',group='shared',batch=True),
    'lookup_record': Tool('读取共享记录，省略 version 时取当前版本。','key version?','shared',batch=True),
    'publish_record': Tool('首次发布共享记录。','key value evidence','shared'),
    'cite_record': Tool('引用已核验的当前版本。','key version evidence','shared'),
    'request_change': Tool('提出变更，未经批准不生效。','key version value reason evidence','shared'),
    'review_output': Tool('记录对受影响输出的复核。','id key evidence','shared'),
    'resume_change': Tool('复核完成后由发起工序恢复变更。','id evidence','shared'),
    'reda_probe': Tool('只用于固定模型探测。',group='probe'),
}
for kind in ('review','netlist','drc'):
    TOOLS['check_'+kind] = Tool('运行本工序检查并更新工序状态。',group='check')
for stage, check in engineering.REGISTRY.items():
    TOOLS['verify_'+check.__name__] = Tool(f'只读核验 checks/{check.__name__}.json。',group=stage)

MASTER = tuple(n for n,t in TOOLS.items() if t.group in ('master','memory') or n=='lookup_record')
SHARED = frozenset(n for n,t in TOOLS.items() if t.group=='shared')
BATCH_READS = frozenset(n for n,t in TOOLS.items() if t.batch)
MAX_BATCH = 4


def stage_names(stage,kind):
    names = [n for n,t in TOOLS.items() if t.group in ('stage','shared',stage)]
    check = 'check_'+kind
    if check not in TOOLS or TOOLS[check].group!='check':
        raise ValueError('工序检查未注册')
    return [check,*names]


def independent_reads(first,second,inputs):
    # All board queries share one mutable index; database tools remain sequential.
    def resource(call):
        name,args = call
        if name=='board_query':
            return ('board',)
        if name=='read_input' and args.get('file') in inputs:
            return ('input',args['file'].casefold())
        return None
    a,b = resource(first),resource(second)
    return a is not None and b is not None and a!=b


def in_scope(name,scope):
    return name in TOOLS and (scope=='full' or (scope=='stage' and not TOOLS[name].full_only))


def available(project,stage,names,scope,readonly):
    eligible = [n for n in names if in_scope(n,scope) and
                (not readonly or n in BATCH_READS or n.startswith('verify_'))]
    denied = security.denied_actions(project,stage,{security.classify(n) for n in eligible})
    return [n for n in eligible if security.classify(n) not in denied]


def parameters(name,inputs=None):
    if name not in TOOLS:
        raise ValueError('未注册的工具')
    properties,required = {},[]
    for token in TOOLS[name].fields.split():
        key = token.rstrip('?')
        if not token.endswith('?'):
            required.append(key)
        if key in ('x','y'):
            field = dict(type='number')
        elif key in ('version','offset') or (key=='id' and name=='memory_search'):
            field = dict(type='integer',minimum=0 if key=='offset' else 1,maximum=2**63-1)
        else:
            field = dict(type='string')
            if key!='query' and not token.endswith('?'):
                field['minLength'] = 1
            if key=='kind':
                field['enum'] = ['records','changes','notes','turns']
            if key=='file' and inputs:
                field['enum'] = list(inputs)
            if key=='cursor':
                field.update(minLength=16,maxLength=16)
            if key=='task':
                field['maxLength'] = 8000
            elif name in SHARED or name=='save_lesson':
                field['maxLength'] = 80 if key=='key' else 3000
        properties[key] = field
    return dict(type='object',properties=properties,required=required,additionalProperties=False)


class InvalidArguments(ValueError):
    pass


def validate(name,args,schema=None):
    spec = schema if schema is not None else parameters(name)
    fields = spec['properties']
    if not isinstance(args,dict) or set(spec['required'])-args.keys() or args.keys()-fields.keys():
        raise InvalidArguments(f'{name} 参数与声明不一致，应为：{TOOLS[name].fields or "无参数"}')
    for key,value in args.items():
        field = fields[key]
        if field['type']=='number':
            valid = type(value) in (int,float) and -sys.float_info.max <= value <= sys.float_info.max
        elif field['type']=='integer':
            valid = type(value) is int and field['minimum'] <= value <= field['maximum']
        else:
            valid = (isinstance(value,str) and len(value.strip())>=field.get('minLength',0)
                     and len(value)<=field.get('maxLength',sys.maxsize)
                     and ('enum' not in field or value in field['enum']))
        if not valid:
            raise InvalidArguments(f'{name} 参数无效：{key}，要求 {field}')
    if name=='memory_search' and 'id' in args and args['kind']!='turns':
        raise InvalidArguments('只有 turns 可指定消息 id')

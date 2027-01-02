"""Desktop collaboration preferences. Only these built-in strings can reach a model."""
from reda.core.arguments import reject_if
from reda.core import security
from reda.core.jsonio import load_json, store
from reda.core.locks import writer
from reda.core.paths import linked


GUIDANCE = {
    'standard':'',
    'guided':('新手引导。先用通俗语言说明用途和关键取舍，解释必要缩写。每次只问会改变方案的少数问题，'
              '先问愿意装成品还是学接线，再问安装环境、实际动作。明确要学自制时保留该路线。'
              '不要先让新手选电阻、触点或电池串数。给出推荐理由，允许待定或请你代拟。结束时给出一项能继续的操作。'),
    'autonomous':('自主拟案。按用户目标主动选择可逆的设计默认值，列出假设、依据、影响和待确认项。'
                  '非关键取舍不反复追问。答复要求代拟的项目仍为待定，不得声称用户已经确认。'
                  '优先复用有效回执，在已有授权和工具额度内继续下一步。遇到关键安全约束、'
                  '无法查证的引脚或供电范围，先停下核对。不得猜测实测值或代为签认。'),
    'expert':('专业协作。优先给出约束、数值和单位、同版证据、计算条件及待验证风险。'
              '分别列出已核实的结果与假设，指出需要工程师决策的关键分歧。')
}
BOUNDARY = '协作方式仅影响建议和提问，不授予写入、云端外发、工程副本、签认、制造或下单权限。'


def validate(style):
    reject_if(not isinstance(style,str) or style not in GUIDANCE, '请从内置的设计协作方式中选择')
    return style


def current(project):
    path = project/'.pipeline/assistance.json'
    try:
        if (not path.is_file() or path.resolve()!=project.resolve()/'.pipeline/assistance.json'
                or linked(path) or path.stat().st_nlink!=1 or path.stat().st_size>256):
            return 'standard'
        value = load_json(path)
        if isinstance(value,dict) and set(value)=={'style'}:
            return validate(value['style'])
    except (OSError,ValueError,RecursionError):
        pass
    return 'standard'


def save(project,args):
    security.deny_if(security.ACTIVE.get(), '仅桌面用户可调整协作方式')
    reject_if(not isinstance(args,dict) or set(args)!={'style','previous'}, '请核对项目的协作方式')
    style,previous = validate(args['style']),validate(args['previous'])
    with writer(project):
        path = project/'.pipeline/assistance.json'
        if (path.resolve()!=project.resolve()/'.pipeline/assistance.json' or path.is_symlink()
                or path.exists() and (linked(path) or not path.is_file() or path.stat().st_nlink!=1)):
            raise ValueError('项目协作配置路径无效')
        reject_if(current(project)!=previous, '协作方式已经改变，请刷新后再调整')
        store(path,dict(style=style))
    return dict(assistance=style)


def instructions(project,context,continuation):
    # A paused request retains its original instruction identity. Changing a
    # preference does not rebind an approval or invalidate answers mid-task.
    style = (continuation['frame']['context'].get('_assistance','standard')
             if continuation else current(project))
    guide = GUIDANCE[validate(style)]
    if not guide:
        return ''
    context['_assistance'] = style
    return '\n'+guide+BOUNDARY

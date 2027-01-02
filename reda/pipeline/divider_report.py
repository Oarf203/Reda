"""Optional, reproducible divider section for a P1 report. No inferred specifications."""
import json
import re

from reda.checks.divider import sweep
from reda.core.arguments import invalid_if
from reda.core.jsonio import parse_json


_HEADER = '### 独立分压复算 · reda-divider-v1'
_FENCE = '```reda-divider\n'


def _section(data, result):
    lines = [_HEADER,'',_FENCE.rstrip(),json.dumps(data,ensure_ascii=False,sort_keys=True),'```','']
    if not result:
        lines.append('未核验。分压条件不完整或无效，请按 engineering_sweep 核对输入。')
        return '\n'.join(lines)
    state = '满足给定条件' if not result['failed'] else '此候选未通过，不能据此排除其他方案'
    lines += [result['scope']+'。', '', result['formula']+'。', '',
              f"{state}。{result['cases']} 个端点工况，{result['failed']} 个超限。", '']
    for name,point in result['channels'].items():
        lo,hi = point['error_pct']
        lines.append(f"- {name} 目标 {point['target']}，相对误差 {lo:+.6f}% 至 {hi:+.6f}%。")
    case = result['worst_error']
    high,u = case['upper']
    low,d = case['lower']
    load = '开路' if case['load_ohm'] is None else f"{case['load_ohm']:g} Ω"
    lines += [f"- 绝对偏差最大时，{case['channel']} 路误差 {case['error_pct']:+.6f}%，"
              f"{high} 为 {u:g} Ω，{low} 为 {d:g} Ω，负载为{load}。",
              f"- 最慢到最终值的 1% 以内需 {result['settling_us']:.6f} µs。"
              f"最大总电流 {result['current_ma']:.6f} mA。",'','输入摘要 `'+result['revision']+'`']
    return '\n'.join(lines)


def extract(value):
    """Only an explicit stand-alone directive opts a record into this contract."""
    rows = re.findall(r'(?m)^[ \t]*@divider\b([^\n]*)',value)
    if not rows:
        return value,None
    invalid_if(len(rows)!=1,'调研报告只支持一个独立分压模型')
    data = parse_json(rows[0].strip())
    try:
        result = sweep(data)
    except ValueError:
        result = None
    return re.sub(r'(?m)^[ \t]*@divider\b[^\n]*','见下方独立分压复算。',value),_section(data,result)


def verify(body):
    """Recompute using this version's solver before accepting any saved result."""
    body = body.replace('\r\n','\n')
    if not has_section(body):
        return None
    invalid_if(body.count(_HEADER)!=1 or body.count(_FENCE)!=1
               or re.search(r'(?m)^[ \t]*@divider\b',body),'分压复算记录缺失或重复，请重新生成调研稿')
    data = parse_json(body.split(_FENCE,1)[1].split('\n',1)[0])
    result = sweep(data)
    invalid_if(body[body.index(_HEADER):].rstrip()!=_section(data,result),
               '调研中的分压复算结果与输入不一致，请按当前条件重新生成')
    invalid_if(result['failed'], '此分压候选未通过，请核对 '+ '、'.join(result['violations']))
    return result


def has_section(body):
    return (_HEADER in body or '见下方独立分压复算。' in body
            or re.search(r'(?m)^[ \t]*(?:@divider\b|\x60{3}reda-divider)',body))

"""Compile an H-01 draft into verification criteria, never an engineering sign-off."""
import hashlib
import json
import math

from reda.requirements import LABELS, parse


# Review procedure, required record, unresolved H-01 conditions that affect this check.
RULES = {
    'inverter': ('核对直流输入、交流输出和保护条件','隔离方案与原理图',('input_v','output_v','isolation')),
    'full_bridge': ('核查两个桥臂的上下开关及不同中点','逐脚连接及驱动网表',()),
    'unipolar_spwm': ('核对反相参考及同臂互锁','四路驱动与桥输出波形',('switch_hz',)),
    'digital_pi': ('核对反馈量、采样周期、限幅和负载阶跃','控制参数及阶跃记录',('controller',)),
    'loss_budget': ('分项核对开关、导通、磁件和辅助供电损耗','最坏工况及损耗表',('power_boundary',)),
    'output_w': ('核对额定稳态有功功率','功率分析仪记录',('load_range',)),
    'efficiency_pct': ('按额定输出和全部输入有功功率计算','同步功率测量记录',('power_boundary','output_w')),
    'regulation_pct': ('对照约定负载范围内稳态有效值','负载扫描及测量不确定度',('load_range','output_v')),
    'output_hz': ('复核基波频率','输出波形及频率记录',()),
    'switch_hz': ('检查载波频率','定时器配置与开关波形',('controller',)),
    'thd_pct': ('按约定带宽及谐波次数计算电压失真','频谱与仪器记录',('load_range',)),
    'breathing': ('核对调光支路并记录完整明暗变化，区分连续渐变与开关闪烁', '支路引脚记录、光强随时间变化的实测曲线', ('brightness',)),
    'blink': ('核对开关驱动并观察亮灭交替', '驱动连接与亮灭时序记录', ()),
    'usb_c': ('核对接口型号、封装、引脚与正反插连接', 'BOM、封装图与接口网表', ()),
    'fan': ('按指定风扇核对供电、线序与控制方式，验证启动及失效时的实际转速',
            '风扇手册、接口网表、启动电流及故障注入实测记录', ('input_v','fan_rating','fan_fault')),
    'ntc': ('逐路核对阻温曲线、分压与采样输入范围，验证断线和短路边界',
            '探头手册、引脚网表、极限电压计算和温度校准记录', ()),
    'charging': ('按电池及充电器手册核对充电条件、终止和保护，复核首件记录', '已复核手册、充电曲线与温度记录', ('battery_v','input_v','charge_ma','protection','cells')),
    'lithium': ('核对电池化学体系与电源树、充电器的兼容性', '电池型号、规格书和全范围供电检查', ('battery_v','protection','cells')),
    'led': ('核对 LED 料号、极性、限流和工作电流', 'BOM、引脚网表、工作电流记录', ('brightness',)),
    'temperature_humidity': ('在约定环境下对照校准仪表，分别记录温度和湿度误差', '参考值、传感器读数与环境条件', ()),
    'oled': ('核对控制器、电平与显示内容', '屏幕型号、接口连接与显示测试记录', ()),
    'bluetooth': ('按目标设备测试发现、连接和数据传输', '蓝牙配置与通信记录', ()),
    'wifi': ('核对制式并测试入网和数据传输', '无线配置与通信记录', ()),
    'wireless': ('核对无线链路及目标场景下的数据收发', '接口设计与收发测试记录', ()),
    'low_power': ('按工作模式和占空比核算并测量平均功耗', '分模式电流曲线和功耗预算', ()),
    'reuse': ('比对候选来源、授权范围、版本和实际复用差异', '来源版本、许可证依据与差异表', ()),
    'cells': ('核对电池包节数与串并联关系，不以标称电压反推', '电池包规格书与接线图', ()),
    'color': ('核对 LED 型号对应的发光颜色并复核首件', '料号对应的手册和首件发光记录', ()),
    'period_s': ('从实测光强曲线读取相邻同相位点的时间差，逐周期比较；计算值仅供预估', '带时间刻度的光强曲线、测试条件和各周期读数', ('period_tolerance',)),
    'input_v': ('核对外部输入全范围内各供电路径的工作条件，不能只测标称点', '电源树、器件推荐范围与输入边界实测记录', ()),
    'battery_v': ('核对电池工作区间与负载、保护及充电器的兼容性', '电池手册与电源树全范围检查', ('battery_v',)),
    'output_v': ('在约定输入与负载条件下逐点核对输出', '输入、负载条件与输出电压实测记录', ('input_v',)),
    'charge_ma': ('核对设定值及实测电流与电池允许值，不能仅以芯片额定值判定', '电池限值依据、设定计算与充电电流实测记录', ('battery_v','protection')),
    'capacity_mah': ('在规定放电条件下核对可用容量', '电池规格和容量测试记录', ()),
    'cost_cny': ('按约定数量及费用口径核算单板成本', '带日期、批量、币种及费用明细的报价和 BOM', ()),
    'board_mm': ('按约定方向分别核对板框长、宽，不以面积代替', '带尺寸的板框图和长宽读数', ()),
    'runtime_h': ('在约定工况下从满电记录至规定终止条件', '负载与占空比、起止时间和截止条件', ('battery_v',)),
}


def _canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()


def build(draft):
    if not isinstance(draft,dict) or not isinstance(draft.get('source'),dict):
        raise ValueError('需要 H1 生成的 requirements.json')
    # Re-derive the complete draft so edited fields, dropped conflicts and stale offsets cannot pass silently.
    original = parse(draft['source'].get('text'))
    data = _canonical(original)
    if data!=_canonical(draft):
        raise ValueError('需求与原文或当前解析规则不一致，请用 H1 重新生成')
    questions = {p['field']:p['question'] for p in original['pending']}
    criteria = []
    for key,item in original['fields'].items():
        method,record,dependencies = RULES[key]
        target = {k:v for k,v in item.items() if k!='evidence'}
        if item['value'] is False:
            method = '检查设计及全部工作模式，确认未引入该功能；资料缺失不能证明不存在'
            record = '完整 BOM、网表和功能排除复核记录'
            dependencies = ()
        if item['operator']=='approx':
            tolerance = 'period_tolerance' if key=='period_s' else key+'_tolerance'
            questions.setdefault(tolerance,f'{LABELS[key]}允许偏差多少？')
            dependencies = (*dependencies,tolerance)
        if key=='low_power' and item['value']:
            questions['power_limit'] = '低功耗对应哪些工作模式、占空比和功耗上限？'
            dependencies = (*dependencies,'power_limit')
        blocked = sorted(set(dependencies).intersection(questions))
        if key in ('input_v','battery_v') and item['operator']=='range':
            check = 'coverage'
        elif key=='board_mm':
            check = 'dimensions'
        elif type(item['value']) in (int,float) or item['operator']=='range':
            check = 'numeric'
        else:
            check = 'review'
        criteria.append(dict(id='H2.'+key,field=key,label=LABELS[key],target=target,source=item['evidence'],
                             priority='preference' if item['operator']=='prefer' else 'required',
                             check=check,method=method,evidence_required=record,blocked_by=blocked,
                             status='blocked' if blocked else 'unverified'))
    if not criteria and not questions:
        raise ValueError('未找到可复核的需求')
    return dict(schema='reda.acceptance.v1',requirements_sha256=hashlib.sha256(data).hexdigest(),
                source=original['source'],status='blocked' if questions or not criteria else 'unverified',
                criteria=criteria,questions=[dict(field=k,question=q) for k,q in questions.items()],
                conflicts=original['conflicts'],unparsed=original['unparsed'])


def _scalar(target,actual):
    value,op = target['value'],target['operator']
    if op=='range':
        low,high = value
        left,right = target.get('exclusive',(False,False))
        return (actual>low if left else actual>=low) and (actual<high if right else actual<=high)
    return {'lt':actual<value,'gt':actual>value,'min':actual>=value,'max':actual<=value,'eq':actual==value}[op]


def compare(criterion,actual,unit):
    """Return a numerical comparison only, not approval of the evidence or product."""
    target = criterion['target']
    if criterion['blocked_by'] or target['operator']=='approx':
        return 'blocked'
    kind = criterion['check']
    if kind=='review' or unit!=target['unit']:
        return 'unverified'
    values = [actual] if kind=='numeric' else actual
    if not isinstance(values,list) or len(values)!=(1 if kind=='numeric' else 2):
        return 'unverified'
    if not all(type(x) is int or (type(x) is float and math.isfinite(x)) for x in values):
        return 'unverified'
    if kind=='coverage':
        if actual[0]>actual[1]: return 'unverified'
        low,high = target['value']
        ok = actual[0]<=low and actual[1]>=high
    elif kind=='dimensions':
        if min(actual)<=0: return 'unverified'
        ok = all(_scalar(dict(target,value=limit),x) for limit,x in zip(target['value'],actual))
    else:
        ok = _scalar(target,actual)
    return 'within' if ok else 'outside'

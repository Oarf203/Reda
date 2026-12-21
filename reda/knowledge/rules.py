"""Review topics are not 66 unconditional DRC checks. Numbers follow the source checklist."""
from math import isfinite

from reda.caba.boundaries import propagate

# A topic is a review instruction, never a design threshold. Hard limits need a
# scoped project rule and a measurement in the same unit and revision.
_TOPICS = (
    ('decision', '先确认功能框图与模块依赖'),
    ('decision', '确认环境、工况、认证、成本与交期'),
    ('conditional', '复核架构、封装与供应渠道'),
    ('verification', '确定调试接口与关键测点'),
    ('decision', '区分首版必验要求和后续目标'),
    ('conditional', '按板厂叠层和翘曲要求核对铜与介质对称性'),
    ('conditional', '核对关键信号的相邻参考平面'),
    ('objective', '评估电源地耦合及目标阻抗'),
    ('experience', '分配层用途，比较优选走线方向'),
    ('conditional', '核对换层前后的参考与回流通道'),
    ('hard', '保持已确认的结构锁定项不变'),
    ('hard', '遵守已确认的禁布区与绝缘约束'),
    ('experience', '围绕信号流与接口规划核心器件'),
    ('conditional', '检查引脚到去耦电容及回流的完整路径'),
    ('conditional', '依据时钟源要求核对晶振回路和干扰'),
    ('conditional', '核查模拟与数字回流，不能默认分地'),
    ('conditional', '复核发热器件和敏感器件的耦合'),
    ('experience', '检查外露接口到防护器件的真实路径'),
    ('hard', '禁止候选移动锁定器件'),
    ('conditional', '按实体及工艺审查双面装配，不凭投影判冲突'),
    ('verification', '验证探针空间、限高与遮挡'),
    ('decision', '先核对回流连续性，再评估阻抗'),
    ('experience', '结合参考、损耗和换层选择信号层'),
    ('conditional', '依据具体接口核查差分时延及耦合'),
    ('conditional', '核查蛇形补偿的间距与自耦风险'),
    ('experience', '结合工艺与信号要求检查折角'),
    ('objective', '比较不必要的换层、寄生和回流代价'),
    ('conditional', '检查跨分割和反焊盘造成的参考缺口'),
    ('conditional', '按工作电流和压降预算核对供电路径'),
    ('conditional', '复核过孔工艺、载流和参考切换'),
    ('conditional', '依据拓扑和边沿核查分支、端接'),
    ('conditional', '依据焊接与散热要求选择焊盘连接'),
    ('conditional', '复核稳压器至负载的供电与去耦网络'),
    ('verification', '评估电源岛、分割与谐振风险'),
    ('experience', '检查地平面完整性和实际回流'),
    ('objective', '减少大电流及高变化率回路面积'),
    ('verification', '核对损耗、散热、环境和温升验证'),
    ('conditional', '评估最坏工况的压降和电流密度'),
    ('conditional', '用已确认的叠层和公差复核阻抗'),
    ('conditional', '逐段核对高速信号的参考连续性'),
    ('experience', '检查敏感线与开关节点的隔离'),
    ('conditional', '按器件要求审查接口防护顺序和泄放路径'),
    ('verification', '明确屏蔽、机壳连接及 EMC 验证'),
    ('verification', '复核入口保护、滤波和安规依据'),
    ('conditional', '区分工艺极限和量产舒适窗口'),
    ('conditional', '依据实际拼板方案确认工艺边、工具孔与定位点'),
    ('conditional', '按工艺要求检查铜平衡与阻焊坝'),
    ('conditional', '核对钻孔类型、能力和换刀代价'),
    ('verification', '复核朝向、焊盘、钢网和装配工艺'),
    ('verification', '验证关键节点可测性及测试覆盖'),
    ('conditional', '核对整单供货、交期、生命周期与备选'),
    ('verification', '逐页交叉核对启动条件、上下拉与时序'),
    ('verification', '复核布局流向、回流和热路径'),
    ('verification', '评审关键网络而非只看连通'),
    ('verification', '逐项列出 DRC/ERC 以外的验收缺口'),
    ('verification', '记录仿真覆盖，单列实测义务'),
    ('decision', '保留改版原因、差异和恢复点'),
    ('decision', '提前检查返工风险及验证条件'),
    ('experience', '先锁结构再规划核心件与分立件'),
    ('experience', '先回流后阻抗'),
    ('experience', '按量产条件审查原型方案'),
    ('experience', '测试可达性先于继续缩小面积'),
    ('experience', '对缺货高风险物料先核对替代方案'),
    ('decision', '豁免保留理由、范围、审核人及有效期'),
    ('objective', '比较热、电流、工艺及改版余量'),
    ('decision', '缺少证据时明确待验证范围和责任'),
)
TOPICS = {n: dict(rule=n, level=level, title=title)
          for n, (level, title) in enumerate(_TOPICS, 1)}


def text(value, limit=160):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value)>limit:
        raise ValueError('请填写有效的短文本')
    return value


def topic(number):
    if type(number) is not int or number not in TOPICS:
        raise ValueError('规则编号应为 1–66')
    return TOPICS[number]


def number(value):
    if type(value) not in (int, float) or not isfinite(value) or abs(value)>1e15:
        raise ValueError('需要有限工程数值')
    return value


def _pair(pair, *, limits=False):
    if not isinstance(pair, list) or len(pair)!=2 or pair == [None, None]:
        raise ValueError('范围需要两个端点')
    for end in pair:
        if not (limits and end is None):
            number(end)
    if None not in pair and pair[0]>pair[1]:
        raise ValueError('上下界顺序有误')
    return pair


def manual(requested):
    if not isinstance(requested, list) or len(requested)>66:
        raise ValueError('review 应为要人工复核的规则编号列表')
    for key in sorted(set(topic(n)['rule'] for n in requested)):
        spec = topic(key)
        soft = spec['level'] in ('objective','experience')
        yield dict(id=f'review.{key}', rules=[key], title=spec['title'], level=spec['level'],
                   subjects=[], risk='medium' if soft else 'high', cost=2,
                   status='advice' if soft else 'unknown', source='工程清单 #'+str(key),
                   reason='仅列入人工评审，未提供适用条件和独立检查证据。',
                   next='请工程师复核适用性，补充项目依据和验收记录。')


def compare(checks, facts, snapshot):
    """Compare homogeneous project bounds. A loose enclosure is not a witness."""
    if not isinstance(checks,list) or len(checks)>64 or not isinstance(facts,dict) or len(facts)>64:
        raise ValueError('checks 和 facts 各限 64 项')
    for key, value in facts.items():
        text(key)
        if value is not None and type(value) is not bool:
            raise ValueError('条件仅接受 true、false 或 null')
    rows, skipped, seen = [], [], set()
    for check in checks:
        if not isinstance(check,dict) or check.keys()-{
                'id','subject','rule','when','unit','allowed','source','measurement','kind'}:
            raise ValueError('项目判据字段不正确')
        ref = text(check['id'],64)
        if ref in seen:
            raise ValueError('项目判据编号重复')
        seen.add(ref)
        spec = topic(check['rule'])
        subject = text(check['subject'])
        unit = text(check['unit'],24)
        allowed = _pair(check['allowed'], limits=True)
        kind = check.get('kind','enclosure')
        if kind not in ('enclosure','operating_range'):
            raise ValueError('请选择保守包络或必须覆盖的工作范围')
        when = check.get('when',{})
        if not isinstance(when,dict) or len(when)>16:
            raise ValueError('适用条件应为布尔值映射')
        for key, required in when.items():
            text(key)
            if type(required) is not bool:
                raise ValueError('条件目标应为布尔值')
        if any(facts.get(k) is not None and facts[k]!=v for k,v in when.items()):
            skipped.append(dict(id=ref, rule=spec['rule'], reason='condition_false'))
            continue
        gaps = [k for k in when if facts.get(k) is None]
        row = dict(id='check.'+ref, rules=[spec['rule']], title=subject+' · '+spec['title'],
                   subjects=[subject], status='unknown', risk='high', cost=1,
                   level='hard' if spec['level']=='hard' else 'conditional',
                   bounds=dict(allowed=allowed,unit=unit,kind=kind),
                   next='补齐同版来源、单位及测量或工况范围，再按项目判据复核。')
        rows.append(row)
        m = check.get('measurement')
        if m is not None and (not isinstance(m,dict) or m.keys()-{'source','snapshot','unit','interval'}):
            raise ValueError('测量仅接受 source、snapshot、unit、interval')
        if gaps:
            row.update(reason='适用条件待确认：'+'、'.join(gaps),
                       question='是否满足以下适用条件：'+'、'.join(gaps)+'？',
                       next='确认适用条件后重新预审。')
        elif not check.get('source') or not m or not m.get('source'):
            row.update(reason='缺少项目限值依据或工况数据来源。')
        elif not snapshot or m.get('snapshot')!=snapshot:
            row.update(reason='工况数据未绑定当前工程快照。')
        elif m.get('unit')!=unit:
            row.update(reason='单位不一致，不自动换算或推断。')
        else:
            row['source'] = text(check['source'])+' / '+text(m['source'])
            interval = _pair(m['interval'])
            report = propagate(dict(interval=interval, allowed=allowed))
            row['bounds']['interval'] = interval
            if report['status']=='inside':
                row.update(status='conditional',reason='声明范围在项目限值内；未验证来源真实性或实物。',
                           next='核对输入、工况覆盖和独立检查记录。')
            elif report['status']=='outside' or kind=='operating_range':
                row.update(status='refuted',reason='在所给模型下，项目限值不能覆盖所声明的范围。',
                           next='先复核限值和工况来源，再比较调整方案。')
            else:
                row.update(reason='保守包络与限值部分重叠，未得到可达到的越界点。',
                           next='缩窄包络或取得可复现的越界工况。')
    return rows, skipped

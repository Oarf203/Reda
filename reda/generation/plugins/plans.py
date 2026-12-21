"""Domain suggestions only. Compute values are relative estimates for preview."""
from dataclasses import dataclass


@dataclass(frozen=True)
class _Plan:
    hypothesis: str
    premise: str
    effect: str
    checks: tuple
    compute: int
    risk: str
    mode: str = ''
    repair: bool = False


def ask_requirement(s):
    question = ('两份要求分别适用于哪些工况，哪个版本仍有效？' if s.conflict else
                '在哪个最坏工况下必须满足什么上下限，单位是什么？')
    return _Plan(
        f'请确认 {s.subject} 的验收条件。{question}',
        '保留需求原话与待确认项，允许暂缓回答。',
        '区分硬性要求和偏好，标出影响当前判据的缺失答复。',
        ('original_wording', 'operating_condition', 'owner_confirmation'),
        1, 'low', 'wish')


def derive_constraints(s):
    return _Plan(
        f'把 {s.subject} 的需求换算到同一单位，检查公差叠加后是否仍有可行区间。',
        '上下限、严格与非严格不等式均须能追溯到原需求。',
        '分别保留不相容的约束及出处，待澄清后再取交集。' if s.conflict else
        '给出按工况分开的约束草案、单位和边界测试点。',
        ('requirement_trace', 'unit_conversion', 'limit_direction', 'tolerance_stack'),
        2, 'low', 'wish')


def search_reference(s):
    return _Plan(
        f'本地资料中能否找到适用于 {s.subject} 当前版本与工况的原始出处？',
        '只查可用的本地参考，转载按上游来源归并。',
        '对照冲突原文的页码、修订号与脚注。' if s.conflict else
        '列出可复核的文档位置、适用范围和未覆盖项。',
        ('source_lineage', 'revision', 'locator', 'scope', 'reuse_license'),
        2, 'low', 'wish')


def select_topology(s):
    return _Plan(
        f'候选拓扑能否在 {s.subject} 的输入和负载极限下同时满足增益与器件耐受范围？',
        '各分支使用同一输入范围、负载包络和隔离要求。',
        '先按极端工况筛选，再比较损耗、保护需求和器件可得性。',
        ('input_envelope', 'gain_margin', 'device_stress', 'isolation', 'loss_budget'),
        4, 'high', 'synthesis', repair=s.refuted)


def inspect_part_fit(s):
    return _Plan(
        (f'能否为 {s.subject} 筛出推荐供电范围、引脚和封装均匹配的替代料？' if s.refuted else
         f'{s.subject} 的完整订货料号是否覆盖实际供电、引脚与焊盘条件？'),
        '核对供电连接和原厂手册推荐范围，不以系列典型值或绝对最大值代替。',
        '仅列出待复核的替代料，无合格项时保留缺口，不换料。' if s.refuted else
        '分列缺失的料号后缀、手册条件、供电证据及封装尺寸。',
        ('full_mpn', 'supply_connection', 'recommended_range', 'manual_footnotes',
         'pin_map', 'footprint_pitch'),
        4 if s.refuted else 2, 'medium', 'parts', repair=s.refuted)


def plan_schematic(s):
    return _Plan(
        f'按独立引脚意图重建 {s.subject} 的连接草案，重开回读后网表能否保持一致？',
        '先冻结器件引脚表、跨页标签和电源域，保留有意悬空的引脚。',
        '定位漏接、误并网及一对多连接差异，列出需人工复核的页。',
        ('pin_intent', 'power_domains', 'label_scope', 'multi_terminal', 'netlist_readback'),
        4, 'medium', 'schematic', repair=s.refuted)


def choose_process(s):
    return _Plan(
        f'{s.subject} 的候选层叠和制程能否覆盖线宽、间距、孔径与阻抗要求？',
        '工艺能力、报价和交期须对应同一厂商、版本、板厚及有效期。',
        '排除硬约束不相容的工艺，再按同口径比较价格和交期。',
        ('process_revision', 'stackup', 'width_gap', 'drill_aspect', 'impedance', 'quote_validity'),
        3, 'medium', 'strategy', repair=s.refuted)


def place_near(s):
    p = s.params
    return _Plan(
        f'固定 {p["reference"]}，只移动 {p["target"]} 能否满足 {p["constraint_ref"]}？',
        '目标与参照必须不同，目标可移动，距离规则和单位已由工程明确指定。',
        '对照不改板基线和候选位置，检查距离、锁定对象与计划外差异。',
        ('distance', 'locked_unchanged', 'keepouts', 'diff_scope', 'readback', 'native_drc'),
        5, 'high', 'board', repair=True)


def plan_route(s):
    net = s.params.get('net')
    return _Plan(
        f'在同等搜索预算下，优先处理 {net or "目标网络"} 的受限通道能否改善整网连通和回流？',
        '只考虑允许调整的整网，锁定网络、禁布区和层叠保持不变。' if net else
        '需先明确单个目标网络，不扩大为全板布线。',
        '对照原顺序和局部优先顺序，比较未连点、过孔、线长及相邻网影响。',
        ('locked_nets', 'whole_net', 'clearance', 'pair_skew', 'return_path', 'native_drc'),
        7, 'high', 'board', repair=True)


def inspect_local_copper(s):
    return _Plan(
        f'{s.subject} 的异常图元附近是否仍有同网铜环、相邻线段及过孔构成的跨层通路？',
        '按同版分层铜几何与孔跨层范围重建连接，单个异常图元不足以判定断路。',
        '逐处定位失连边界及可能的旁路。' if s.refuted else
        '逐处列出可重建的路径与缺失铜层，无法重建的部分保留未知。',
        ('annular_ring', 'adjacent_traces', 'same_net_vias', 'layer_span',
         'connectivity', 'return_path'),
        3, 'medium', 'copper')


def check_assembly(s):
    return _Plan(
        f'{s.subject} 在最坏装配公差下是否仍有足够的高度、插拔和工具空间？',
        '图纸与实体须对应同一料号和板版次，占位盒只用于初筛。',
        '区分静态干涉、插拔途中碰撞和缺失的实体尺寸。',
        ('pin_one', 'side_mirror', 'height_limit', 'tolerance_stack', 'insertion_sweep', 'solid_model'),
        5, 'medium', 'assembly')


def run_study(s):
    return _Plan(
        (f'在原反例工况直接精算，能否复现 {s.subject} 的越界量？' if s.refuted else
         f'优先精算 {s.subject} 接近阈值和模型切换处的离散点，哪些点仍需复核？'),
        '使用同一公式、网格和阈值，留出点不参与拟合。',
        '逐点记录直接计算与近似误差，未算点保留未知，不外推连续区间。',
        ('model_scope', 'grid_units', 'threshold', 'holdout_error', 'direct_recompute'),
        2 if s.refuted else 6, 'medium', 'study')


def repair_claim(s):
    # A tool being present alone does not identify the root cause.
    if any(word in s.criteria for word in ('供电', '电压', '料号', '封装', '脚距', 'supply', 'voltage', 'mpn', 'pitch')):
        return _part_repair(s)
    if 'net' in s.params or any(word in s.criteria for word in ('断路', '回流', '铜', 'open circuit', 'copper')):
        return _Plan(
            f'能否在 {s.subject} 已定位的失连边界内恢复原网连接？',
            '先重建分层通路，缺少边界时停止在局部查证。',
            '列出需复核的整网和相邻回流路径，保留锁定铜。',
            ('connectivity', 'fault_boundary', 'locked_nets', 'return_path', 'native_drc'),
            5, 'high', 'repair', repair=True)
    return _Plan(
        f'针对 {s.subject}，只调整导致反例的一个设计选择能否恢复原判据余量？',
        '先定位可复现的根因，保持原验收阈值、工况与未受影响对象不变。',
        '按硬边界筛选方案，再按偏好权重比较余量，列出需回归的下游判据。',
        ('root_cause', 'unchanged_criteria', 'baseline_diff', 'dependent_claims'),
        4, 'high', 'repair', repair=True)


def _part_repair(s):
    return _Plan(
        f'保持 {s.subject} 原供电与接口约束，是否有推荐范围合适的替代料？',
        '先核实完整料号、实际供电连接和手册条件，不能用典型值替代。',
        '仅筛选替代料并列出引脚、封装和物料表复核项，缺料时保留阻断。',
        ('full_mpn', 'supply_connection', 'recommended_range', 'pin_map', 'footprint', 'bom_consistency'),
        4, 'high', 'repair', repair=True)


def combine_candidates(s):
    checks = ('same_snapshot', 'same_context', 'forbidden_pairs', 'unique_choices', 'budget')
    cross_checks = []
    if {'parts', 'strategy'} <= s.available:
        cross_checks.append('package_process_fit')
    if {'board', 'assembly'} <= s.available:
        cross_checks.append('placement_envelope')
    if {'board', 'copper'} <= s.available:
        cross_checks.append('net_layer_consistency')
    return _Plan(
        f'{s.subject} 的各分支在同一工况、共享约束和分项预算下能否兼容？',
        '仅使用当前范围已确认的禁配，缺证与历史超时不作永久排除。',
        '逐层剪去禁配和超预算前缀，保留去重后的兼容组合与原基线作比较。',
        checks + tuple(cross_checks), 2 + len(cross_checks), 'medium', 'combination', repair=s.refuted)


BUILDERS = {fn.__name__: fn for fn in (
    ask_requirement, derive_constraints, search_reference, select_topology, inspect_part_fit,
    plan_schematic, choose_process, place_near, plan_route, inspect_local_copper, check_assembly,
    run_study, repair_claim, combine_candidates,
)}

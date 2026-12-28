"""Per-turn tool menus and short-lived resource leases. Never grant permission here."""
from contextlib import contextmanager
import re

from reda.core import security
from reda.core.locks import exclusive
from reda.core.arguments import InvalidArguments

# Only defer specialist families. A turn can request them without changing saved
# preferences. Small menus, diagnostics and clients without a question stay whole.
FAMILIES = {
    'hardware': ('hardware_', r'硬件|器件|封装|原理图|电路|设计|布线|布局|pcb|料号|模块'),
    'workflow': ('workflow_', r'方案|需求|交付|验证|逆变|工作流|验收|复核'),
    'simulation': ('sim_', r'仿真|波形|spice|模拟'),
    'draft': ('draft_', r'草[图稿]|文件|编辑|修改|修复|保存|写入'),
    'plan': ('task_', r'计划|继续|恢复|续跑|任务'),
    'reference': ('reference_', r'调研|可行性|参考|检索|搜|查|对标|手册'),
    'skills': ('skill_', r'技能|插件|skill|^\s*/'),
    'evidence': ('evidence_', r'证据|回执|历史|复查|复核|核对|验证|回读|追溯|evidence'),
}


def answer_only(question):
    """Respect an explicit request for a plain reply even in a tool-enabled profile."""
    from .turn_diagnostics import question_kind
    text = (question or '').strip()
    return bool(question_kind(text) or re.fullmatch(r'[。.…？?！!]+',text) or
                re.match(r'^(?:请)?(?:(?:不要|不用|无需|禁止)(?:使用|调用)(?:任何)?工具|只(?:要|需)?(?:回答|解释|回复)(?:一下|原因)?)(?:[，,。！!\s]|$)',text))


def menus(eligible, question):
    if not question or len(eligible) <= 18 or 'activate_tools' not in eligible:
        return {}
    return {group:members for group,(prefix,pattern) in FAMILIES.items()
            if not re.search(pattern,question,re.I)
            and (members:=[name for name in eligible if name.startswith(prefix)
                           and name not in question and name not in ('workflow_plan','workflow_find')])}


def activate(project,stage,args,context):
    group = args['group']
    with security.guard(project,stage,'analysis','activate_tools',args):
        names = context.get('_deferred',{}).get(group)
        if not names:
            raise InvalidArguments('没有该待加载工具组，请核对本轮可用目录')
        return dict(group=group,tools=names,scope='仅本轮；执行时另核对权限')


@contextmanager
def lease(project, name):
    # A nonblocking cross-process lock, independent of the writer lock inside
    # each executor. Do not hold it while the model runs or waits for approval.
    action = security.classify(name)
    if name in ('find_device','find_devices','draw_native','generate_schematic'):
        from reda.core.config import settings_path
        with exclusive(settings_path().parent/'agent-locks/eda-session.lock'):
            security.checkpoint()
            yield
    elif action in ('project','copy','check','restore','archive','share'):
        with exclusive(project/'.pipeline/locks/agent-mutation.lock'):
            security.checkpoint()
            yield
    else:
        yield

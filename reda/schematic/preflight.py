"""Local P4 input checks. No draft, editor, approvals or stage transitions here."""
import re

from reda.core import security
from reda.core.digest import fingerprint, sha
from reda.core.jsonio import mapping, parse_json
from reda.hardware_ir import checked
from reda.ops import driver
from reda.pipeline import stages
from reda.pipeline.prerequisites import upstream
from . import draft, layout, review
from .semantics import compile_design, port_index

POINTER = 'native-schematic.json'
DESIGN = 'design.json'
INTENT = 'engineering-intent.json'


def _intent_file(root):
    # A broken link or malformed new input must not silently enable legacy fallback.
    path = root/INTENT
    return INTENT if path.exists() or path.is_symlink() or not (root/'intent.json').exists() else 'intent.json'


def _read(root, name, hashes):
    path = checked(root, name)
    if path.stat().st_nlink != 1 or path.stat().st_size > 2**20:
        raise ValueError('输入不是独立文件或超过 1 MiB')
    raw = path.read_bytes()
    hashes[name] = sha(raw)
    data = mapping(parse_json(raw.decode('utf-8-sig')), name)
    if name == DESIGN:
        return compile_design(data, root)
    if not all(len(pin.split('.')) == 2 and all(pin.split('.')) and isinstance(net, str)
               for pin, net in data.items()):
        raise ValueError('需要逐脚意图，空字符串表示明确 NC')
    return data


def load_inputs(root):
    hashes = {}
    ir = _read(root, DESIGN, hashes)
    intent = _read(root, _intent_file(root), hashes)
    return ir, intent, hashes


def assess(root, *, cards=None):
    """Return private executor inputs separately from the small, model-visible receipt."""
    cards = stages.card_snapshot(root) if cards is None else cards
    numbers = {key:f'P{i}' for i,key in enumerate(cards,1)}
    hashes, counts, gaps, actions = {}, {}, [], []
    intent_file = _intent_file(root)

    def need(stage, tool, reason, **fields):
        gaps.append(reason)
        if fields.get('file') in hashes:
            fields['previous'] = hashes[fields['file']]
        actions.append(dict(stage=stage, tool=tool, **fields))

    ir = intent = None
    for name in (DESIGN, intent_file):
        try:
            if not (root/name).is_file():
                raise ValueError('文件缺失')
            value = _read(root, name, hashes)
            if name == DESIGN:
                pages = layout.groups(value)
                port_index(value, pages)
                ir = value
                counts.update(parts=len(ir['components']), pages=len(pages), nets=len(ir['nets']))
            else:
                intent = value
                counts['pins'] = len(intent)
        except (security.AccessDenied, security.ApprovalRequired):
            raise
        except draft.ERRORS as exc:
            error = str(exc)[:160]
            if name == DESIGN:
                need('P4', 'prepare_design', '用 prepare_design 补齐 design.json 的物理脚功能、网络和真实候选 · '+error,
                     file=name, required='parts: pins/nets/candidates[code,mpn,package,source,pins]')
            else:
                need('P2', 'record_intent', '请架构工序用 record_intent 独立记录逐脚意图，禁止照抄草图或网表 · '+name+' '+error,
                     file=INTENT, required='按架构及手册提供 位号.物理脚号 → 网络名，明确 NC 用空串')
    if ir is not None and intent is not None:
        try:
            review.freeze(ir, intent)
        except (security.AccessDenied, security.ApprovalRequired):
            raise
        except ValueError as exc:
            need('P2', 'record_intent', '独立核对架构与手册，不得为通过检查反改意图 · '+str(exc)[:160], file=INTENT)
            need('P4', 'prepare_design', '核对 design.json 的物理引脚、网络及 NC，按核实结果纠错', file=DESIGN)
    previous = ''
    try:
        if stages.read_stage(root, 'P4',cards=cards)['status'] == 'skipped':
            raise ValueError('原理图工序已跳过')
        parents = upstream(root,cards=cards)
    except (security.AccessDenied, security.ApprovalRequired):
        raise
    except draft.ERRORS as exc:
        reason = str(exc)[:180]
        match = re.fullmatch(r'上游未验收 (P[0-9]+)', reason)
        if match:
            key = match[1]
            rule = cards[key]['rule']
            number = numbers[key]
            review_note = '待人工同版签认后' if rule['kind']=='review' else ''
            need(key, 'check_'+rule['kind'], f'请先验收上游工序 {number}，{review_note}复查 '+', '.join(rule['files']),
                 number=number, files=rule['files'], manual_review=rule['kind']=='review')
        else:
            need('project', 'engineering_progress', '核对工序状态、上游版本及签认 · '+reason)
    try:
        for name in ('engineering', 'native-attempts', POINTER):
            path = root/name
            if path.resolve()!=path or path.exists() and name!=POINTER and not path.is_dir():
                raise ValueError('隔离绘图路径无效 '+name)
        if (root/POINTER).exists():
            previous = driver.sha(checked(root, POINTER))
    except (security.AccessDenied, security.ApprovalRequired):
        raise
    except draft.ERRORS as exc:
        need('project', 'engineering_progress', '人工检查工程目录和版本指针 · '+str(exc)[:120])

    ready = None
    proof = dict(status='BLOCKED', inputs=hashes, authorized=False, **counts)
    if not gaps:
        ready = ir, intent, hashes, parents
        proof.update(status='READY', upstream_sha256=fingerprint(parents))
        args = dict(mode='source')
        if previous:
            args['previous'] = previous
        actions.append(dict(stage='P4', tool='draw_native', args=args,
                            scope='仅按工程输入另开隔离副本；需单独授权，不采用 L1 或旧版 wiring'))
    # Stored stage keys are not delegate() numbers, especially after inserting a custom stage.
    for action in actions:
        if action['stage'] in numbers:
            action['number'] = numbers[action['stage']]
    return ready, dict(can_draw=bool(ready), next=actions[0]['tool'], actions=actions,
                       missing=gaps, preflight=proof)


def guide(result, plan):
    """Preserve the actual tool outcome; READY describes inputs, never a drawing."""
    return {**result, **plan, 'missing':plan['missing']+result.get('missing', [])}

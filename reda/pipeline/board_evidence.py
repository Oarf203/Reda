"""Optional same-board evidence for placement, routing, native DRC and fabrication reviews."""
import re
from pathlib import PurePosixPath

from reda.core.jsonio import mapping, parse_json
from reda.core.paths import internal_engineering_name
from reda.pipeline.evidence import _digest

ROUTING = '<!-- reda-board '
FAB = 'reda-fab-v1'


def _source(text, stage, bound):
    if stage == 'P6':
        data = mapping(parse_json(text),'布局记录')
        if 'board_file' in data or 'pcb_sha256' in data:
            return data
    if stage == 'P7':
        if '<!-- reda-board' not in text:
            return
        lines = [s.strip() for s in text.splitlines() if '<!-- reda-board' in s]
        if len(lines) != 1 or not lines[0].startswith(ROUTING) or not lines[0].endswith('-->'):
            raise ValueError('布线报告需包含唯一完整的 reda-board 记录')
        return mapping(parse_json(lines[0][len(ROUTING):-3]), 'reda-board')
    if stage == 'P8':
        data = mapping(parse_json(text), 'PCB DRC')
        if bound or 'board_file' in data:
            return data
    if stage == 'P10':
        # Older reviews may contain an arbitrary human-readable manifest.
        if not bound and FAB not in text:
            return
        data = mapping(parse_json(text), '制造清单')
        if data.get('format') != FAB:
            raise ValueError('已绑定 PCB 的制造清单需要 reda-fab-v1 格式')
        return data


def _attachment(project, name, expected, *, board=False):
    if (not isinstance(name, str) or not name or len(name) > 240 or not name.isprintable()
            or any(c in name for c in '\\:*?"<>|') or name.startswith('/')
            or any(p in ('', '.', '..') or p.endswith(('.', ' ')) for p in name.split('/'))):
        raise ValueError('需要规范的项目相对文件名')
    path = PurePosixPath(name)
    if board:
        if any(internal_engineering_name(p) for p in path.parts):
            raise ValueError('内部或试绘副本不能登记为工程板')
        if path.suffix.lower() != '.epcb2':
            raise ValueError('板文件需要 .epcb2 后缀')
    elif len(path.parts) < 2 or path.parts[0] != 'fab':
        raise ValueError('制造清单附件须位于项目 fab 目录')
    if not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected):
        raise ValueError('文件 SHA-256 无效 '+name)
    if _digest(project,name) != expected or not (project/name).stat().st_size:
        raise ValueError('缺少文件、文件为空或 SHA-256 不匹配 '+name)


def verify(project, stage, text, upstream=None):
    """Hash the actual board and outputs. Include these files in ordinary stale checks."""
    previous = (upstream or {}).get('evidence') or {}
    bound = (upstream or {}).get('status') == 'passed' and 'board_file' in previous
    data = _source(text, stage, bound)
    if not data:
        return {}, {}
    board, digest = data.get('board_file'), data.get('pcb_sha256')
    _attachment(project,board,digest,board=True)
    if bound and (board != previous['board_file'] or digest != previous.get('pcb_sha256')):
        raise ValueError('板文件与上游核验版本不一致')
    evidence = dict(board_file=board,pcb_sha256=digest)
    artifacts = {board:digest}
    if stage == 'P10':
        if not bound:
            raise ValueError('请先核验同版 PCB 的 DRC 报告')
        files = mapping(data.get('files'), '制造文件 SHA-256 清单')
        if len(files) > 256:
            raise ValueError('制造文件清单过长')
        names = {board.casefold()}
        for name, value in files.items():
            _attachment(project,name,value)
            if name.casefold() in names:
                raise ValueError('制造清单附件重复 '+name)
            names.add(name.casefold())
            artifacts[name] = value
        evidence['checked_files'] = len(files)
        if 'verification_sha256' in data:
            evidence['pin_check'] = _fabrication_check(project, data, artifacts)
    return evidence, artifacts


def _fabrication_check(project, manifest, artifacts):
    """An explicitly requested cross-check must cover the files under review."""
    from hashlib import sha256
    from reda.checks.engineering import fabrication
    from reda.understanding.fab_io import read_file
    name = 'checks/fabrication.json'
    raw = read_file(project/name,65536)
    digest = sha256(raw).hexdigest()
    if digest!=manifest['verification_sha256'] or _digest(project,name)!=digest:
        raise ValueError('制造检查配置已变化')
    spec = mapping(parse_json(raw),'制造检查')
    if any(spec.get(k)!=manifest[k] for k in ('board_file','pcb_sha256')):
        raise ValueError('制造检查与清单的 PCB 不一致')
    intent = 'engineering-intent.json'
    if not spec.get('intent_sha256') or _digest(project,intent)!=spec['intent_sha256']:
        raise ValueError('缺少同版独立接线意图')
    for key in ('gerber','bom','pnp'):
        if not isinstance(spec.get(key),str) or spec[key] not in manifest['files']:
            raise ValueError('制造检查资料未登记在同版清单 '+key)
    details = list(fabrication(project,spec))
    for item in details:
        if not item['ok']:
            raise ValueError('制造交叉核验未通过 '+item['name']+' '+str(item['issues'][:1]))
        if item['kind']!='native' and manifest['files'][spec[item['kind']]]!=item['sha256']:
            raise ValueError('核对期间制造资料变化')
    artifacts.update({name:digest,intent:spec['intent_sha256']})
    return details[-1]['checks']['pins']

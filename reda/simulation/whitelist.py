"""Whitelist validation for SPICE netlists and model libraries."""
import hashlib
import re

from reda.integrations.ngspice import SimulationError

MAX_LINES = 5000
MAX_ELEMENTS = 1000
MAX_LINE = 2000
MAX_MODEL_BYTES = 2_000_000

ALLOWED_DOT = frozenset({
    '.model', '.subckt', '.ends', '.param', '.tran', '.ac', '.dc', '.op', '.noise', '.four',
    '.temp', '.ic', '.nodeset', '.options', '.meas', '.measure', '.end', '.title', '.global',
    '.func', '.save',
})
ELEMENT_LETTERS = frozenset('RCLDQMXV IEFGHBJK'.replace(' ', ''))
FORBIDDEN = re.compile(
    r'^\s*\.(control|endc|include|inc|lib|osdi|codemodel|csparam|sources|system)\b|'
    r'\b(shell|system|exec|write|wrdata|rusage)\b', re.I | re.M)
IDENTIFIER = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
NODE = re.compile(r'^[A-Za-z0-9_+.]+$')


def _clean_lines(text):
    if isinstance(text, bytes):
        if len(text) > 8_000_000:
            raise SimulationError('网表过大')
        text = text.decode('utf-8', 'replace')
    if not isinstance(text, str):
        raise SimulationError('网表必须是文本')
    raw = text.splitlines()
    if len(raw) > MAX_LINES:
        raise SimulationError(f'网表超过 {MAX_LINES} 行')
    for number, line in enumerate(raw, 1):
        if len(line) > MAX_LINE:
            raise SimulationError(f'第 {number} 行过长')
        if '\\' in line:
            raise SimulationError(f'第 {number} 行包含不允许的路径分隔符')
        stripped = line.split(';', 1)[0].strip()
        if not stripped or stripped.startswith('*'):
            continue
        if FORBIDDEN.search(stripped):
            raise SimulationError(f'第 {number} 行包含不允许的指令或路径引用')
        for token in stripped.split():
            if token.startswith(('/', '~')) or '..' in token.split('/'):
                raise SimulationError(f'第 {number} 行包含外部路径')
            if re.match(r'^[A-Za-z]:\\', token):
                raise SimulationError(f'第 {number} 行包含外部路径')
        yield number, stripped


def validate(text, *, max_elements=MAX_ELEMENTS):
    """Validate a plain SPICE netlist; returns summary without the first title line."""
    raw_first = ''
    if isinstance(text, str):
        raw_first = next((line.strip() for line in text.splitlines() if line.strip()), '')
    lines = list(_clean_lines(text))
    if not lines:
        raise SimulationError('网表为空')
    first = lines[0][1]
    start = 1 if (raw_first and not raw_first.startswith(('*', '.')) and not first.startswith('.')) else 0
    elements = models = 0
    model_names, subckts, stack = [], [], []
    for number, line in lines[start:]:
        tokens = line.split()
        head = tokens[0]
        if head.startswith('.'):
            command = head.lower()
            if command not in ALLOWED_DOT:
                raise SimulationError(f'第 {number} 行包含不允许的指令 {head}')
            if command == '.subckt':
                if len(tokens) < 3:
                    raise SimulationError(f'第 {number} 行 .subckt 格式无效')
                stack.append(tokens[1])
                subckts.append(tokens[1])
            elif command == '.ends':
                if not stack:
                    raise SimulationError(f'第 {number} 行 .ends 没有对应 .subckt')
                stack.pop()
            elif command == '.model':
                if len(tokens) < 3:
                    raise SimulationError(f'第 {number} 行 .model 格式无效')
                model_names.append(tokens[1])
            elif command == '.end':
                if stack:
                    raise SimulationError(f'第 {number} 行 .subckt 未闭合')
                break
            continue
        if len(tokens) < 3:
            raise SimulationError(f'第 {number} 行元件格式无效')
        letter = head[0].upper()
        if letter not in ELEMENT_LETTERS:
            raise SimulationError(f'第 {number} 行不支持元件类型 {head[0]}')
        if not re.match(r'^[A-Za-z][A-Za-z0-9_]*$', head):
            raise SimulationError(f'第 {number} 行元件名无效')
        for node in tokens[1:3]:
            if node.startswith('.'):
                raise SimulationError(f'第 {number} 行节点无效')
        if letter in 'RCLVI' and len(tokens) < 4:
            raise SimulationError(f'第 {number} 行缺少元件值')
        if letter in 'RCL' and not _number(tokens[3]):
            raise SimulationError(f'第 {number} 行元件值无效')
        elements += 1
        if elements > max_elements:
            raise SimulationError(f'网表超过 {max_elements} 个元件')
    if stack:
        raise SimulationError('网表存在未闭合的 .subckt')
    if elements == 0:
        raise SimulationError('网表没有元件')
    return dict(lines=len(lines), elements=elements, models=model_names, subckts=subckts)


SUFFIX = {'f': 1e-15, 'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'm': 1e-3, 'k': 1e3,
          'g': 1e9, 't': 1e12}
NUMBER = re.compile(r'^([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)([a-zA-Z]*)$')


def _number(token):
    match = NUMBER.fullmatch(token)
    if not match:
        return False
    try:
        value = float(match.group(1))
    except ValueError:
        return False
    suffix = match.group(2).lower()
    if suffix:
        if suffix.startswith('meg'):
            value *= 1e6
        elif suffix[0] in SUFFIX:
            value *= SUFFIX[suffix[0]]
        else:
            return False
    return value == value and abs(value) != float('inf')


def validate_model(text, *, name=None, pins=None, max_bytes=MAX_MODEL_BYTES):
    """Validate a plain model library (no scripts or external references)."""
    data = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    if not data or len(data) > max_bytes:
        raise SimulationError('模型文件为空或过大')
    clean = data.decode('utf-8', 'replace')
    if FORBIDDEN.search(clean):
        raise SimulationError('模型含脚本、外部引用或系统指令，拒绝使用')
    subckt = None
    if name:
        match = re.search(rf'^\s*\.subckt\s+{re.escape(name)}\s+([^\r\n]*)', clean, re.I | re.M)
        model = re.search(rf'^\s*\.model\s+{re.escape(name)}\b', clean, re.I | re.M)
        if not match and not model:
            raise SimulationError(f'模型缺少 {name} 子电路或模型定义')
        if match:
            subckt = match.group(1).split('PARAMS')[0].split()
            if pins is not None and subckt != list(pins):
                raise SimulationError('模型引脚顺序与预期不一致')
    else:
        match = re.search(r'^\s*\.subckt\s+(\S+)\s+([^\r\n]*)', clean, re.I | re.M)
        if match:
            name = match.group(1)
            subckt = match.group(2).split('PARAMS')[0].split()
    return dict(name=name, subckt=subckt, pins=subckt, sha256=hashlib.sha256(data).hexdigest(),
                bytes=len(data))


def read_text(path):
    return path.read_bytes()

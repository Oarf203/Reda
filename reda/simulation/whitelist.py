"""Whitelist validation for SPICE netlists and model libraries."""
import math
import re

from reda.core.digest import sha
from reda.integrations.ngspice import SimulationError, require, reject_if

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
        reject_if(len(text) > 8_000_000, '网表过大')
        text = text.decode('utf-8', 'replace')
    require(isinstance(text, str), '网表必须是文本')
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
    require(lines, '网表为空')
    first = lines[0][1]
    start = 1 if (raw_first and not raw_first.startswith(('*', '.')) and not first.startswith('.')) else 0
    elements = 0
    model_names, subckts, stack = [], [], []
    for number, line in lines[start:]:
        tokens = line.split()
        head = tokens[0]
        if head.startswith('.'):
            command = head.lower()
            require(command in ALLOWED_DOT, f'第 {number} 行包含不允许的指令 {head}')
            if command in ('.subckt','.model'):
                require(len(tokens)>=3, f'第 {number} 行 {command} 格式无效')
                if command=='.subckt':
                    stack.append(tokens[1])
                    subckts.append(tokens[1])
                else:
                    model_names.append(tokens[1])
            elif command=='.ends':
                require(stack, f'第 {number} 行 .ends 没有对应 .subckt')
                stack.pop()
            elif command=='.end':
                require(not stack, f'第 {number} 行 .subckt 未闭合')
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
    reject_if(stack, '网表存在未闭合的 .subckt')
    reject_if(elements == 0, '网表没有元件')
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
    factor = 1e6 if suffix.startswith('meg') else SUFFIX.get(suffix[:1])
    return math.isfinite(value) if not suffix else factor is not None and math.isfinite(value*factor)


def validate_model(text, *, name=None, pins=None, max_bytes=MAX_MODEL_BYTES):
    """Validate a plain model library (no scripts or external references)."""
    data = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    reject_if(not data or len(data) > max_bytes, '模型文件为空或过大')
    clean = data.decode('utf-8', 'replace')
    reject_if(FORBIDDEN.search(clean), '模型含脚本、外部引用或系统指令，拒绝使用')
    requested = name
    token = re.escape(name) if name else r'\S+'
    match = re.search(rf'^\s*\.subckt\s+({token})\s+([^\r\n]*)',clean,re.I|re.M)
    subckt = None
    if match:
        name = name or match[1]
        subckt = match[2].split('PARAMS')[0].split()
        if requested and pins is not None:
            require(subckt==list(pins),'模型引脚顺序与预期不一致')
    elif name and not re.search(rf'^\s*\.model\s+{token}\b',clean,re.I|re.M):
        raise SimulationError(f'模型缺少 {name} 子电路或模型定义')
    return dict(name=name, subckt=subckt, pins=subckt, sha256=sha(data),
                bytes=len(data))


def read_text(path):
    return path.read_bytes()

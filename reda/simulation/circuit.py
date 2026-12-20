"""Build controlled SPICE input from structured circuit descriptions or project design data."""
import hashlib
import json
import math
import re
from pathlib import Path

from reda.core.jsonio import load_json
from reda.integrations.ngspice import SimulationError
from . import models, whitelist as netlist

NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
NODE = re.compile(r'^[A-Za-z0-9_+.]+$')
TWO_TERMINAL = {'R', 'C', 'L', 'V', 'I'}
WAVEFORMS = ('sine', 'pulse', 'pwl')


def _node(value):
    if not isinstance(value, str) or not NODE.fullmatch(value) or value.startswith('.'):
        raise SimulationError('节点名称无效')
    return value


def _finite(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SimulationError(f'{name} 必须是有限数')
    if positive and value <= 0:
        raise SimulationError(f'{name} 必须大于 0')
    return float(value)


def _waveform(value, name):
    kind = value.get('kind')
    if kind not in WAVEFORMS:
        raise SimulationError(f'{name} 波形类型仅支持 sine、pulse、pwl')
    if kind == 'sine':
        offset = _finite(value.get('offset', 0), 'offset')
        amplitude = _finite(value.get('amplitude'), 'amplitude')
        freq = _finite(value.get('freq'), 'freq', positive=True)
        return f'SIN({offset:.12g} {amplitude:.12g} {freq:.12g})'
    if kind == 'pulse':
        nums = [_finite(value.get(k, 0 if k == 'delay' else value.get('v2', 0)), k)
                for k in ('v1', 'v2', 'delay', 'rise', 'fall', 'width', 'period')]
        if nums[3] <= 0 or nums[4] <= 0:
            raise SimulationError('pulse 的上升和下降时间必须大于 0')
        return 'PULSE(' + ' '.join(f'{n:.12g}' for n in nums) + ')'
    points = value.get('points')
    if not isinstance(points, list) or not 2 <= len(points) <= 1000:
        raise SimulationError('pwl 需要 2–1000 个点')
    flat = []
    last = None
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise SimulationError('pwl 点格式无效')
        t = _finite(point[0], 'pwl time')
        v = _finite(point[1], 'pwl value')
        if last is not None and t <= last:
            raise SimulationError('pwl 时间必须递增')
        last = t
        flat.extend((t, v))
    return 'PWL(' + ' '.join(f'{n:.12g}' for n in flat) + ')'


def _element(item, index):
    if not isinstance(item, dict):
        raise SimulationError(f'第 {index} 个元件格式无效')
    name = item.get('name')
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise SimulationError(f'第 {index} 个元件名称无效')
    kind = str(item.get('type', '')).upper()
    if len(kind) != 1 or kind not in 'RCLDQMXVIEFGH':
        raise SimulationError(f'{name} 元件类型无效')
    if name[0].upper() != kind:
        raise SimulationError(f'{name} 名称前缀与类型不一致')
    nodes = item.get('nodes')
    if not isinstance(nodes, list):
        raise SimulationError(f'{name} 缺少节点列表')
    nodes = [_node(node) for node in nodes]
    model = item.get('model')
    if model is not None and (not isinstance(model, str) or not NAME.fullmatch(model)):
        raise SimulationError(f'{name} 模型名称无效')
    if kind in TWO_TERMINAL:
        if len(nodes) != 2:
            raise SimulationError(f'{name} 需要 2 个节点')
        value = item.get('value')
        if isinstance(value, dict):
            if kind not in 'VI':
                raise SimulationError(f'{name} 仅电压源和电流源支持波形')
            text = _waveform(value, name)
        elif kind in 'RCL':
            text = f'{_finite(value, name, positive=True):.12g}'
        else:
            text = f'{_finite(value, name):.12g}'
        return f'{name} {nodes[0]} {nodes[1]} {text}'
    if kind == 'D':
        if len(nodes) != 2 or not model:
            raise SimulationError(f'{name} 二极管需要 2 个节点和模型')
        return f'{name} {nodes[0]} {nodes[1]} {model}'
    if kind == 'Q':
        if len(nodes) != 3 or not model:
            raise SimulationError(f'{name} 三极管需要 3 个节点和模型')
        return f'{name} {nodes[0]} {nodes[1]} {nodes[2]} {model}'
    if kind == 'M':
        if len(nodes) != 4 or not model:
            raise SimulationError(f'{name} MOSFET 需要 4 个节点和模型')
        return f'{name} {nodes[0]} {nodes[1]} {nodes[2]} {nodes[3]} {model}'
    if kind == 'X':
        if len(nodes) < 2 or not model:
            raise SimulationError(f'{name} 子电路需要至少 2 个节点和模型')
        return f'{name} ' + ' '.join(nodes) + f' {model}'
    if kind in 'EG':
        if len(nodes) != 4:
            raise SimulationError(f'{name} 受控源需要 4 个节点')
        gain = _finite(item.get('value'), name)
        return f'{name} ' + ' '.join(nodes) + f' {gain:.12g}'
    if kind in 'FH':
        if len(nodes) != 2:
            raise SimulationError(f'{name} 受控源需要 2 个节点')
        control = item.get('control')
        if not isinstance(control, str) or not re.match(r'^[VI][A-Za-z0-9_]*$', control):
            raise SimulationError(f'{name} 控制源名称无效')
        gain = _finite(item.get('value'), name)
        return f'{name} {nodes[0]} {nodes[1]} {control} {gain:.12g}'
    raise SimulationError(f'{name} 元件类型无效')


def generate(circuit):
    if not isinstance(circuit, dict):
        raise SimulationError('电路描述必须是对象')
    elements = circuit.get('elements')
    if not isinstance(elements, list) or not 1 <= len(elements) <= netlist.MAX_ELEMENTS:
        raise SimulationError('电路需要 1 到 ' + str(netlist.MAX_ELEMENTS) + ' 个元件')
    title = str(circuit.get('title') or 'Reda simulation').replace('\r', ' ').replace('\n', ' ')[:120]
    lines = [title or 'Reda simulation']
    for index, item in enumerate(elements, 1):
        lines.append(_element(item, index))
    return '\n'.join(lines) + '\n'


def _resolve_models(project, request):
    result, texts, inputs, warnings = [], {}, {}, []
    refs = request.get('models', [])
    if refs is None:
        refs = []
    if not isinstance(refs, list):
        raise SimulationError('models 必须是引用列表')
    for ref in refs:
        resolved = models.resolve(project, ref)
        if resolved['name'] in texts:
            continue
        texts[resolved['name']] = resolved['text']
        result.append(dict(name=resolved['name'], sha256=resolved['sha256'], source=resolved['source'],
                           pins=resolved.get('pins', [])))
        if resolved['source'] not in ('inline',) and not resolved['source'].startswith('sim-models/'):
            inputs[resolved['source']] = resolved['sha256']
    return texts, result, inputs, warnings


def _from_design(project, request):
    path = project/'design.json'
    if not path.is_file():
        raise SimulationError('项目缺少 design.json')
    design = load_json(path)
    parts = design.get('parts') if isinstance(design, dict) else None
    if not isinstance(parts, dict) or not parts:
        raise SimulationError('design.json 没有可仿真的器件')
    elements, missing = [], []
    for ref, part in sorted(parts.items()):
        if not isinstance(part, dict):
            continue
        mapping = part.get('spice')
        model = mapping.get('model') if isinstance(mapping, dict) else (mapping or part.get('model'))
        if not model:
            missing.append(ref)
            continue
        nets = part.get('nets') or {}
        pins = part.get('pins') or {}
        order = sorted(nets, key=lambda pin: (str(pins.get(pin, pin))))
        nodes = [nets[pin] for pin in order if nets.get(pin)]
        if len(nodes) < 2:
            missing.append(ref)
            continue
        elements.append(dict(name='X' + ref.replace('-', '_'), type='X', nodes=nodes, model=model))
    if missing:
        raise SimulationError('设计器件缺少 SPICE 模型映射：' + '、'.join(missing[:20]))
    data = path.read_bytes()
    inputs = {'design.json': hashlib.sha256(data).hexdigest()}
    return dict(title=request.get('title') or 'Reda design simulation', elements=elements), inputs


def build(project, request):
    """Return validated netlist body, resolved models and input fingerprints."""
    project = Path(project)
    if not isinstance(request, dict):
        raise SimulationError('仿真请求必须是对象')
    inputs = {}
    if 'netlist' in request:
        body = request['netlist']
        if not isinstance(body, str):
            raise SimulationError('netlist 必须是文本')
        if not body.lstrip().splitlines() or not body.lstrip().startswith('*'):
            body = '* Reda simulation\n' + body
        netlist.validate(body)
        circuit = None
    elif 'design' in request or request.get('source') == 'design.json':
        circuit, design_inputs = _from_design(project, request)
        inputs.update(design_inputs)
        body = generate(circuit)
    else:
        circuit = request.get('circuit', request)
        body = generate(circuit)
    texts, model_list, model_inputs, warnings = _resolve_models(project, request)
    inputs.update(model_inputs)
    if texts:
        body = body.rstrip() + '\n' + '\n'.join(text.rstrip() + '\n' for text in texts.values())
    netlist.validate(body)
    return dict(netlist=body, models=model_list, model_texts=texts, inputs=inputs, warnings=warnings)

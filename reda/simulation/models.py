"""Controlled SPICE model library stored in the user configuration directory."""
import hashlib
import json
import re
import time
from pathlib import Path

from reda.core.config import settings_path
from reda.core.jsonio import load_json, store
from reda.core.locks import exclusive
from reda.integrations.ngspice import SimulationError
from . import whitelist as netlist


def root():
    return settings_path().with_name('sim-models')


def _index_path():
    return root()/'index.json'


def _load():
    path = _index_path()
    if not path.exists():
        return {}
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def list_models():
    return [dict(meta, name=name) for name, meta in sorted(_load().items())]


def _model_name(name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}', name):
        raise SimulationError('模型名称无效')
    return name


def import_model(*, name=None, text=None, path=None, subckt=None, pins=None,
                 source='', license='', source_url=''):
    if text is None:
        if not path:
            raise SimulationError('需要模型文件路径或内容')
        file = Path(path).resolve(strict=True)
        if not file.is_file():
            raise SimulationError('模型文件不存在')
        data = file.read_bytes()
        source = source or file.name
    else:
        data = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    info = netlist.validate_model(data, name=subckt or name, pins=pins)
    model_name = subckt or info['name'] or name
    if not model_name or not isinstance(model_name, str):
        raise SimulationError('无法确定模型名称')
    filename = _model_name(model_name) + '.lib'
    folder = root()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder/filename
    with exclusive(_index_path().with_suffix('.lock')):
        target.write_bytes(data)
        index = _load()
        index[model_name] = dict(file=filename, sha256=info['sha256'], subckt=model_name,
                                 pins=info['pins'] or [], license=str(license or ''),
                                 source=str(source or ''), source_url=str(source_url or ''),
                                 at=int(time.time()))
        store(_index_path(), index)
    return dict(index[model_name], name=model_name)


def remove_model(name):
    if not isinstance(name, str) or not name:
        raise SimulationError('缺少模型名称')
    index = _load()
    if name not in index:
        raise SimulationError('未找到该模型')
    with exclusive(_index_path().with_suffix('.lock')):
        path = root()/index[name]['file']
        if path.is_file():
            path.unlink()
        index = _load()
        index.pop(name, None)
        store(_index_path(), index)
    return dict(name=name, deleted=True)


def resolve(project, ref):
    """Resolve a model reference from project models/ or the configured model library."""
    if isinstance(ref, dict):
        name = ref.get('name') or ref.get('subckt')
        library = ref.get('library')
        inline = ref.get('text')
        if inline is not None:
            info = netlist.validate_model(inline, name=name)
            return dict(name=_model_name(name or info['name']), text=inline, sha256=info['sha256'],
                        source='inline', pins=info['pins'] or [])
    else:
        name, library, inline = ref, None, None
    if not isinstance(name, str) or not name:
        raise SimulationError('模型引用缺少名称')
    _model_name(name)
    if library:
        candidate = (Path(project)/'models'/Path(library).name)
        if candidate.is_file() and candidate.resolve().is_relative_to((Path(project)/'models').resolve()):
            data = candidate.read_bytes()
            info = netlist.validate_model(data, name=name)
            return dict(name=name, text=data.decode('utf-8', 'replace'), sha256=info['sha256'],
                        source=candidate.relative_to(Path(project)).as_posix(), pins=info['pins'] or [])
        raise SimulationError('模型文件必须位于项目 models/ 目录内')
    project_file = Path(project)/'models'/(name + '.lib')
    if project_file.is_file():
        data = project_file.read_bytes()
        info = netlist.validate_model(data, name=name)
        return dict(name=name, text=data.decode('utf-8', 'replace'), sha256=info['sha256'],
                    source=project_file.relative_to(Path(project)).as_posix(), pins=info['pins'] or [])
    index = _load()
    if name not in index:
        raise SimulationError('缺少模型：' + name)
    meta = index[name]
    path = root()/meta['file']
    if not path.is_file():
        raise SimulationError('模型文件缺失：' + name)
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != meta['sha256']:
        raise SimulationError('模型文件摘要变化：' + name)
    info = netlist.validate_model(data, name=name)
    return dict(name=name, text=data.decode('utf-8', 'replace'), sha256=digest,
                source='sim-models/' + meta['file'], pins=info['pins'] or [])

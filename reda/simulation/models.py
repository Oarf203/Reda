"""Controlled SPICE model library stored in the user configuration directory."""
import re
import time
from pathlib import Path

from reda.core.config import settings_path
from reda.core.digest import sha
from reda.core.jsonio import edit, optional_settings
from reda.integrations.ngspice import SimulationError, require, reject_if
from . import whitelist as netlist


def root():
    return settings_path().with_name('sim-models')


def _index_path():
    return root()/'index.json'


def _load():
    return optional_settings(_index_path())


def list_models():
    return [dict(meta, name=name) for name, meta in sorted(_load().items())]


def _model_name(name):
    reject_if(not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}', name), '模型名称无效')
    return name


def import_model(*, name=None, text=None, path=None, subckt=None, pins=None,
                 source='', license='', source_url=''):
    if text is None:
        require(path, '需要模型文件路径或内容')
        file = Path(path).resolve(strict=True)
        require(file.is_file(), '模型文件不存在')
        data = file.read_bytes()
        source = source or file.name
    else:
        data = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    info = netlist.validate_model(data, name=subckt or name, pins=pins)
    model_name = subckt or info['name'] or name
    reject_if(not model_name or not isinstance(model_name, str), '无法确定模型名称')
    filename = _model_name(model_name) + '.lib'
    with edit(_index_path(),load=_load) as index:
        (root()/filename).write_bytes(data)
        index[model_name] = dict(file=filename, sha256=info['sha256'], subckt=model_name,
                                 pins=info['pins'] or [], license=str(license or ''),
                                 source=str(source or ''), source_url=str(source_url or ''),
                                 at=int(time.time()))
    return dict(index[model_name], name=model_name)


def remove_model(name):
    reject_if(not isinstance(name, str) or not name, '缺少模型名称')
    with edit(_index_path(),load=_load) as index:
        reject_if(name not in index, '未找到该模型')
        path = root()/index.pop(name)['file']
        if path.is_file():
            path.unlink()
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
    reject_if(not isinstance(name, str) or not name, '模型引用缺少名称')
    _model_name(name)
    project = Path(project)
    folder = project/'models'
    path = folder/(Path(library).name if library else name+'.lib')
    if library:
        require(path.is_file() and path.resolve().is_relative_to(folder.resolve()),'模型文件必须位于项目 models/ 目录内')
    if library or path.is_file():
        data = path.read_bytes()
        source = path.relative_to(project).as_posix()
    else:
        index = _load()
        require(name in index, '缺少模型：'+name)
        meta = index[name]
        path = root()/meta['file']
        require(path.is_file(), '模型文件缺失：'+name)
        data = path.read_bytes()
        require(sha(data)==meta['sha256'], '模型文件摘要变化：'+name)
        source = 'sim-models/'+meta['file']
    info = netlist.validate_model(data,name=name)
    return dict(name=name, text=data.decode('utf-8', 'replace'), sha256=info['sha256'],
                source=source, pins=info['pins'] or [])

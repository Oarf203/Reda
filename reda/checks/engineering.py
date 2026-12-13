"""Read-only engineering checks, indexed by permanent stage key."""
import hashlib
import json
import math
import sqlite3
import zipfile
from pathlib import Path

from reda.core.jsonio import load_json
from reda.pipeline import shared


def number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError('expected finite number')
    return value


def rows(value):
    if not isinstance(value, list) or not value:
        raise ValueError('expected nonempty list')
    return value


def name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('expected nonempty label')
    return value.strip()


def voltage(project, data):
    def interval(pair):
        low, high = map(number, rows(pair))
        if low > high:
            raise ValueError('inverted voltage range')
        return low, high
    low, high = interval(data['supply_v'])
    for item in rows(data['parts']):
        minimum, maximum = interval(item['operating_v'])
        yield dict(ref=name(item['ref']), operating_v=[minimum,maximum], supply_v=[low,high],
                   ok=minimum <= low and high <= maximum)


def power(project, data):
    for rail in rows(data['rails']):
        volts, capacity = number(rail['volts']), number(rail['capacity_ma'])
        loads = list(map(number, rows(rail['loads_ma'])))
        if min(volts,capacity) <= 0 or min(loads) < 0:
            raise ValueError('invalid power budget')
        total = number(math.fsum(loads))
        yield dict(rail=name(rail['name']), total_ma=total, watts=number(total*volts/1000),
                   limit_ma=capacity*0.8, ok=total<=capacity*0.8)


def footprint(project, data):
    for part in rows(data['parts']):
        pins = set(map(name,rows(part['pins'])))
        pads = set(map(name,rows(part['pads'])))
        expected, actual = name(part['expected']), name(part['actual'])
        yield dict(ref=name(part['ref']), expected=expected, actual=actual,
                   missing=sorted(pins-pads), extra=sorted(pads-pins), ok=pins==pads and expected==actual)


def placement(project, data):
    for pair in rows(data['pairs']):
        x,y = map(number,rows(pair['pin_mm']))
        a,b = map(number,rows(pair['capacitor_mm']))
        distance = number(math.hypot(x-a,y-b))
        limit = number(pair['limit_mm'])
        if limit <= 0: raise ValueError('invalid distance limit')
        yield dict(ref=name(pair['ref']),distance_mm=distance,limit_mm=limit,ok=distance<=limit)


def local(project, relative):
    path = (project/name(relative)).resolve()
    if not path.is_relative_to(project) or not path.is_file():
        raise ValueError('missing project file: '+relative)
    return path


def fabrication(project, data):
    files = {kind:local(project,data[kind]) for kind in ('gerber','bom','pnp')}
    if len(set(files.values())) != 3: raise ValueError('expected three distinct files')
    for kind,path in files.items():
        size = path.stat().st_size
        ok = size > 0
        if kind=='gerber':
            ok = False
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as archive:
                    ok = any(i.file_size and i.filename.lower().endswith(('.gbr','.gtl','.gbl','.ger')) for i in archive.infolist())
        yield dict(kind=kind, bytes=size, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), ok=ok)


REGISTRY = {'P2':voltage,'P3':power,'P5':footprint,'P6':placement,'P10':fabrication}


def input_versions(project, stage):
    versions, pending = shared.inputs(project, stage)
    if pending:
        raise ValueError('共享输入待复核，请更新引用并复核：' + '、'.join(pending))
    return versions


def inputs_current(project, stage, cached):
    try:
        return cached.get('input_versions') == input_versions(project, stage)
    except (ValueError, KeyError, sqlite3.Error):
        return False


def verify_part_limits(project, stage, versions, details):
    limits = {item['ref'].casefold(): item['operating_v'] for item in details}
    if len(limits) != len(details):
        raise ValueError('供电检查存在重复位号')
    for record in shared.operate(project, stage)['records']:
        key = record['key']
        if key not in versions:
            continue
        try:
            part = json.loads(record['value'])
        except json.JSONDecodeError:
            part = None
        if not isinstance(part, dict) or 'operating_v' not in part:
            if key.casefold() in limits and versions[key] > 1:
                raise ValueError(f'{key} 换料后缺少可核对的工作电压范围')
            continue
        ref = name(part.get('ref', key))
        rated = list(map(number, rows(part['operating_v'])))
        if limits.get(ref.casefold()) != rated:
            raise ValueError(f'{ref} 与共享记录 {key} v{versions[key]} 不符，请更新 checks/voltage.json')


def check(project, stage):
    fn = REGISTRY[stage]
    relative = f'checks/{fn.__name__}.json'
    project = Path(project).resolve()
    result = dict(check=fn.__name__, source=relative)
    try:
        versions = input_versions(project, stage)
        path = local(project,relative)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        details = list(fn(project,load_json(path)))
        if fn is voltage and versions:
            verify_part_limits(project, stage, versions, details)
        if digest != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError('input changed during check')
        if versions != input_versions(project, stage):
            raise ValueError('检查期间共享输入已变化，请重新检查')
        return dict(result,status='pass' if all(d['ok'] for d in details) else 'fail',
                    sha256=digest,details=details,input_versions=versions)
    except (OSError,ValueError,KeyError,TypeError,OverflowError,zipfile.BadZipFile,sqlite3.Error) as exc:
        return dict(result,status='unverified',error=str(exc))

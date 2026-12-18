"""Read placements and physical pad assignments from folder-format PCB documents."""
import json
import math
from pathlib import Path

from reda.core.jsonio import load_json


def _deleted(stream):
    # A later tombstone invalidates earlier versions only within its document.
    removed = {}
    document = 0
    for number, line in enumerate(stream, 1):
        if 'DOCHEAD' not in line and not line.rstrip().endswith('||'):
            continue
        try:
            header = json.loads(line.split('||', 1)[0])
            kind = header['type']
            if kind == 'DOCHEAD':
                document = number
            elif (kind in ('LINE','VIA','POLY','ATTR','PAD_NET','COMPONENT','NET','RULE_SELECTOR')
                  and header.get('id') and line.split('||',1)[1].strip() in ('','|')):
                removed[document, kind, header['id']] = number
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # The main parser reports malformed records with line numbers.
    stream.seek(0)
    return removed


def read_pcb(path, *, collect=None):
    placements, refs, pads = {}, {}, []
    pcb = False
    boards = 0
    with path.open(encoding='utf-8-sig') as stream:
        removed, document = _deleted(stream), 0
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                raw_header, raw_body = line.strip().split('||', 1)
                raw_body=raw_body.removesuffix('|')
                header = json.loads(raw_header)
                kind = header['type']
                if kind == 'DOCHEAD':
                    document = number
                elif number <= removed.get((document, kind, header.get('id')), 0):
                    continue
                body = json.loads(raw_body)
                if collect is not None:
                    collect(header, body, number)
                if kind == 'DOCHEAD':
                    pcb = body['docType'] == 'PCB'
                    boards += int(pcb)
                elif pcb and kind == 'COMPONENT':
                    key = header['id']
                    if key in placements:
                        raise ValueError('duplicate component ID')
                    placement = {axis: body[axis] for axis in ('x', 'y', 'angle', 'layerId')}
                    if not all(type(v) in (int, float) and math.isfinite(v) for v in placement.values()):
                        raise ValueError('invalid component coordinate or layer')
                    placements[key] = placement
                elif pcb and kind == 'ATTR' and body['key'] == 'Designator':
                    key = body['parentId']
                    if key in refs or not isinstance(body['value'], str) or not body['value']:
                        raise ValueError('invalid designator attribute')
                    refs[key] = body['value']
                elif pcb and kind == 'PAD_NET':
                    tag, parent, pin, pad = json.loads(header['id'])
                    if tag != kind or not isinstance(body['padNet'], str):
                        raise ValueError('invalid pad assignment')
                    pads.append((parent, pin, pad, body['padNet']))
            except (TypeError, KeyError, ValueError) as error:
                raise ValueError(f'{path.name}:{number}: {error}') from error
    if boards != 1 or placements.keys() != refs.keys() or len(set(refs.values())) != len(refs):
        raise ValueError(f'{path.name}: inconsistent board or designators')
    components = {refs[key]: point for key, point in placements.items()}
    assignments = []
    for parent, pin, pad, net in pads:
        if parent not in refs:
            raise ValueError(f'{path.name}: pad references missing component {parent}')
        assignments.append({'ref': refs[parent], 'pin': pin, 'pad': pad, 'net': net})
    return {'file': path.name, 'components': components, 'pads': assignments,
            'nets': sorted({item['net'] for item in assignments if item['net']})}


def inspect_project(project):
    path = Path(project)
    manifest = load_json(path)
    if not isinstance(manifest, dict) or manifest.get('format') != 'folder':
        raise ValueError('expected folder-format .eprj3 manifest')
    files = sorted((path.parent / 'pcb').glob('*.epcb2'))
    if not files:
        raise ValueError('no pcb/*.epcb2 board documents')
    return {'project': manifest.get('name'), 'boards': [read_pcb(file) for file in files]}

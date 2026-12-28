"""Build the offline locator from frozen PCB coordinates, BOM and the source page index."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parents[1]))
from reda.understanding.native import read

TARGET = ROOT/'docs/board-data.js'
BOARD = 'board/pcb/PCB1.epcb2'


def load(name):
    return json.loads((ROOT/name).read_bytes())


def build():
    raw = ROOT/BOARD
    digest = sha256(raw.read_bytes()).hexdigest()
    if digest != load('fab-manifest.json')['pcb_sha256']:
        raise ValueError('Not the reviewed board')
    source = load('native-schematic.json')['name']
    drawing = load(f'engineering/{source}/report.json')
    page = {ref:i for i,rows in enumerate(drawing['pages'],1) for ref in rows}
    pages = {'Host':'主控与交互','Power':'供电','Radio':'调频接收','Output':'线路输出','DAC':'音频 DAC'}
    group = {ref:pages[key] for key,m in load('design.json')['modules'].items() for ref in m['parts']}
    with (ROOT/'fab/BOM.csv').open(encoding='utf-8-sig',newline='') as f:
        codes = {ref:r['Supplier Part'] for r in csv.DictReader(f) for ref in r['Designator'].split(',')}
    pcb = read(raw)
    parts = {}
    for p in pcb['parts']:
        key = p['ref']
        code = codes[key]
        pins = drawing['devices'][code]['pins']
        pads = sorted((int(a['pin']),a['net'],round(a['x'],4),round(a['y'],4),a['layer'],pins[a['pin']])
                      for a in pcb['pins'] if a['ref']==key)
        parts[key] = dict(name=p['mpn'],value=p['value'],code=code,footprint=p['footprint'],
                          x=round(p['x'],4),y=round(p['y'],4),angle=p['rotation'],
                          page=page[key],group=group[key],pads=pads)
    tracks = [[t['net'],t['layer'],*(round(i,4) for i in [*t['a'],*t['b'],t['width']])]
              for t in pcb['tracks']]
    vias = [[v['net'],round(v['x'],4),round(v['y'],4)] for v in pcb['vias']]
    payload = dict(board=digest,parts=parts,tracks=tracks,vias=vias)
    if (len(parts),sum(len(p['pads']) for p in parts.values()),len(tracks),len(vias))!=(67,217,309,159):
        raise ValueError('Incomplete board index')
    return ('const BOARD = '+json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')+';\n').encode()


if __name__=='__main__':
    TARGET.write_bytes(build())

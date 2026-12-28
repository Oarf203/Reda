"""Compare time-aligned optical/audio events for one uninterrupted 600 s R1 trial.

No changes to the project, no auto-signoff. Input CSV formats are in verification/README.md.
"""
from argparse import ArgumentParser
from collections import Counter
import csv
from hashlib import sha256
from io import StringIO
import json
from math import isfinite
from pathlib import Path

SECONDS, FPS, FLASH = 600, 24, 6


def require(condition, explanation):
    if not condition:
        raise ValueError(explanation)


def read_rows(path, fields, limit):
    with path.open('rb') as data:
        raw = data.read(2_000_001)
    require(len(raw)<=2_000_000, f'{path.name} exceeds 2 MB')
    table = csv.reader(StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
    require(next(table, [])==fields, f'{path.name} needs these fields: {",".join(fields)}')
    rows = []
    for i, values in enumerate(table, 2):
        require(len(rows)<limit and len(values)==len(fields), f'{path.name} row {i}: unexpected row or columns')
        try:
            frame = int(values[0])
            times = [float(value) for value in values[1:]]
        except ValueError:
            raise ValueError(f'{path.name} row {i}: invalid number') from None
        require(0<=frame<FPS*SECONDS and all(isfinite(t) and 0<=t<1000*SECONDS for t in times),
                f'{path.name} row {i}: outside acquisition window')
        row = [frame,*times]
        require(not rows or all(a<b for a,b in zip(rows[-1],row)),f'{path.name} row {i}: reversed or repeated')
        rows.append(row)
    return rows,sha256(raw).hexdigest()


def compare(frames, edges, channels, uncertainty_ms):
    require(isfinite(uncertainty_ms) and uncertainty_ms>=0, 'Invalid measurement uncertainty')
    require(channels in ('left','right','both'), 'Expected left, right or both')
    names = ['left','right'] if channels=='both' else [channels]
    fields = ['frame','light_ms']+[name+'_ms' for name in names]
    pictures, frame_hash = read_rows(frames,['frame','camera_ms'],FPS*SECONDS)
    signals, edge_hash = read_rows(edges,fields,SECONDS)
    require(len(signals)==SECONDS, 'Need exactly 600 consecutive optical markers')
    observed = dict(pictures)
    per_second = Counter(int(t//1000) for t in observed.values())
    differences = {name:[] for name in names}
    for i,(frame,light,*audio) in enumerate(signals):
        require(frame==FPS*i+FLASH, f'Missing or misidentified marker {i}')
        require(frame in observed, f'Camera did not capture flash frame {frame}')
        require(abs(light-observed[frame])<=50, f'Camera and light disagree at frame {frame}')
        for name,value in zip(names,audio):
            differences[name].append(value-light)
    channels_report = {}
    for name,values in differences.items():
        peak = max(range(SECONDS),key=lambda i:abs(values[i]))
        deviation = abs(values[peak])
        channels_report[name] = dict(
            min_ms=min(values), max_ms=max(values), worst_frame=peak*FPS+FLASH,
            peak_abs_ms=deviation, first_to_last_drift_ms=values[-1]-values[0],
            comparison='within' if deviation+uncertainty_ms<=100 else
                       'outside' if deviation-uncertainty_ms>100 else 'uncertain')
    slowest = min(range(SECONDS),key=per_second.__getitem__)
    return dict(scope='Numerical comparison only. Inspect raw data, calibration and physical setup separately.',
                seconds=SECONDS,unique_pictures=len(pictures),average_fps=len(pictures)/SECONDS,
                mean_at_least_15=len(pictures)>=15*SECONDS,worst_second_index=slowest,
                worst_second_pictures=per_second[slowest],markers=len(signals),channels=channels_report,
                uncertainty_ms=uncertainty_ms,frame_table_sha256=frame_hash,edge_table_sha256=edge_hash,
                authorized=False)


if __name__=='__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('frames',type=Path)
    parser.add_argument('edges',type=Path)
    parser.add_argument('--channels',required=True,choices=['left','right','both'])
    parser.add_argument('--uncertainty-ms',required=True,type=float)
    opt = parser.parse_args()
    try:
        report = compare(opt.frames,opt.edges,opt.channels,opt.uncertainty_ms)
    except (OSError,ValueError,csv.Error) as error:
        parser.error(str(error))
    print(json.dumps(report,indent=2))

"""Offline integrity and cross-domain checks for the MP4-FM-R1 engineering snapshot.

Run from a Reda source checkout with python -B. No desktop, network or private
.pipeline state is used. This program does not grant approval or measure a board.
"""
from collections import Counter
import csv
from hashlib import sha256
import json
from math import dist
import re
import sys
from zipfile import ZipFile

import pypdfium2 as pdfium

from board_index import BOARD, ROOT, TARGET, build
from check_copper import current
import check_routes
from reda.checks import drc
from reda.core.digest import policy_digest
from reda.core.jsonio import load_json
from reda.pipeline import board_evidence
from reda.pipeline.evidence import sample_on_hold
from reda.understanding.native import read

LISTING = 'verification/files.sha256'
SCHEMATIC = 'G-9ba5b73babb742d9'
BASE = 'engineering/'+SCHEMATIC
REV = 'f812ed204a47679ff6df155b38e1baef8637039bdb1211325df3547054e976b0'
LONG_CLIP = 'media/MP4-FM-R1-10min.mp4'


def need(ok, description):
    if not ok:
        raise ValueError(description)


def local(name):
    p = ROOT/name
    need(p.resolve()==p and p.is_relative_to(ROOT) and '..' not in p.parts and p.is_file(),
         'Missing or redirected file '+name)
    return p


def digest(name):
    with local(name).open('rb') as f:
        return sha256_stream(f)


def sha256_stream(f):
    h = sha256()
    for chunk in iter(lambda:f.read(1024*1024),b''):
        h.update(chunk)
    return h.hexdigest()


def data(name):
    return load_json(local(name))


def table(name):
    with local(name).open(encoding='utf-8-sig',newline='') as src:
        return list(csv.DictReader(src,strict=True))


def inventory():
    files = {}
    for line in local(LISTING).read_text('utf8').splitlines():
        expected,sep,name = line.partition('  ')
        need(sep and re.fullmatch('[0-9a-f]{64}',expected) and name and name not in files and
             not name.startswith(('.pipeline/','native-attempts/')) and name!=LISTING,
             'Malformed or duplicate digest entry '+name)
        need(digest(name)==expected,'File digest mismatch '+name)
        files[name] = expected
    for pattern in ('board/**/*','engineering/**/*','fab/**/*','reviews/**/*'):
        for entry in ROOT.glob(pattern):
            if entry.is_file():
                name = entry.relative_to(ROOT).as_posix()
                need(name in files,'Unlisted design/production file '+name)
    for name in [BOARD,'board/board.eprj3','engineering-intent.json','first-article.md','review.md',
                 'checks/verify_project.py','docs/board-data.js','software/player.py','media/markers-5s.mp4',
                 'checks/check_routes.py','verification/routes.csv','README.md','engineering-log.md',
                 'verification/model-runs.json','verification/engineering-progress.json']:
        need(name in files,'Missing inventory entry '+name)
    need(files[BOARD]==REV,'Unexpected revision')
    return len(files)


def sheet_content(file):
    # The board project carries reviewed silk and stencil edits in embedded
    # footprints. Compare every other record, including symbols, pads and wires.
    kind = None
    for line in file.read_text('utf8').splitlines():
        header,body = line.split('||',1)
        tag = json.loads(header)['type']
        if tag=='DOCHEAD':
            kind = json.loads(body[:-1])['docType']
        if (kind=='FOOTPRINT' and tag in ('POLY','FILL')
                and json.loads(body[:-1])['layerId']=={'POLY':3,'FILL':7}[tag]):
            continue
        yield line


def verify_schematic(intent):
    ptr = data('native-schematic.json')
    need(ptr['name']==SCHEMATIC and len(ptr['files'])==12,'Invalid schematic pointer')
    for root,items in [('',ptr['inputs']),(BASE+'/',ptr['files'])]:
        for name,expected in items.items():
            need(digest(root+name)==expected,'Wrong drawing or input '+name)
    report = data(BASE+'/report.json')
    need(not report['drc'] and report['reopen']['enet_sha256']==digest(BASE+'/actual.json'),
         'Invalid schematic re-open evidence')
    components = data(BASE+'/actual.json')['components']
    enet = {c['props']['Designator']+'.'+pin:r['net'] for c in components.values()
            for pin,r in c['pinInfoMap'].items()}
    need(len(components)==67 and enet==intent,'Re-opened schematic netlist differs from intent')
    pages = report['pages']
    with pdfium.PdfDocument(str(local('docs/MP4-FM-R1-schematic.pdf'))) as pdf:
        need(len(pdf)==len(pages)==5,'Expected five PDF pages')
        for index,refs in enumerate(pages):
            source = 'sch/Schematic1/P5'+('_'+str(index+1) if index else '')+'.esch2'
            need(list(sheet_content(local(BASE+'/'+source)))==list(sheet_content(local('board/'+source))),
                 'Schematic content differs in board project '+source)
            page = pdf[index]
            text = page.get_textpage().get_text_bounded()
            for ref in refs:
                need(re.search(r'(?<![A-Z0-9])'+re.escape(ref)+r'(?![0-9])',text),
                     f'Missing {ref} on PDF page {index+1}')
    need(Counter(r for group in pages for r in group)==Counter({c['props']['Designator']:1
         for c in components.values()}),'Schematic page inventory')


def verify_board(intent):
    layout = data('placement.json')
    native = data('fab/native/checks.json')
    pcb = read(local(BOARD))
    stack = native['stack']
    layers = [r['layerId'] for r in stack['layers'] if r['kind']=='copper']
    need(native['pcb_sha256']==REV and native['schematic_pages']==5 and native['erc']==[]
         and native['production']=='blocked' and native['baseline_netlist_sha256']==digest(BASE+'/actual.json'),
         'Native report is not for the reviewed revision')
    need(layout['board_mm']==[98,76,1.6] and layers==layout['copper_ids']==[1,15,16,2]
         and stack['unit']=='mil' and abs(stack['totalThickness']*.0254-1.6)<.001,'Unexpected layer stack')
    need(drc.check(local('pcb-drc.json'))['status']=='pass','Re-open DRC')
    for check in (native['export_drc'],native['rescan']):
        need(check['state']=='passed' and check['totalCount']==check['failedItems']==0 and
             check['violations']==[],'Nonzero native DRC')
    for export in native['exports'].values():
        path = 'fab/'+export['file']
        need(digest(path)==export['sha256'] and local(path).stat().st_size==export['size'],'Export '+path)
    pins = {p['ref']+'.'+p['pin']:p for p in pcb['pins']}
    need(len(pcb['pins'])==len(pins)==217 and {k:p['net'] for k,p in pins.items()}==intent,
         'Native pads differ from intent')
    need(Counter(t['layer'] for t in pcb['tracks'])==dict(top=270,inner2=4,bottom=35)
         and len(pcb['vias'])==159 and sum(v['net']=='GND' for v in pcb['vias'])==141,'Trace or via counts')
    poses = layout['poses_x_y_angle_layer']
    need(len(pcb['parts'])==len(poses)==67,'Placement count')
    for part in pcb['parts']:
        x,y,angle,layer = poses[part['ref']]
        need(dist((x,y),(part['x'],part['y']))<.001 and part['rotation']==angle and layer==1
             and part['layer']=='top','Mismatched pose '+part['ref'])
    distances = {}
    for pair,original in layout['decoupling_mm'].items():
        a,b = [pins[k] for k in pair.split('/')]
        value = dist((a['x'],a['y']),(b['x'],b['y']))
        need(a['net']==b['net'] and abs(value-original)<.001 and value<=3,'Decoupling '+pair)
        distances[pair] = value
    need(len(distances)==layout['decoupling_count']==21 and
         max(layout['decoupling_mm'].values())==layout['max_decoupling_mm'],'Decoupling summary')
    need(TARGET.read_bytes()==build(),'Regenerate or restore offline locator')
    return round(max(distances.values()),5)


def verify_parts(intent):
    def groups(name,sep):
        rows = table(name)
        by_code = {}
        for row in rows:
            refs = row['Designator'].split(sep)
            code = row['Supplier Part']
            need(len(refs)==len(set(refs))==int(row['Quantity']) and code not in by_code,'Duplicate '+code)
            by_code[code]=(row['Manufacturer Part'],set(refs))
        return by_code
    bom = groups('fab/BOM.csv',',')
    need(len(bom)==30 and bom==groups('verification/purchase-plan.csv',' '),'BOM and purchase list')
    parts = {ref:(code,mpn) for code,(mpn,refs) in bom.items() for ref in refs}
    need(len(parts)==sum(len(refs) for _,refs in bom.values())==67,'Unique material references')
    for file in [BASE+'/parts.csv','fab/SMT.csv','fab/THT.csv']:
        for row in table(file):
            need(parts[row['Designator']]==(row['Supplier Part'],row['Manufacturer Part']),
                 'Assembly source '+file+' '+row['Designator'])
    smt,tht = table('fab/SMT.csv'),table('fab/THT.csv')
    need(len(smt)==62 and len(tht)==5 and {r['Designator'] for r in tht}=={'J1','J2','J3','J4','S1'}
         and {r['Designator'] for r in smt+tht}==set(parts),'Assembly split')
    placement = data('placement.json')['poses_x_y_angle_layer']
    for row in smt+tht:
        ref = row['Designator']
        x,y,angle,_ = placement[ref]
        pos = (float(row['Mid X (mm)']),float(row['Mid Y (mm)']))
        need(dist((x,y),pos)<.001 and float(row['Rotation (deg)'])==angle and row['Layer']=='Top',
             'Assembly pose '+ref)
    wiring = {}
    for line in local('connections.txt').read_text('utf8').splitlines():
        if not line.strip() or line.startswith('['):
            continue
        ref,code,*nets = line.split()
        need(parts[ref][0]==code,'Wiring list part '+ref)
        for number,entry in enumerate(nets,1):
            pin,net = entry.split('=',1) if '=' in entry else (str(number),entry)
            pad = ref+'.'+pin
            need(pad not in wiring,'Duplicate wiring pin '+pad)
            wiring[pad] = '' if net=='-' else net
    need(wiring==intent,'Wiring list differs from pin intent')


def verify_fabrication():
    manifest = data('fab-manifest.json')
    need(manifest['order_authorized'] is False and manifest['production']=='blocked' and
         manifest['project']=='MP4-FM-R1' and manifest['stack_top_to_bottom']==['GTL','G1','G2','GBL'],
         'Manufacturing scope or order state')
    parent = None
    for key,path in [('P7','routing.md'),('P8','pcb-drc.json'),('P10','fab-manifest.json')]:
        details,files = board_evidence.verify(ROOT,key,local(path).read_text('utf-8-sig'),parent)
        need(details['pcb_sha256']==REV and details['board_file']==BOARD,'Wrong board in '+path)
        if key!='P8':
            need(data('reviews/'+key+'.json')['attachments_revision']==policy_digest(files),
                 'Review attachments changed '+key)
        parent = dict(status='passed',evidence=details)
    need(len(files)==16 and details['checked_files']==13,'Manufacturing attachments')
    counts = details['pin_check']
    need(counts['connected_pads']==202 and counts['distinct_nets']==46 and counts['explicit_nc']==15
         and counts['matched']==counts['expected']==217,'Fabrication pin alignment')
    with ZipFile(local(data('checks/fabrication.json')['gerber'])) as z:
        need(len(z.namelist())==len(set(z.namelist()))==17 and z.testzip() is None,'Gerber members')
    # The Reda native reader intentionally reports partial copper support. Rebuild
    # copper separately from Gerber geometry and the IPC-D-356A file here.
    copper = current()
    need(copper==data('fab/copper-check.json'),'Recomputed Gerber result differs from review')
    need(copper['status']=='pass' and copper['opens']==copper['shorts']==copper['unassigned_copper']==0
         and copper['production']=='blocked','Copper integrity')
    need(check_routes.run()==local('verification/routes.csv').read_bytes(),'Per-net trace ledger')


def verify_reviews():
    view = data('verification/engineering-progress.json')
    need(view['authorized'] is False and view['sample']=='UNVERIFIED' and view['production']=='BLOCKED'
         and view['trial_review']=='PENDING_REVIEW' and view['gaps']==['P12','P13'],'Unexpected release state')
    signatures = set()
    signed = []
    stages = view['stages']
    need([s['number'] for s in stages]==['P'+str(i) for i in range(1,14)],'Stage order')
    for row in stages:
        files = row.get('artifacts',{})
        for path,value in files.items():
            need(digest(path)==value,'Changed stage input '+path)
        need((policy_digest(files) if files else None)==row['revision'],'Stale stage '+row['number'])
        if signoff:=row.get('signature'):
            need(signoff=='reviews/'+row['key']+'.json' and signoff in files,'Review path '+signoff)
            r = data(signoff)
            need(r['approved'] is True and r['reviewer']==view['simulated_reviewer'] and
                 r['artifact_sha256']==digest(row['document']['file']),'Review body '+signoff)
            if row['key']=='P0':
                need(r['research_sha256']==digest('refs/refs.md'),'Joint research and requirements review')
            if 'native_revision' in r:
                need(r['native_revision']==digest('native-schematic.json'),'Schematic binding '+signoff)
            signed.append(row['number'])
            signatures.add(signoff)
    need(signed==view['signed']==['P2','P3','P4','P6','P7','P8','P10','P11'],'Signed stages')
    need({p.relative_to(ROOT).as_posix() for p in (ROOT/'reviews').glob('*.json')}==signatures,
         'Unexpected sign-off')
    need([r['number'] for r in stages if r['verification']=='PASS']==view['passed']==['P'+str(i) for i in range(1,12)]
         and stages[-2]['verification']=='UNVERIFIED' and stages[-1]['verification']=='BLOCKED'
         and stages[-1]['blocked_by_number']=='P12','Review gates')
    need(sample_on_hold('first-article.md',local('first-article.md').read_bytes()),'Missing rehearsal marker')
    checks = table('verification/bench-template.csv')
    need(len(checks)==28 and all(x['状态']=='未测' and not x['实测值与单位'] for x in checks),'Blank bench record')
    return view


def verify_model_log(view):
    log = data('verification/model-runs.json')
    runs = log['runs']
    observed = log['model_events']
    replies = [row for row in observed if row['kind']=='model']
    tools = [s for r in runs for s in r['new_tools']]
    need(log['model']=='deepseek-flash' and log['protocol']=='responses','Unexpected model profile')
    need(len(runs)==log['receipt_count']==65 and log['actions']==Counter(x['action'] for x in runs)
         and log['outcomes']==Counter(x['outcome'] for x in runs),'Conversation actions')
    need([r['index'] for r in runs]==list(range(1,len(runs)+1)),'Discontinuous run index')
    need(len(replies)==log['model_replies']==225 and len(tools)==log['tool_events']==173,
         'Missing model replies or tools')
    events = Counter(row['kind'] for row in observed)
    events['tool'] = len(tools)
    need(all(log['event_types'][kind]==n for kind,n in events.items())
         and events['request_error']==log['request_errors']==4 and all(
             r['prompt']+r['completion']==r['total'] and r['prompt']>=r['cached']>=0 for r in replies),
         'Response counts or token accounting')
    all_ids = [e['event'] for e in observed+tools]
    need(len(set(all_ids))==len(all_ids),'Replayed events counted twice')
    need(sum(x['replayed_or_resolved_steps'] for x in runs)==44,'Resume accounting')
    for i,r in enumerate(runs,1):
        if r['action']!='ask':
            j = r['continued_from']
            need(0<j<i and runs[j-1]['stage']==r['stage'],'Wrong resume source')
    def usage(rows):
        return {k:sum(x[k] for x in rows) for k in ('prompt','completion','cached','total')}
    need(usage(replies)==log['tokens'] and log['tokens']['total']==1_909_920,'Usage totals')
    need([g['number'] for g in log['by_stage']]==[r['number'] for r in view['stages']]+['项目'],
         'Missing stage or project coordinator')
    for group in log['by_stage']:
        label = group['number']
        subset = [x for x in replies if x['stage']==label]
        actions = [r for r in runs if r['stage']==label]
        need(len(subset)==group['model_replies']>0 and usage(subset)==group['tokens'] and
             len(actions)==group['receipts'] and sum(len(x['new_tools']) for x in actions)==group['tool_events'] and
             sum(r['action']=='ask' for r in actions)==group['new_questions'] and
             sum(e['kind']=='request_error' and e['stage']==label for e in observed)==group['request_errors'],
             'Inconsistent model log '+label)
    final = tools[-1]
    need(final['tool']=='engineering_progress' and final['status']=='completed'
         and all(final[key]==view[key] for key in ('mode','revision','passed','signed','gaps','sample',
                                                  'trial_review','production','authorized')),
         'Last model progress receipt and engineering snapshot differ')
    for name,number,status in [('first-article.md','P12','failed'),('review.md','P13','blocked')]:
        steps = next(r['new_tools'] for r in reversed(runs) if r['stage']==number)
        pages = [s for s in steps if s['tool']=='read_input' and s.get('file')==name]
        pos = 0
        for p in pages:
            need(p['start_byte']==pos and p['sha256']==digest(name),'Document page mismatch '+name)
            pos = p['end_byte']
        need(pos==local(name).stat().st_size and any(s['tool']=='check_review' and
             s['status']==status and s['number']==number for s in steps),'Missing review attempt '+name)


def verify_software():
    decoded = data('verification/host-decode.json')
    timed = data('verification/host-10min.json')
    need(decoded['sha256']==timed['sha256'] and
         decoded['decoded_video_sha256']==timed['submitted_frames_sha256'],'Different media runs')
    need(decoded['frames']==timed['source_frames']==timed['transmitted_frames']==14400 and
         decoded['stereo_samples']==28_800_000 and decoded['markers']==timed['flash_markers']==600 and
         decoded['gray_code_errors']==decoded['pts_errors']==timed['pcm_underruns']==timed['dropped_frames']==0
         and timed['wall_clock'] is True and abs(timed['clock_seconds']-600)<.1,'Host run data')
    need(timed['physical_av_sync']==timed['physical_fps']==decoded['physical_display']==decoded['analog_audio']
         =='unmeasured' and timed['production']==decoded['production']=='blocked','Ambiguous bench status')
    need(digest('media/markers-5s.mp4')=='36244e7c1c5aece300735a2bdd4db3124670fc27fdd1e967a685b59b442c5d4c',
         'Short test media')
    budget = data('verification/spi-budget.json')['spi_mhz']
    need(set(budget)==set('8 12 16 20 24 32'.split()) and
         all(r['transmitted_frames']+r['dropped_frames']==120 for r in budget.values()),'SPI budget')
    sim = data('simulation/results.json')
    need(sim['bench']=='unmeasured' and sim['production']=='blocked' and
         sim['lineout']['peak_error_db']<1e-5 and sim['antenna']['ac_points']==10001 and
         sim['lineout']['ac_points']==601,'Simulation evidence')
    for file,expected in sim['inputs'].items():
        need(digest('simulation/'+file)==expected,'Changed simulation input '+file)
    if (ROOT/LONG_CLIP).exists():
        need(digest(LONG_CLIP)==decoded['sha256'],'Local long clip differs from recorded run')
        return 'verified'
    return 'optional local media absent'


def main():
    count = inventory()
    intent = data('engineering-intent.json')
    need(len(intent)==217 and list(intent.values()).count('')==15 and
         len(set(intent.values())-{''})==46,'Pin intent totals')
    verify_schematic(intent)
    decoupling = verify_board(intent)
    verify_parts(intent)
    verify_fabrication()
    view = verify_reviews()
    verify_model_log(view)
    media = verify_software()
    print(json.dumps(dict(scope='Offline R1 snapshot only',files=count,pcb_sha256=REV,
                          schematic_pages=5,copper_layers=4,parts=67,pads=217,nets=46,explicit_nc=15,
                          matched_tracks=309,matched_vias=159,
                          max_decoupling_native_mm=decoupling,gerber_geometry='pass',fab_files=13,
                          long_clip=media,stages_passed=len(view['passed']),simulated_signatures=len(view['signed']),
                          sample=view['sample'],production=view['production'],authorized=view['authorized']),
                     ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError) as exc:
        sys.exit('Verification failed: '+str(exc))

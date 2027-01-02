"""Rebuild one analyzed reference from its pinned bytes, never from a remote path."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from reda.core import security
from reda.core.arguments import require
from reda.core.digest import encode, fingerprint, sha
from reda.core.jsonio import parse_json
from reda.hardware_ir import checked, read
from . import analysis, content, handoff
from .catalog import Candidate, Index, local_bytes


def _evidence(project,index,comparison,cid,file):
    require(all(isinstance(s,str) and re.fullmatch('[0-9a-f]{20}',s) for s in (comparison,cid)),
            '请先对比同一轮已分析的参考方案')
    snapshot = index.get('comparison',comparison)
    require(snapshot.get('comparison')==comparison and
            fingerprint({k:v for k,v in snapshot.items() if k!='comparison'})[:20]==comparison,
            '参考对比内容已变化')
    row = next((r for r in snapshot['rows'] if r['id']==cid), None)
    require(row and row['analyzed'], '本轮对比中没有已分析的候选')
    require(snapshot['spec']==handoff.specification(project), '规格已变化，请重新对比')
    c = index.get('candidate',cid)
    require(c['id']==cid and Candidate(**{k:v for k,v in c.items() if k not in ('id','policy')}).record()==c,
            '参考来源、版本或许可已变化')
    files = index.get('files',cid)
    report = index.get('analysis',cid)
    require(snapshot['evidence'].get(cid)==fingerprint(report) and report['version']==fingerprint(files),
            '分析证据已变化，请重新分析和对比')
    matches = [board for board in report['boards'] if board['file']==file]
    require(len(matches)==1, '请选择本次已分析的一份 ENET 网表或 PCB')
    board = matches[0]
    entries = {entry['path']:entry for entry in files}
    require(len(entries)==len(files) and file in entries and entries[file]['sha256']==board['sha256']
            and (entries[file]['kind']=='netlist' or file.lower().endswith('.epcb2')), '参考文件与分析不一致')
    for entry in files:
        security.checkpoint()
        data = index.read(entry['sha256'])
        require(len(data)==entry['size'], '参考文件大小变化')
        if c['source']=='local' and not entry.get('bundled'):
            require(sha(local_bytes(project,c['origin'],entry['path']))==entry['sha256'], '本地参考文件已变化')
    binding = dict(id=cid,revision=c['revision'],file=file,sha256=board['sha256'],license=c['license'])
    return c, snapshot, row, report, entries, binding


def _supplement(project,path,binding):
    if not path:
        return {}, None
    require(isinstance(path,str) and path.startswith('checks/') and Path(path).suffix.lower()=='.json'
            and Path(path).as_posix()==path, '复核文件须为 checks/ 下的 JSON')
    target = checked(project,path)
    require(target.stat().st_size<=1024**2, '复核文件超过 1 MiB')
    data = target.read_bytes()
    doc = parse_json(data.decode('utf-8-sig'))
    require(isinstance(doc,dict) and not doc.keys()-{'schema','reference','reviewer','safety','input_v','profile'}
            and doc.get('schema')=='reda.reference-review.v1' and doc.get('reference')==binding
            and isinstance(doc.get('reviewer'),str) and doc['reviewer'].strip(), '请提供绑定原文件、版本和许可的复核记录')
    profile = doc.get('profile',{})
    require(isinstance(profile,dict) and (not profile or
            (set(profile)=={'rails_v','source'} and isinstance(profile['rails_v'],dict) and profile['rails_v']
             and isinstance(profile['source'],str) and profile['source'].strip())),
            '仅允许补充有来源的电源轨范围')
    return doc, sha(data)


def _model(index,entries,file,extra):
    pcb = file.lower().endswith('.epcb2')
    stem = file[:-10] if file.endswith('.enet.json') else file.rsplit('.',1)[0]
    companion = entries.get(stem+'.topology.json')
    profile = {}
    if companion:
        profile = parse_json(index.read(companion['sha256']).decode('utf-8-sig'))
        require(isinstance(profile,dict) and 'manuals' not in profile, '手册需单独复核')
    if extra:
        require(not profile.get('rails_v'), '补充材料不能覆盖来源电源轨')
        if 'source' in profile:
            require(isinstance(profile['source'],str) and profile['source'].strip(), '原配置来源无效')
            profile['source'] += ' · 补充电源轨依据 '+extra['source']
        else:
            profile['source'] = extra['source']
        profile['rails_v'] = extra['rails_v']
    # No remote filenames, archives, scripts, executables or PDF references are materialized.
    with TemporaryDirectory(dir=index.root) as tmp:
        root = Path(tmp).resolve()
        folder = root/'evidence'
        folder.mkdir()
        name = 'board.epcb2' if pcb else 'board.enet.json'
        (folder/name).write_bytes(index.read(entries[file]['sha256']))
        if pcb:
            (folder/'board.eprj3').write_bytes(b'{"format":"folder"}')
        if profile:
            (folder/'board.topology.json').write_bytes(encode(profile).encode())
        return read(root,'evidence/'+('board.eprj3' if pcb else name))


def inspect(project,comparison,cid,file,review='',*,index=None):
    index = index or Index(project)
    c,snapshot,row,report,entries,binding = _evidence(project,index,comparison,cid,file)
    origin = dict(binding,kind='reference',provider=c['source'],url=c['origin'],
                  comparison=comparison,analysis_sha256=fingerprint(report))
    if (c['policy']!='review_required' or row.get('relevance')=='weak' or row['conflicts']
            or not row['matched']):
        return None, origin, row
    doc,digest = _supplement(project,review,binding)
    model = _model(index,entries,file,doc.get('profile'))
    if doc:
        origin.update(review=review,review_sha256=digest,reviewer=doc['reviewer'])
        additions = content.metadata(encode(doc).encode())
        require(not additions.keys() & report['facts'].keys(), '补充材料不能覆盖原有记录')
        report['facts'].update(additions)
        for board in report['boards']:
            if board['file']==file:
                board.update(constraints=model['constraints'],chip_supply=model['chip_supply'])
    rating = analysis.evaluate(c,report,snapshot['query'],snapshot['voltage'])
    # Bind every subsequent port test to the outside revision, comparison and local supplements.
    model.update(source='reference:'+fingerprint(origin), origin=origin,
                 snapshot=fingerprint(dict(origin=origin,model=model['snapshot'])))
    return model, origin, rating


def replay(project, origin):
    model, fresh, rating = inspect(project,origin['comparison'],origin['id'],origin['file'],origin.get('review',''))
    require(model and fresh==origin and rating['reuse']=='pending_review', '参考来源、许可或复核记录已变化')
    return model

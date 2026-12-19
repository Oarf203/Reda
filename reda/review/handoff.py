"""Read the published F-06 bundle without opening the reference database or running source files."""
import json
from pathlib import Path
import re

from reda.core.jsonio import _unique_object
from reda.references.catalog import Candidate, fingerprint, sha
from reda.references.handoff import differences
from reda.requirements.spec import render


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def read(folder, requirements):
    root = Path(folder).resolve(strict=True)
    digests = {}

    def raw(name):
        path = root/name
        _require(path.resolve()==path and path.is_file(), '缺少交接文件或路径含链接：'+name)
        with path.open('rb') as stream:
            data = stream.read(8*1024*1024+1)
        _require(len(data)<=8*1024*1024, '交接文件过大：'+name)
        digests[name] = sha(data)
        return data

    def load(name):
        payload = raw(name)
        _require(manifest.get(name)==digests[name], '附件摘要不一致：'+name)
        return json.loads(payload.decode('utf-8-sig'),object_pairs_hook=_unique_object)

    text = raw('refs.md').decode('utf-8-sig')
    _,header,tail = text.rpartition('## 附件摘要')
    entries = re.findall(r'^- `([^`\r\n]+)` · `([0-9a-f]{64})`\r?$',tail,re.M)
    manifest = dict(entries)
    _require(header and len(entries)==len(manifest), '附件摘要缺失或重复')
    snapshot = load('candidates.json')
    decision = load('selected.json')
    sources = load('sources.json')
    changes = load('differences.json')
    load('borrows.json')
    comparison = fingerprint({k:v for k,v in snapshot.items() if k!='comparison'})[:20]
    _require(snapshot['comparison']==decision['comparison']==comparison, '候选对比版本不一致')
    spec = render(requirements).encode()
    _require(snapshot['spec']['sha256']==decision['spec_sha256']==sha(spec), '参考交接与 H1 规格版本不一致')
    items = [s.strip().lstrip('-* ').strip() for s in spec.decode().splitlines()
             if s.strip() and not s.lstrip().startswith('#')]
    _require(snapshot['spec']['items']==items, '交接规格条目与 H1 不一致')
    rows = {row['id']:row for row in snapshot['rows']}
    key = decision['id']
    _require(len(rows)==len(snapshot['rows']) and key in rows and
             set(rows)==set(sources)==set(changes)==set(snapshot['evidence']), '候选编号缺失、重复或错配')
    _require(decision['status']=='pending_review' and isinstance(decision['reason'],str) and decision['reason'].strip(),
             '拟选状态或理由无效')
    for cid in rows:
        _require(re.fullmatch('[a-f0-9]{20}',cid), '候选编号格式无效')
        report = load(f'evidence/{cid}.json')
        _require(fingerprint(report)==snapshot['evidence'][cid], '分析证据版本不一致')
        if cid==key:
            evidence = report
    _require(set(manifest)==set(digests)-{'refs.md'}, '附件目录不一致')
    row,source,diff = rows[key],sources[key],changes[key]
    _require(source['id']==key and all(source[k]==row[k] for k in ('source','license','policy','title'))
             and decision['policy']==row['policy'], '候选来源或许可不一致')
    _require(all(isinstance(source[k],str) and source[k].strip() for k in ('revision','origin','title','license')),
             '缺少来源版本或许可证标记')
    files = source['files']
    candidate = Candidate(**{k:source[k] for k in Candidate.__dataclass_fields__})
    _require(candidate.source in ('local','github','ti'), '未知参考来源')
    if candidate.source!='local':
        fetched = {'sha256','size'} if candidate.source=='ti' else {'sha256'}
        candidate.files = [{k:v for k,v in f.items() if k not in fetched} for f in files]
    candidate = candidate.record()
    _require(candidate['policy']==source['policy'], '许可策略不符')
    _require(source['fetched'] is True and files and row['analyzed'] is True and evidence['version']==fingerprint(files),
             '缺少固定版本的候选文件或分析证据')
    _require(candidate['id']==key, '候选版本不一致')
    if source['source']=='local':
        _require(source['revision']==fingerprint(files), '本地候选版本不一致')
    hashes = {f['path']:f['sha256'] for f in files}
    _require(len(hashes)==len(files) and all(re.fullmatch('[0-9a-f]{64}',v) for v in hashes.values()),'来源文件摘要无效')
    for board in evidence['boards']:
        _require(board['file'] in hashes and hashes[board['file']]==board['sha256'], '板级证据不属于当前版本')
    _require(set(diff)=={'keep','remove','add','replace','verify'} and all(
        isinstance(group,list) and all(isinstance(line,str) and line.strip() for line in group) for group in diff.values()),
        '差异清单缺少分类或条目格式错误')
    _require(row['facts']==evidence['facts'], '候选参数与分析证据不一致')
    _require(row['branches']==sorted({b['kind'] for board in evidence['boards'] for b in board['branches']}),
             '候选支路与分析证据不一致')
    _require(diff==differences(row,snapshot['spec'],snapshot['voltage']), '差异清单与候选、规格或分析结论不一致')
    for name,digest in list(digests.items()):
        _require(sha(raw(name))==digest, '审查期间交接文件变化')
    return dict(id=key,comparison=comparison,source=source,row=row,differences=diff,evidence=evidence,
                query=snapshot['query'],voltage=snapshot['voltage'],digests=digests)

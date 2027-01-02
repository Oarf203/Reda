"""F-06. Prepare reviewable decisions, without editing a board or signing a review."""
from html import escape
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from reda.core.arguments import reject_if
from reda.core import security
from reda.core.locks import writer
from reda.core.digest import file_sha, fingerprint, sha


EXCLUDE_SOURCE = '从复用范围排除源文件、原理图和布局，仅研究设计方法'
SAMPLE_RECORD = '补充首件测试条件、实测值与原始记录'
SUPPLY_RECORD = '按准确料号核对库存与替代料'
DIMMING = '将开关驱动改为可调光支路，实测亮度随时间变化'
KEEP_BRANCHES = '对照已识别支路复核连接 · '


def specification(project):
    path = security.safe_path(project,'spec.md')
    if not path.is_file():
        return dict(sha256=None,items=[])
    reject_if(path.stat().st_size>256*1024, 'spec.md 超过 256 KiB')
    data = path.read_bytes()
    items = []
    generated = continuation = False
    for line in data.decode('utf-8-sig').splitlines():
        if not line.strip():
            continue
        if continuation and line.startswith('  '):
            items[-1] += ' ' + line.strip()
            continue
        if line.startswith('## '):
            generated = line.endswith(' · 共享记录 P0')
        continuation = generated and line.startswith('- ')
        if not line.lstrip().startswith('#'):
            items.append(line.strip().lstrip('-* ').strip())
    return dict(sha256=sha(data),items=items)


def differences(row, spec, voltage):
    plan = dict(keep=[],remove=[],add=[],replace=[],verify=list(row['pending']))
    if row['branches']:
        plan['keep'].append(KEEP_BRANCHES+'、'.join(row['branches']))
    if row['policy']=='research_only':
        plan['remove'].append(EXCLUDE_SOURCE)
    plan['verify'].append('人工确认许可范围、硬件适用性及署名义务')
    if not row['facts'].get('measurement'):
        plan['add'].append(SAMPLE_RECORD)
    if not row['facts'].get('availability'):
        plan['add'].append(SUPPLY_RECORD)
    if '仅识别到开关驱动，未证实渐变' in plan['verify']:
        plan['replace'].append(DIMMING)
    for conflict in row['conflicts']:
        plan['replace'].append('重新选择器件或调整供电并复查 · '+conflict)
    if voltage:
        plan['verify'].append(f'在目标输入 {voltage} V 两端验证电源树及各芯片供电')
    plan['verify'].extend('逐条对照规格 · '+s for s in spec['items'])
    if not spec['items']:
        plan['verify'].append('交给需求确认工序，与用户明确可验证的验收条件')
    return plan


def borrows(row, report):
    entries = []

    def add(category, practice, stage, artifact, acceptance):
        entries.append(dict(reference=row['id'],category=category,practice=practice,
                            decision='以后' if row['conflicts'] else '待复核',stage=stage,
                            artifact=artifact,acceptance=acceptance,status='pending'))

    for board in report.get('boards',[]):
        for branch in board['branches'][:5]:
            add('电路技巧',branch['summary'],'P4','原理图与网表',
                '独立重算标称值并回读网络 · '+'、'.join(branch['refs']))
        for check in board['constraints']:
            if check.get('recommended_v'):
                add('设计方法',f"{check['ref']} {check['model']} 单列供电边界",'P3','power.md',
                    f"核对正负供电脚，电源树全范围位于 {check['recommended_v']} V，附手册依据")
    for doc in report.get('manuals',[]):
        add('设计方法',f"核对 {doc['file']} 中的推荐工作条件",'P3','power.md',
            '人工复核料号、表格页码、引脚和电压上下限，保留 SHA-256')
    return entries


def text(value):
    value = escape(' '.join(str(value).split()))
    return ''.join('\\'+c if c in r'\|[]*`_!' else c for c in value)


def render(snapshot, selected, reason, plans, practices, sources):
    risks = list(dict.fromkeys([*selected.get('gates',[]),*selected.get('pending',[])]))
    finding = ('现有证据不足以支持直接复用。可先研究设计思路，并核实以下风险。' if risks or selected['policy']=='research_only'
               else '该方案可作为进一步验证的候选。尚需按最终需求复算和实测。')
    lines = ['# 调研和可行性分析','',f"项目想法 · {text(snapshot['query'])}",
             f"拟选 · {text(selected['title'])} · {text(reason)}",
             '所有引用限于研究。许可、规格与首件测试须独立复核。','',
             '## 可行性与风险','',finding,*('- '+text(s) for s in risks[:8]),'',
             '## 交给需求确认','',
             '请结合下面的对比，向用户说明取舍，确认尚未明确的使用场景、供电、成本及验收条件。',
             '调研报告和需求规格在需求确认工序一起核对并签认。','',
             '## 参考方案对比','',
             '|候选|来源|许可|证据评分|供电检查|','|---|---|---|---|---|']
    for row in snapshot['rows']:
        info = sources[row['id']]
        lines.append('|'+ '|'.join(map(text,[row['title'],info['origin'],row['license'],
                      row['score'] if row['score'] is not None else '排除',row['status']]))+'|')
    for row in snapshot['rows']:
        key = row['id']
        lines += ['',f"## {text(row['title'])} · {key}",'','### 差异及修改计划']
        if row.get('gates'):
            lines.append('- 暂停直接复用 · '+text('，'.join(row['gates'])))
        elif key in snapshot.get('shortlist',[]):
            lines.append('- 进入前三，许可与安全证据待人工复核')
        for name, title in zip(('keep','remove','add','replace','verify'),('保留','删除','新增','替换','待核实')):
            lines.extend(f'- {title} · {text(s)}' for s in plans[key][name])
        lines += ['','### 优点与借鉴建议','']
        items = [p for p in practices if p['reference']==key]
        if len(items)<2:
            lines.append('可验证做法不足两项，需补证。')
        for p in items:
            lines.append('- '+' · '.join(text(p[k]) for k in
                         ('category','practice','decision','stage','artifact','acceptance')))
    lines += ['','## 复核缺口','',*('- '+text(s) for s in snapshot['gaps']+snapshot['warnings'])]
    if snapshot['lessons']:
        lines += ['','## 历史经验 · 需复核适用条件','']
        lines.extend('- '+text(c['topic'])+' · '+text(c['method']) for c in snapshot['lessons'])
    return '\n'.join(lines)+'\n'


def publish(project,index,snapshot,key,reason):
    from .analysis import weak_match, WEAK
    rows = snapshot['rows']
    selected = next((row for row in rows if row['id']==key),None)
    reject_if(not selected or not selected['analyzed'] or selected['conflicts'], '仅能拟选已分析且没有已知硬冲突的本轮候选')
    reject_if(selected.get('relevance')=='weak' or weak_match(snapshot['query'],selected.get('matched',[])), WEAK)
    plans, practices, sources, documents = {}, [], {}, {}
    for row in rows:
        cid = row['id']
        candidate = index.get('candidate',cid)
        report = index.get('analysis',cid,{})
        files = index.get('files',cid,[])
        reject_if(snapshot['evidence'][cid]!=fingerprint(report), '分析证据已更新，请重新对比')
        for file in files:
            index.read(file['sha256'])
        sources[cid] = dict(candidate, files=files or candidate['files'], fetched=bool(files))
        plans[cid] = differences(row,snapshot['spec'],snapshot['voltage'])
        practices.extend(borrows(row,report))
        documents['evidence/'+cid+'.json'] = report
    decision = dict(id=key,reason=reason,policy=selected['policy'],status='pending_review',
                    reuse=selected.get('reuse','blocked'),gates=selected.get('gates',[]),authorized=False,
                    comparison=snapshot['comparison'],spec_sha256=snapshot['spec']['sha256'])
    documents.update({'candidates.json':snapshot, 'selected.json':decision,'differences.json':plans,
                      'sources.json':sources,'borrows.json':practices})
    payload = {name:(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n').encode()
               for name,obj in documents.items()}
    report = render(snapshot,selected,reason,plans,practices,sources)
    report += '\n## 附件摘要\n\n'+''.join(f'- `{n}` · `{sha(d)}`\n' for n,d in payload.items())
    payload['refs.md'] = report.encode()
    with writer(project):
        reject_if(specification(project)!=snapshot['spec'], '规格已变化，请重新对比')
        root = project/'refs'
        previous = index.get('published','refs',{})
        if 'refs.md' not in previous and (root/'refs.md').is_file():
            from reda.pipeline.shared_drafts import managed_bytes
            draft = managed_bytes(project,'P1','refs/refs.md')
            if draft is not None:
                # Keep the exact generated note as evidence; never replace manual edits.
                previous = dict(previous,**{'refs.md':sha(draft)})
                payload['evidence/shared-'+sha(draft)+'.md'] = draft
        for name in payload:
            path = root/name
            reject_if(security.safe_path(project,path) != path, '交接文件路径含链接')
            if path.exists() and (not path.is_file() or file_sha(path)!=previous.get(name)):
                raise ValueError(f'已有人工内容，已保留 refs/{name}')
        security.checkpoint()
        root.mkdir(exist_ok=True)
        (root/'evidence').mkdir(exist_ok=True)
        with TemporaryDirectory(dir=root) as folder:
            temp = Path(folder)
            (temp/'evidence').mkdir()
            for name,data in payload.items():
                (temp/name).write_bytes(data)
            replaced = []
            try:
                for name in payload:
                    security.checkpoint()
                    path = root/name
                    backup = temp/(sha(name.encode())+'.old')
                    if path.exists():
                        if file_sha(path)!=previous.get(name):
                            raise ValueError(f'交接期间文件已变化，已保留 refs/{name}')
                        os.replace(path,backup)
                    replaced.append((path,backup))
                    os.replace(temp/name,path)
                index.save('published','refs',{n:sha(d) for n,d in payload.items()})
            except Exception:
                for path,backup in reversed(replaced):
                    if backup.exists():
                        os.replace(backup,path)
                    else:
                        path.unlink(missing_ok=True)
                raise
    return dict(selected=decision,files=['refs/'+n for n in payload],gaps=snapshot['gaps'])

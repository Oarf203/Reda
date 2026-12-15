import json
from reda.requirements.spec import _quote, _value


LABELS = dict(design='工程基线',pins='逐脚网表比对',drc='DRC 报告',format='PCB 格式',erc='ERC',
              fabrication='制造资料',sample='首件记录')


def summary(report):
    ref = report['reference']
    lines = ['# 工程交付草案 · '+report['status'], '', '仅供项目内复核，不是生产放行单。工程文件留在候选目录，未打包。',
             '', '需求：'+_quote(report['requirements']), '', '候选：'+_quote(report['candidate']['source']),
             '', '快照：'+report['binding']['snapshot'], '', '参考：'+_quote(ref['title'])+' · '+_quote(ref['license'])+'（许可仍需复核）',
             '', '## 修改与回退', '']
    for item in report['operations']:
        lines += ['- '+_quote(json.dumps(item['step'],ensure_ascii=False,sort_keys=True)),
                  '  - 影响：'+_quote(item['impact']), '  - 回退：'+_quote(item['rollback'])]
    lines += ['', '## 检查结果', '']
    for key,row in report['checks'].items():
        lines.append(f"- {LABELS[key]}：{row['status']}")
        for reason in [row.get('reason'),*row.get('failures',[]),*row.get('unknown',[])]:
            if reason:
                lines.append('  - '+_quote(reason))
    for key in ('fabrication','sample'):
        lines.append(f"- {LABELS[key]}：{report[key]['status']}")
    if report['failures']:
        lines += ['', '复验失败项：'+'、'.join(LABELS.get(k,k) for k in report['failures'])]
    lines += ['', '## 制造资料', '', '仅核对文件、摘要与基本格式，不证明可制造性。']
    if not report['fabrication']['files']:
        lines.append('未附本版 Gerber、采购 BOM 和贴片坐标文件。')
    for file in report['fabrication']['files']:
        lines.append(f"- {file['kind']}：{_quote(file['file'])} · {'待复核' if file['ok'] else '检查失败'}")
    lines += ['', '## 工程文件与物料', '', f"{len(report['bom'])} 个物料位号，详见 bom.json。派生清单不能代替采购核对。", '']
    lines.extend('- '+_quote(k)+' · '+v for k,v in sorted(report['files'].items()))
    return '\n'.join(lines)+'\n'


def plan(report):
    lines = ['# 首件测试计划', '', '适用快照：'+report['binding']['snapshot'], '',
             '先核对首件编号、装配版本、供电条件和安全限制。工程冲突未消除或未获批准时，不得据此上电。', '',
             '复制 sample_template.json 到交付目录外，填入记录人、测试条件、读数和原始证据的项目相对路径及 SHA-256。未测项请移除，不能填零代替。', '']
    results = {r['id']:r for r in report['sample']['readings']}
    for item in report['tests']:
        key = item['id']
        lines += [f"## {item['label']} · {key}", '', '目标：'+_quote(_value(item['target']))+('（偏好）' if item['priority']=='preference' else ''),
                  '', '方法：'+_quote(item['method']), '', '记录：'+_quote(item['evidence_required']), '']
        if key in results:
            row = results[key]
            label = {'within':'数值在范围内，待复核','outside':'数值超出范围','manual':'待人工判读'}[row['comparison']]
            lines.append(f"结果：{_quote(str(row['actual']))} {_quote(row['unit'])} · {label}。证据：{_quote(row['evidence']['file'])}")
        else:
            lines.append('结果：未记录。')
        lines.append('')
    return '\n'.join(lines)

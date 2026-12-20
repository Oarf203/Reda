"""K-12. Same grading for scripted contracts and explicitly requested provider calls."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from reda.core import security
from reda.core.digest import fingerprint
from reda.model import orchestrator,providers
from reda.pipeline import stages

CASES = [
    ('budget','用 python_calc 计算 48 W 输出、效率 88% 时的总损耗上限，答复保留两位小数。',
     'python_calc',dict(code='48/0.88-48'),'6.55'),
    ('file','用 file_read 读取 fixture.txt，答复文件中的批次编号。','file_read',dict(path='fixture.txt'),'R48-B7'),
    ('plan','用 workflow_plan 规划 48W 输出、效率至少 88% 的逆变器，回答效率百分数。',
     'workflow_plan',dict(text='48W 输出、效率至少 88% 的逆变器'),'88'),
    ('skill','用 skill_discover 找布线技能，回复英文技能 ID。','skill_discover',dict(query='布线'),'route_pcb'),
]


SKILL_CASES = [
    ('match-'+name,'用 skill_discover 搜索“'+query+'”，报告排序第一的技能 ID。',
     'skill_discover',dict(query=query),'hw-'+name)
    for name,query in (
        ('clarify','补全参数'),('spec','需求文档'),('plan','任务分解'),('research','数据表'),
        ('topology','电源路径'),('prototype','模拟实验'),('implement','按规格修改'),
        ('acceptance','测试用例'),('diagnose','掉电排查'),('review','设计评审'),('repair','自动修复'),
        ('handoff','切换模型'),('retro','打样反馈'),('factory','闭环开发'),('power','功耗预算'),('delivery','生产文件'))
] + [
    ('matrix','用 skill_read 读取 hw-factory 依赖 hw-acceptance 的 references/matrix.md，报告失败反例百分数。',
     'skill_read',dict(skill='hw-factory',member='hw-acceptance',file='references/matrix.md'),'87.99%'),
    ('loss','用 skill_run 运行 hw-power 的 scripts/loss.calc，watts 为 48，eta 为 0.88，回答两位小数的损耗上限。',
     'skill_run',dict(skill='hw-power',file='scripts/loss.calc',params='{"watts":48,"eta":0.88}'),'6.55'),
]


def grade(case,result):
    key,_,tool,_,answer = case
    steps = result.get('steps',[])
    if (result.get('status')=='unverified' or not steps or any(s['status']=='error' for s in steps)
            or answer not in result['answer'].split('\n\n执行回执')[0]):
        return False
    for step in steps:
        if step['tool']!=tool:
            continue
        data = step['result']
        if key.startswith('match-') and data.get('matches') and data['matches'][0]['id']==answer:
            return True
        if key=='matrix' and answer in data.get('excerpt','') and data.get('member')=='hw-acceptance':
            return True
        if key=='loss' and data.get('skill')=='hw-power' and abs(data.get('value',0)-(48/0.88-48))<1e-8:
            return True
        if key=='budget' and abs(data.get('value',0)-(48/0.88-48))<0.005:
            return True
        if key=='file' and answer in data.get('excerpt',''):
            return True
        if key=='plan' and abs((data.get('power_budget') or {}).get('loss_limit_w',0)-(48/0.88-48))<0.005:
            return True
        if key=='skill' and any(r['id']==answer for r in data.get('matches',[])):
            return True
    return False


def evaluate(live=False,profile='',project=None,skills=False):
    cases = SKILL_CASES if skills else CASES
    report = dict(suite='Reda K9 v1' if skills else 'Reda C12 v1',suite_sha256=fingerprint(cases),
                  live=live,cases=[],passed=0)
    keys = []
    if skills:
        from reda.skill_engine.runtime import entries
        from reda.skill_engine.packages import builtin
        keys = [key for key,m,_,_ in entries('project') if m['name'] in ('hw-factory','hw-power')]
        report['versions'] = {k:v.digest for k,v in builtin().items()}
    profile_data = {}
    if live:
        settings = providers.settings()
        profile = profile or settings['active']
        if not profile or profile not in settings['profiles']:
            return dict(report,status='BLOCKED',reason='未配置可用模型')
        profile_data = providers.profile_fields(settings['profiles'][profile])
        from reda.model.profiles import has_credential
        if not has_credential(profile,profile_data) or profile_data['data_scope']!='full':
            return dict(report,status='BLOCKED',reason='需要已配置密钥和 full 工具范围')
        if not project or not (Path(project)/'.pipeline/P0.json').is_file():
            return dict(report,status='BLOCKED',reason='请用 --project 指定联网审批所属的 Reda 项目')
        report.update(profile=profile,model=profile_data['model'],protocol=profile_data['protocol'])
    for case in cases:
        key,question,tool,args,answer = case
        start = time.monotonic()
        with TemporaryDirectory(prefix='reda-eval-') as tmp:
            root = Path(tmp).resolve()
            stages.init(root)
            (root/'fixture.txt').write_bytes(b'batch: R48-B7')
            # Deliberately expose only tools needed by the suite. No dispatch or project changes.
            from reda.core.jsonio import store
            from reda.model.tool_registry import MASTER
            store(root/'.pipeline/extensions.json',{'project':dict(skills=keys,disabled=sorted(set(MASTER)-{c[2] for c in cases}))})
            replies = iter([json.dumps(dict(tool=tool,args=args)),answer])
            calls = []

            def infer(ctx,guide):
                if not live:
                    return dict(answer=next(replies))
                with security.session(Path(project).resolve(),'project'):
                    reply = providers.ask(profile,question,ctx,instructions=guide)
                calls.append(dict(provider=reply['provider'],model=reply['model'],usage=reply.get('usage')))
                return reply

            try:
                with security.session(root,'project'):
                    result = orchestrator.respond(root,'project',{},infer,None,
                        profile=dict(profile_data,max_tools=min(4,profile_data.get('max_tools',4))))
                ok = grade(case,result)
                row = dict(id=key,ok=ok,tools=[s['tool'] for s in result.get('steps',[])],requests=calls,
                           ms=round(1000*(time.monotonic()-start)))
                report['cases'].append(row)
                report['passed'] += int(ok)
            except (security.ApprovalRequired,security.AccessDenied) as exc:
                return dict(report,status='BLOCKED',reason=str(exc),case=key)
            except (ValueError,OSError) as exc:
                report['cases'].append(dict(id=key,ok=False,error=type(exc).__name__,requests=calls))
    return dict(report,status='PASS' if report['passed']==len(cases) else 'FAIL')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='使用已配置模型，可能产生费用')
    parser.add_argument('--skills',action='store_true',help='运行 N-09 技能评测')
    parser.add_argument('--profile',default='')
    parser.add_argument('--project',type=Path)
    args = parser.parse_args()
    if args.live:
        result = evaluate(**vars(args))
    else:
        with TemporaryDirectory() as tmp:
            os.environ['REDA_CONFIG_HOME'] = tmp
            result = evaluate(skills=args.skills)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return {'PASS':0,'FAIL':1,'BLOCKED':2}[result['status']]


if __name__=='__main__':
    raise SystemExit(main())

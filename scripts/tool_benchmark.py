"""python -B -m scripts.tool_benchmark --strict [--output new.json]"""
import argparse
import json
import os
import platform
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from reda.core.jsonio import load_json
from reda.pipeline import stages
from scripts.benchmark import ROOT, fingerprint
from scripts.tool_scenarios import HANDLERS, LAYOUT, REVIEW, Turn, pcb

CASES = ROOT/'tests/tool-cases-v1.json'
BASELINE = ROOT/'tests/tool-baseline-v1.json'
GROUPS = dict(S='工具选择',A='参数校验',D='并发调度',V='快照一致性',R='错误恢复',P='证据分页',C='上下文与预算',G='权限边界')


def engine_hash():
    return fingerprint(p for folder in ('reda','steps') for p in (ROOT/folder).rglob('*')
                       if p.suffix in ('.py','.js','.json'))


def suite_hash():
    return fingerprint([CASES,Path(__file__).resolve(),ROOT/'scripts/tool_scenarios.py',ROOT/'scripts/benchmark.py'])


def measure(key):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        project = root/'projects/demo'
        with patch.dict(os.environ,REDA_PROJECTS=str(project.parent),REDA_CONFIG_HOME=str(root/'config')):
            stages.init(project)
            (project/'demo.epcb2').write_text(pcb(),encoding='utf8')
            (project/LAYOUT).write_text('first')
            (project/REVIEW).parent.mkdir(exist_ok=True)
            (project/REVIEW).write_text('second')
            turn = Turn(project)
            actual = HANDLERS[key[0]](key,turn)
            return actual,turn.metrics


def grade(expected,actual):
    # JSON distinguishes a count of one from a boolean permission.
    return sorted(k for k in expected.keys() | actual.keys() if k not in actual or k not in expected
                  or json.dumps(expected[k],sort_keys=True)!=json.dumps(actual[k],sort_keys=True))


def run():
    suite,engine = suite_hash(),engine_hash()
    rows = load_json(CASES)
    if sorted(r[0] for r in rows)!=sorted(f'{group}{i}' for group in GROUPS for i in range(1,6)):
        raise ValueError('评测编号缺失或重复')
    results = {}
    for key,title,expected in rows:
        start = time.perf_counter()
        try:
            actual,metrics = measure(key)
            differences = grade(expected,actual)
        except Exception as exc:
            actual,metrics,differences = {'exception':type(exc).__name__,'detail':str(exc)[:180]}, {}, ['exception']
        results[key] = dict(title=title,expected=expected,actual=actual,metrics=metrics,
                            ms=round(1000*(time.perf_counter()-start),1),ok=not differences,differences=differences)
    if engine_hash()!=engine or suite_hash()!=suite:
        raise RuntimeError('评测期间代码发生变化，请重跑，不能记录混合版本')
    failed = [k for k,r in results.items() if not r['ok']]
    return dict(suite='Reda T8 v1',scope='合成工程、真实调度与本地协议转换；模型提议和写入异常为模拟，字符数不代表计费 Token',
                suite_sha256=suite,engine_sha256=engine,python=platform.python_version(),
                passed=len(results)-len(failed),failed=failed,cases=results)


def compare(report,baseline):
    current,prior = report['cases'],baseline['cases']
    if report['suite_sha256']!=baseline['suite_sha256'] or current.keys()!=prior.keys():
        raise ValueError('场景集或评测定义不同，不能直接比较')
    regressions,improvements = [],[]
    for key,row in current.items():
        old = prior[key]
        if grade(row['expected'],old['expected']):
            raise ValueError(f'{key} 预期不一致')
        now = grade(row['expected'],row['actual'])
        before = grade(old['expected'],old['actual'])
        if now and (set(now)-set(before) or grade(row['actual'],old['actual'])):
            regressions.append(key)
        elif before and not now:
            improvements.append(key)
    return dict(regressions=regressions,improvements=improvements)


def main(argv=None):
    parser = argparse.ArgumentParser(description='T8 工具调用专项评测，离线运行，不启动 EDA')
    parser.add_argument('--strict',action='store_true',help='任一项未达标即返回失败')
    parser.add_argument('--initial',action='store_true',help='独立采集，不比较基线')
    parser.add_argument('--output',type=Path,help='新建报告，不覆盖已有文件')
    args = parser.parse_args(argv)
    report = run()
    if not args.initial:
        report.update(compare(report,load_json(BASELINE)))
    if args.output:
        with args.output.open('x',encoding='utf8') as out:
            json.dump(report,out,ensure_ascii=False,indent=2)
            out.write('\n')
    for group,title in GROUPS.items():
        rows = [(k,r) for k,r in report['cases'].items() if k.startswith(group)]
        print(group,title,sum(r['ok'] for _,r in rows),'/',len(rows))
        for key,row in rows:
            if not row['ok']:
                print(key,row['title'],'预期',row['expected'],'实际',row['actual'])
    print('C1 八页累计工具历史',report['cases']['C1']['metrics'])
    print('符合预期',report['passed'],'/',len(report['cases']),'未达标',report['failed'])
    if not args.initial:
        print('新增回归',report['regressions'],'改善',report['improvements'])
    return int(bool(report.get('regressions') or ((args.strict or args.initial) and report['failed'])))


if __name__=='__main__':
    raise SystemExit(main())

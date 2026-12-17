"""Project-local observations. Recompute cards from their evidence before reuse."""
from contextlib import contextmanager
import os
from pathlib import Path
from reda.core.database import session as db_session
from zipfile import BadZipFile

from reda import delivery
from reda.core import security
from reda.references.catalog import fingerprint
from reda.skills.registry import require


@contextmanager
def _db(write):
    path = Path(os.environ.get('REDA_CONFIG_HOME') or Path.home()/'.reda')/'observations.sqlite3'
    if not write and not path.exists():
        yield None
        return
    with db_session(path,timeout=5) as db:
        if write:
            db.execute('''CREATE TABLE IF NOT EXISTS sources(
                project TEXT, digest TEXT, folder TEXT, prior TEXT, PRIMARY KEY(project,digest))''')
        yield db


def _derive(report,old):
    cards = []
    binding = report['binding']
    def add(stage,topic,kind,method,limit,evidence):
        card = dict(stage=stage,topic=topic,kind=kind,method=method,limit=limit,evidence=evidence,
                    snapshot=binding['snapshot'],verification=binding['verification'],authorized=False)
        cards.append(dict(card,id=fingerprint(card)))

    checks = report['checks']
    pins = checks['pins']
    if old is not None:
        previous = old['checks']['pins']
        require(old['project']==report['project'] and old['binding']['source']==binding['source'] and
                old['binding']['original']==binding['original'],'修复前后须基于同一项目的同一原工程快照')
        require(old['binding']['acceptance']==binding['acceptance'] and
                old['reference']['id']==report['reference']['id'] and
                old['binding']['snapshot']!=binding['snapshot'] and old['binding']['operation']!=binding['operation'],
                '前后记录须属于同一需求和参考的不同候选')
        require(previous['status']=='FAIL' and pins['status']=='PASS' and
                previous['enet_sha256']==pins['enet_sha256'] and not previous['material_conflicts'] and
                not pins['material_conflicts'] and not report['failures'], '无法证明同版网表引脚差异已消除')
        old_steps,new_steps = ([o['step'] for o in r['operations']] for r in (old,report))
        require(len(old_steps)==len(new_steps)==1 and old_steps[0]['op']==new_steps[0]['op']=='sync_pcb',
                '仅支持单次引脚同步前后对照')
        extra = {d['pin'] for d in previous['differences']}
        prior_pins = set(old_steps[0]['pins'])
        require(extra and not prior_pins.intersection(extra) and set(new_steps[0]['pins'])==prior_pins|extra,
                '同步范围与前次差异不一致')
        add('P4','网表漏同步复验','correction','同步后按独立网表逐脚比对，不只复核已指定的引脚。',
            '仅确认这两版的分网差异消失，不能证明铜箔导通、实测或制造合格。',
            dict(previous=old['binding']['verification'],enet=pins['enet_sha256'],added=sorted(extra)))
    if pins['status']=='FAIL':
        add('P4','网表引脚差异','failure','核查同一位号的所有引脚、料号和独立网表版本。',
            '已有铜箔或物料冲突时应人工处理。',dict(count=len(pins['differences']),enet=pins['enet_sha256']))
    if pins.get('material_conflicts'):
        add('P5','物料冲突','failure','独立比对 PCB 和网表中的料号与标称值。','不能只修复引脚。',
            dict(count=len(pins['material_conflicts'])))
    for key in ('drc','format','erc'):
        if checks[key]['status']=='FAIL':
            add('P8',key.upper()+' 检查失败','failure','修订后重新生成同版检查记录。','不要沿用旧版结论。',dict(check=key))
    if report['fabrication']['status']=='FAIL':
        add('P10','制造资料不完整','failure','重新核对 Gerber、BOM 和贴片坐标。','文件存在不等于可制造。',
            dict(kinds=[f['kind'] for f in report['fabrication']['files'] if not f['ok']]))
    if report['missing']:
        add('P10','交付证据缺口','gap','交付前按候选快照补齐未通过或缺失的证据。',
            '证据缺失不等于设计故障，不能据此放行。',dict(checks=report['missing']))
    tests = {item['id']:item for item in report['tests']}
    for row in report['sample']['readings']:
        test = tests[row['id']]
        add('P11',test['label']+'首件记录','sample_'+row['comparison'],test['method'],
            '仅为所附记录的比较，需人工核实原始数据与测试条件，不得外推至其他板。',
            dict(criterion=row['id'],comparison=row['comparison'],sha256=row['evidence']['sha256']))
    return cards


def inspect(project,folder,*,prior=None,check_format=False):
    current = delivery.check(project,folder,check_format=check_format)
    old = delivery.check(project,prior,check_format=check_format) if prior else None
    cards = _derive(current,old)
    digest = fingerprint([fingerprint(current),fingerprint(old),cards])
    return dict(schema='reda.learning.v1',digest=digest,cards=cards,authorized=False,scope='project_only')


def capture(project,folder,*,prior=None,check_format=False):
    result = inspect(project,folder,prior=prior,check_format=check_format)
    with delivery.scope(project,'project','H8 保存本项目观察',result['digest']) as root, _db(True) as db:
        security.checkpoint()
        saved = db.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?)',
                           (security.key(root),result['digest'],folder,prior)).rowcount
    return dict(result,inserted=bool(saved))


def find(project,query='',*,stage=None,check_format=False):
    require(isinstance(query,str) and len(query)<=160,'检索词过长')
    cards = {}
    stale = 0
    with delivery.scope(project,'analysis','H8 复核项目经验') as root:
        with _db(False) as db:
            rows = db.execute('SELECT digest,folder,prior FROM sources WHERE project=? ORDER BY rowid DESC LIMIT 21',
                              (security.key(root),)).fetchall() if db else []
        for digest,folder,prior in rows[:20]:
            security.checkpoint()
            try:
                result = inspect(root,folder,prior=prior,check_format=check_format)
                require(result['digest']==digest,'来源或经验规则已变化')
            except (security.AccessDenied,security.ApprovalRequired):
                raise
            except (OSError,ValueError,KeyError,AttributeError,TypeError,IndexError,OverflowError,RecursionError,BadZipFile):
                stale += 1
                continue
            for card in result['cards']:
                if stage and stage!=card['stage']:
                    continue
                if query.casefold() in ' '.join(card[k] for k in ('topic','method','kind','limit')).casefold():
                    cards.setdefault(card['id'],card)
    return dict(schema='reda.recall.v1',cards=list(cards.values())[:20],excluded=stale,
                limited=len(rows)>20 or len(cards)>20,authorized=False,scope='project_only')

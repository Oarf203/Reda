"""New citations must be acyclic. Historical cycles require an audited user decision."""
import json
import sqlite3
from unittest.mock import patch

from reda.core import security
from reda.core.database import session
from reda.engine.dashboard import dashboard
from reda.model import tool_registry
from reda.pipeline import shared, shared_drafts
from tests.workflow import test_ac_shared_drafts as fixtures


class Cycles(fixtures.ProjectCase):
    def setUp(self):
        super().setUp()
        self.publish('P0','REQ','5 V')
        self.publish('P3','POWER','5 V')
        self.cite('P3','REQ')

    def cite(self,stage,key,version=1):
        return self.act(stage,'cite_record',key=key,version=version,evidence='核对引用')

    def legacy(self,stage='P0',key='POWER'):
        # Existing project, created before the cycle check.
        with session(shared_drafts.database_path(self.project)) as db:
            db.execute('INSERT INTO refs VALUES(?,?,1,?)',(stage,key,'历史引用证据'))

    def change(self):
        cid = self.act('P6','request_change',key='REQ',version=1,value='3.3 V',reason='改版',evidence='v2')['id']
        self.decide(cid,True)
        return cid

    def parameters(self,stage='P0',key='POWER'):
        view = self.act('project')
        ref = next(r for r in view['reference_cycles'] if r['stage']==stage and r['key']==key)
        return dict(stage=stage,key=key,version=ref['version'],revision=view['reference_revision'],reason='反馈信息，无供电依赖')

    def resolve(self,params):
        return dashboard('resolve_cycle',self.project.name,'project',json.dumps(params))

    def test_parallel_citations_share_search_only_within_one_view(self):
        from reda.pipeline import shared_graph as graph
        heads = {str(i):dict(owner='P3') for i in range(30)}
        heads['REQ'] = dict(owner='P0')
        refs = [dict(stage='P0',key=str(i)) for i in range(30)]
        refs.insert(1,dict(stage='P3',key='REQ'))
        with session(shared_drafts.database_path(self.project)) as db, \
                patch.object(graph,'predecessors',wraps=graph.predecessors) as paths:
            view = graph.overview(db,heads,refs,[])
            self.assertEqual(paths.call_count,2)
            self.assertEqual([r['key'] for r in view['reference_cycles']],[r['key'] for r in refs])
            self.assertEqual(view['reference_cycles'][-1]['path'],'P0 —[29]→ P3 —[REQ]→ P0')
            del refs[1]
            self.assertNotIn('reference_cycles',graph.overview(db,heads,refs,[]))
            self.assertEqual(paths.call_count,3)

    def test_direct_and_indirect_cycles_report_path_without_writes(self):
        with self.assertRaisesRegex(ValueError,'自己的输出'):
            self.cite('P0','REQ')
        before = shared.status_revision(self.project)
        with self.assertRaisesRegex(ValueError,'循环.*P0.*POWER.*P3.*REQ.*P0'):
            self.cite('P0','POWER')
        self.assertEqual(shared.status_revision(self.project),before)
        self.publish('P4','SCH','图纸')
        self.cite('P4','POWER')
        with self.assertRaisesRegex(ValueError,'循环.*P0.*SCH.*P4.*POWER.*P3.*REQ.*P0'):
            self.cite('P0','SCH')
        self.assertEqual(self.act('P0')['dependencies'],[])
        self.assertNotIn('reference_cycles',self.act('project'))

    def test_historical_feedback_is_unlinked_without_signing_or_bypassing_the_chain(self):
        self.legacy()
        self.cite('P4','POWER')
        cid = self.change()
        self.cite('P3','REQ',2)
        view = self.act('project')
        self.assertEqual(len(view['reference_cycles']),2)
        self.assertNotIn('reference_cycles',self.act('P3'))
        ref = next(r for r in view['reference_cycles'] if r['stage']=='P0')
        with self.assertRaisesRegex(ValueError,'上游'):
            self.act('P3','review_output',key='REQ',id=cid,evidence='不能绕过')
        result = self.resolve(self.parameters())
        self.assertEqual(result['impact'],ref['impact'])
        self.assertEqual(result['impact'][0]['removed'],[['P0','POWER']])
        self.assertEqual(result['reference']['evidence'],'历史引用证据')
        after = self.act('project')
        self.assertNotIn('reference_cycles',after)
        self.assertEqual(after['resolved_cycles'],[result])
        change, = after['changes']
        self.assertEqual(change['reviews'],[])
        self.assertEqual(change['status'],'review')
        self.assertEqual(change['pending'],[['P3','REQ'],['P4','POWER']])
        with self.assertRaisesRegex(ValueError,'上游'):
            self.act('P4','review_output',key='POWER',id=cid,evidence='太早')
        with self.assertRaisesRegex(ValueError,'复核完成'):
            self.act('P6','resume_change',id=cid,evidence='太早')
        self.act('P3','review_output',key='REQ',id=cid,evidence='已核对新版预算')
        self.act('P4','review_output',key='POWER',id=cid,evidence='已核对原理图')
        with self.assertRaisesRegex(ValueError,'发起工序'):
            self.act('P3','resume_change',id=cid,evidence='无权恢复')
        self.assertEqual(self.act('P6','resume_change',id=cid,evidence='已核对')['status'],'closed')

    def test_old_three_stage_ring_keeps_alternative_path_and_existing_reviews(self):
        self.publish('P4','SCH','图纸')
        self.cite('P4','POWER')
        self.cite('P4','REQ')
        self.cite('P5','SCH')
        self.cite('P2','REQ')
        self.legacy('P0','SCH')
        cid = self.change()
        # The project had an independent, recorded review before migration.
        with session(shared_drafts.database_path(self.project)) as db:
            db.execute('INSERT INTO reviews VALUES(?,?,?,?)',(cid,'P2','REQ','原已复核'))
        self.resolve(self.parameters('P4','POWER'))
        view = self.act('project')
        self.assertEqual(len(view['reference_cycles']),2)
        self.resolve(self.parameters('P0','SCH'))
        c, = self.act('project')['changes']
        self.assertEqual(c['reviews'],[dict(stage='P2',key='REQ',evidence='原已复核')])
        self.assertEqual(c['pending'],[['P3','REQ'],['P4','REQ'],['P5','SCH']])
        self.assertIn(['P2','REQ'],c['affected'])
        with self.assertRaisesRegex(ValueError,'当前生效版本'):
            self.act('P3','review_output',key='REQ',id=cid,evidence='旧版')

    def test_only_human_can_remove_current_cycle_with_reason_and_matching_revision(self):
        self.legacy()
        args = self.parameters()
        self.assertNotIn('resolve_cycle',tool_registry.TOOLS)
        self.assertEqual(security.classify('resolve_cycle'),'archive')
        with self.assertRaises(security.AccessDenied):
            shared.operate(self.project,'P3','resolve_cycle',args)
        with security.session(self.project,'project'),self.assertRaises(security.AccessDenied):
            shared.operate(self.project,'project','resolve_cycle',args)
        for bad in (dict(version=True),dict(version=2),dict(reason=' '),dict(revision=-1)):
            with self.assertRaises(ValueError):
                self.resolve(dict(args,**bad))
        self.cite('P4','POWER')
        with self.assertRaisesRegex(ValueError,'刷新'):
            self.resolve(args)
        with self.assertRaisesRegex(ValueError,'只能解除'):
            self.resolve(dict(self.parameters(),stage='P4'))
        self.assertEqual(len(self.act('project')['reference_cycles']),2)

    def test_unlink_and_review_recalculation_roll_back_with_the_audit(self):
        self.legacy()
        self.change()
        before = self.act('project')
        with session(shared_drafts.database_path(self.project)) as db:
            db.execute("""CREATE TRIGGER refuse_event BEFORE INSERT ON events
                WHEN NEW.action='resolve_cycle' BEGIN SELECT RAISE(ABORT,'offline'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.resolve(self.parameters())
        self.assertEqual(self.act('project'),before)

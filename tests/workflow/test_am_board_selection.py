"""AM-13. Select only a currently verified, visible version for read-only views."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reda.core.jsonio import store, load_json
from reda.engine import operations, project_view
from reda.model import stage_tools
from reda.model.pages import Pages
from reda.ops import workspace, canvas
from reda.pipeline import stages
from tests.agent.test_pages import board
from tests.workflow import test_ai_board_evidence as fixture


class BoardSelection(unittest.TestCase):
    def setUp(self):
        self.c = c = fixture.SameBoard()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.p = c.p
        c.board.write_text(board(2),encoding='utf8')
        c.refs.update(pcb_sha256=fixture.sha(c.board.read_bytes()))
        c.route.write_text('route\n<!-- reda-board '+json.dumps(c.refs)+' -->')
        store(c.drc,dict(c.raw,**c.refs))
        self.other = self.p/'engineering'/'old'/'pcb'/'same.epcb2'
        self.other.parent.mkdir(parents=True)
        self.other.write_bytes(c.board.read_bytes())
        self.old = self.other.relative_to(self.p).as_posix()
        self.key = c.refs['board_file']

    def selection(self):
        return project_view.overview(self.p)['board_selection']

    def test_verified_schematic_is_a_baseline_not_a_routing_result(self):
        from tests.eda import test_ac15_16_schematic as eda
        e = eda.Native()
        self.addCleanup(e.doCleanups)
        e.setUp()
        result = e.build()
        self.assertEqual(stages.run(e.root,'P4')['status'],'passed')
        info = project_view.overview(e.root)['board_selection']
        self.assertEqual(info.get('role'),'schematic',info)
        self.assertEqual(info['versions'][0]['manifest'],result['manifest'])
        snap = workspace.EngineeringSnapshot(e.root)
        self.assertIn('current',snap.selection('P6'))
        self.assertNotIn('current',snap.selection('P8'))
        self.assertNotIn('board',canvas.handle(e.root,'P8','canvas_view',{}))
        view = stage_tools.execute(e.root,'P8','board_query',dict(query='R1'),snapshot=snap,pages=Pages())
        self.assertIn('select',view)
        self.assertFalse(snap.boards)
        (e.root/'design.json').write_text('{}')
        with self.assertRaises(workspace.SnapshotChanged):
            snap.validate()

    def test_revoked_read_does_not_expose_verified_choice(self):
        self.c.submit('P7')
        snap = workspace.EngineeringSnapshot(self.p)
        with patch('reda.core.security.denied_actions',return_value={'read'}):
            self.assertNotIn('current',snap.selection('P8'))
        self.assertFalse(snap.selections)

    def test_hidden_copies_are_never_walked_or_retrieved(self):
        real = self.p/'engineering'/'old'/'old.eprj3'
        real.write_text('{}')
        for folder in ['.local','history/.LoCAL','history/NATIVE-attempts','.git','.pipeline/tmp','.reda']:
            path = self.p/folder/'old'
            path.mkdir(parents=True)
            (path/'old.eprj3').write_text('{}')
            (path/'x.epcb2').write_text('bad')
        snapshot = workspace.EngineeringSnapshot(self.p)
        self.assertEqual(set(snapshot.board_files()),{self.old,self.key})
        self.assertEqual([Path(p) for p in project_view.native_projects(self.p)],[real.relative_to(self.p)])
        self.assertEqual(operations.doctor(self.p)['工程清单'],[real.relative_to(self.p).as_posix()])
        with self.assertRaises(workspace.UnknownBoard):
            snapshot.drawing('.local/old/x.epcb2')
        with patch('reda.core.paths.linked',side_effect=lambda p:p.name=='old'):
            self.assertEqual(workspace.EngineeringSnapshot(self.p).board_files(),[self.key])
            self.assertFalse(project_view.native_projects(self.p))

    def test_unreviewed_and_forged_outputs_never_select_one_of_equal_boards(self):
        self.assertEqual(self.selection()['status'],'manual')
        # A file name by itself is not evidence that the second drawing supersedes the first.
        name = 'G-0123456789abcdef'
        hint = self.p/'engineering'/name/'pcb'/'PCB1.epcb2'
        hint.parent.mkdir(parents=True)
        hint.write_bytes(self.other.read_bytes())
        store(self.p/'native-schematic.json',dict(name=name))
        self.assertNotIn('board',canvas.drawing(self.p))
        hint.unlink()
        self.assertNotIn('board',canvas.drawing(self.p))
        self.assertEqual(len(workspace.index(self.p)['boards']),2)
        state = self.p/'.pipeline/P7.json'
        store(state,dict(id='P7',status='passed',evidence=dict(self.c.refs,status='pass',reviewer='Fake'),
                         artifacts={self.key:self.c.refs['pcb_sha256']}))
        self.assertEqual(self.selection()['status'],'stale')
        self.assertNotIn('current',self.selection())

    def test_same_sha_distinct_files_select_by_signed_path_and_preserve_explicit_query(self):
        self.c.submit('P7')
        self.assertEqual(stages.run(self.p,'P8')['status'],'passed')
        info = self.selection()
        self.assertEqual((info['status'],info['current']),('verified',self.key))
        self.assertEqual(info['versions'][0]['stages'],['P7','P8'])
        self.assertEqual(canvas.drawing(self.p)['board']['file'],self.key)
        snap = workspace.EngineeringSnapshot(self.p)
        def query(**args):
            return stage_tools.execute(self.p,'P8','board_query',args,snapshot=snap,pages=Pages())
        data = query(query='J0')
        self.assertEqual([x['file'] for x in data['boards']],[self.key])
        self.assertEqual(data['selection']['role'],'routed')
        self.assertEqual(query(query='J0',board_file=self.old)['boards'][0]['file'],self.old)
        self.assertEqual(len(workspace.index(self.p)['boards']),2)
        snap.validate()
        self.c.route.write_text('outdated')
        with self.assertRaises(workspace.SnapshotChanged):
            snap.validate()
        self.assertEqual(self.selection()['status'],'stale')
        view = canvas.drawing(self.p)
        self.assertNotIn('board',view)
        self.assertEqual(set(view['files']),{self.key,self.old})
        self.assertEqual(canvas.drawing(self.p,self.old)['board']['file'],self.old)

    def test_mismatched_drc_cannot_redirect_a_verified_route(self):
        self.c.submit('P7')
        stages.run(self.p,'P8')
        state = self.p/'.pipeline/P8.json'
        row = load_json(state)
        row['evidence']['board_file'] = self.old
        row['artifacts'][self.old] = self.c.refs['pcb_sha256']
        store(state,row)
        self.assertIn(self.selection()['status'],('stale','conflict'))
        self.assertNotIn('board',canvas.drawing(self.p))
        snap = workspace.EngineeringSnapshot(self.p)
        data = stage_tools.execute(self.p,'P8','board_query',dict(query='J0'),snapshot=snap,pages=Pages())
        self.assertIn('select',data)
        self.assertFalse(snap.boards)

    def test_layout_signoff_covers_board_changes_and_ignores_private_copies(self):
        from reda.pipeline import human_review
        store(self.p/'.pipeline/P6.json',dict(id='P6',status='pending'))
        hidden = self.p/'.local'/'hidden.epcb2'
        hidden.parent.mkdir()
        hidden.write_bytes(self.other.read_bytes())
        layout = self.p/'placement.json'
        for file in ('.local/hidden.epcb2','missing.epcb2'):
            store(layout,dict(max_decoupling_mm=1.2,board_file=file,pcb_sha256=self.c.refs['pcb_sha256']))
            with self.assertRaises(ValueError):
                human_review.preview(self.p,'P6')
        store(layout,dict(max_decoupling_mm=1.2,board_file=self.old,pcb_sha256=self.c.refs['pcb_sha256']))
        preview = human_review.preview(self.p,'P6')
        self.other.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            human_review.submit(self.p,'P6',dict(reviewer='QA',approved=True,revision=preview['revision']))
        self.assertFalse((self.p/'reviews/P6.json').exists())

    def test_legacy_placement_hash_and_bound_routing_are_different_roles(self):
        for key in ('P6','P7'):
            store(self.p/f'.pipeline/{key}.json',dict(id=key,status='pending'))
        store(self.p/'placement.json',dict(max_decoupling_mm=1.2,board_file=self.old,pcb_sha256=self.c.refs['pcb_sha256']))
        row = self.c.submit('P6')
        self.assertEqual(row['artifacts'][self.old],self.c.refs['pcb_sha256'])
        for key in ('pcb_sha256','board_file'):
            del row['evidence'][key]
        del row['artifacts'][self.old]
        store(self.p/'.pipeline/P6.json',row)
        self.assertEqual(self.selection()['current'],self.old)
        self.c.submit('P7')
        info = self.selection()
        self.assertEqual(info['current'],self.key)
        self.assertEqual({v['role'] for v in info['versions']},{'routed','layout'})
        self.assertEqual(canvas.handle(self.p,'P6','canvas_view',{})['board']['file'],self.old)
        self.assertEqual(canvas.handle(self.p,'P8','canvas_view',{})['board']['file'],self.key)
        self.assertNotIn('board',canvas.handle(self.p,'P4','canvas_view',{}))
        self.assertEqual(info['by_stage']['P6'],'layout')
        self.assertEqual(info['by_stage']['P8'],'routed')
        self.assertIsNone(info['by_stage']['P4'])
        snap = workspace.EngineeringSnapshot(self.p)
        result = stage_tools.execute(self.p,'P6','board_query',dict(query='J0'),snapshot=snap,pages=Pages())
        self.assertEqual(result['boards'][0]['file'],self.old)
        self.other.write_bytes(b'changed')
        self.assertEqual(self.selection()['status'],'stale')

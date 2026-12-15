import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.ops import driver, workspace
from reda.pipeline import stages


class Canvas(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'config'),REDA_PROJECTS=str(root)))
        self.project = root/'demo'
        stages.init(self.project)
        self.board = self.project/'engineering/a'
        (self.board/'pcb').mkdir(parents=True)
        (self.board/'sch').mkdir()
        (self.board/'a.eprj3').write_text('{"format":"folder"}')
        self.pcb = self.board/'pcb/board.epcb2'
        def write(path,kind,uid,meta,parts):
            rows = [('DOCHEAD','',dict(docType=kind,uuid=uid)),('META','',meta)]
            if parts:
                rows.extend([('COMPONENT','part'+uid,dict(x=20,y=30,angle=0,layerId=1)),
                             ('ATTR','ref',dict(key='Designator',value='R1',parentId='part'+uid)),
                             ('ATTR','inst',dict(key='Unique ID',value='same',parentId='part'+uid))])
            path.write_text(''.join(json.dumps(dict(type=t,id=i))+'||'+json.dumps(b)+'|\n' for t,i,b in rows))
        write(self.pcb,'PCB','pcb',dict(board='b'),True)
        write(self.board/'sch/s.ecfg','SCH','sch',dict(board='b'),False)
        write(self.board/'sch/a.esch2','SCH_PAGE','page',dict(schematic='sch'),True)
        self.model = self.call('view')
        self.params = dict(board_file=self.model['board']['file'],snapshot=self.model['board']['snapshot'],document='pcb')
        self.enterContext(patch('reda.ops.canvas_bridge.tempfile.mkdtemp',side_effect=self.scratch))

    def scratch(self,**kwargs):
        folder = self.project.parent/'reda-view-test'
        folder.mkdir()
        return str(folder)

    def call(self,action,**params):
        return dashboard('canvas_'+action,'demo','project',json.dumps(params))

    def editor(self,command,*args,**kwargs):
        if command=='open':
            self.assertNotEqual(args[-1],self.board/'a.eprj3')
            self.opened = args[-1]
            self.assertEqual((args[-1].parent/'pcb/board.epcb2').read_bytes(),self.pcb.read_bytes())
            return dict(path=str(args[-1]),sessionId='ours')
        self.assertIn('ours',args)
        if command=='session':
            self.assertEqual(args,('close','--session','ours','--destroy'))
            return True
        data = json.loads(args[args.index('--args')+1])
        image = base64.b64encode(b'\x89PNG\r\n\x1a\n'+bytes(8)+b'\0\0\0\1'*2).decode()
        return dict(project='unique',document=data['document'] or 'page',png=image,
                    selected=[data['primitive'] or 'partpage','unknown'])

    def test_link_and_stale_view(self):
        self.assertEqual(self.model['parts'][0]['peerObject'],'partpage')
        page = self.call('view',**dict(self.params,document='page'))
        self.assertEqual(page['parts'][0]['peerObject'],'partpcb')
        self.assertEqual(page['parts'][0]['x'],20)
        self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
        with self.assertRaises(workspace.SnapshotChanged):
            self.call('view',**self.params)

    def test_locked_index_is_optional_but_source_hash_is_required(self):
        cache=self.project/'.pipeline/boards'
        self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
        digest=driver.sha(self.pcb)
        before=set(cache.iterdir())
        with patch('reda.core.jsonio.os.replace',side_effect=PermissionError('occupied')):
            data,hit=workspace._read_index(cache,self.pcb,digest)
            self.assertFalse(hit)
            self.assertEqual(data['parts'][0]['ref'],'R1')
            self.assertEqual(set(cache.iterdir()),before)
            self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
            with self.assertRaises(workspace.SnapshotChanged):
                workspace._read_index(cache,self.pcb,digest)

    def test_roundtrip(self):
        with patch.object(driver,'call',side_effect=self.editor) as cli:
            conn = self.call('connect',**self.params)['connection']
            frame = self.call('locate',connection=conn,document='pcb',primitive='partpcb')
            self.assertEqual(frame['selected'],['partpcb'])
            self.assertEqual(self.call('sync',connection=conn)['selected'],['partpage'])
            count = cli.call_count
            for doc,obj in [('other','partpcb'),('pcb','partpage')]:
                with self.assertRaises(ValueError):
                    self.call('locate',connection=conn,document=doc,primitive=obj)
            self.assertEqual(cli.call_count,count)
            self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
            with self.assertRaises(workspace.SnapshotChanged):
                self.call('sync',connection=conn)
            self.assertEqual(cli.call_count,count)
            self.call('disconnect',connection=conn)
            self.assertFalse(self.opened.exists())
            with self.assertRaises(ValueError):
                self.call('sync',connection=conn)

    def test_do_not_remove_modified_copy(self):
        with patch.object(driver,'call',side_effect=self.editor):
            conn = self.call('connect',**self.params)['connection']
            self.opened.write_text('changed')
            with self.assertRaisesRegex(ValueError,'临时画布副本已变化'):
                self.call('sync',connection=conn)
            self.call('disconnect',connection=conn)
            self.assertEqual(self.opened.read_text(),'changed')

    def test_connect_failed_before_editor_started(self):
        with patch.object(driver,'call',side_effect=FileNotFoundError('missing CLI')):
            with self.assertRaises(FileNotFoundError):
                self.call('connect',**self.params)
        self.assertFalse((self.project.parent/'reda-view-test').exists())
        self.assertTrue(self.pcb.is_file())

    def test_close_view_window_on_failed_first_frame(self):
        with patch.object(driver,'call',side_effect=self.editor) as cli, \
             patch('reda.ops.canvas_bridge._frame',side_effect=ValueError('no frame')):
            with self.assertRaisesRegex(ValueError,'no frame'):
                self.call('connect',**self.params)
            cli.assert_called_with('session','close','--session','ours','--destroy')
        self.assertFalse(self.opened.exists())

    def test_unconfirmed_session_is_never_destroyed(self):
        with patch.object(driver,'call',return_value=dict(path=str(self.pcb),sessionId='foreign')) as cli:
            with self.assertRaisesRegex(ValueError,'未确认打开'):
                self.call('connect',**self.params)
            self.assertEqual(cli.call_count,1)

    def test_preserve_added_file(self):
        with patch.object(driver,'call',side_effect=self.editor):
            conn = self.call('connect',**self.params)['connection']
            extra = self.opened.parent/'notes.txt'
            extra.write_text('added')
            result = self.call('disconnect',connection=conn)
            self.assertEqual(result['retained'],str(self.opened))
            self.assertEqual(extra.read_text(),'added')
            self.assertTrue(self.opened.exists())

    def test_boundaries(self):
        with patch.object(driver,'call') as cli:
            with self.assertRaises(ValueError):
                self.call('view',board_file='../board.epcb2')
            with self.assertRaises(ValueError):
                self.call('connect',**self.params,code='untrusted')
            with self.assertRaises(ValueError):
                self.call('sync',connection='0'*32)
            security.manage(self.project,'project','security_policy',dict(mode='read'))
            with self.assertRaises(security.AccessDenied):
                self.call('connect',**self.params)
            cli.assert_not_called()

    def test_inspector_reuse_and_stale_source(self):
        import shutil
        from reda.ops import workbench
        other=self.project.parent/'other'
        stages.init(other)
        shutil.copytree(self.board,other/'engineering/a')
        def inspect(action,payload):
            return dashboard(action,'demo','project',json.dumps(payload))
        source={'file':self.params['board_file'],'snapshot':self.params['snapshot']}
        ir=inspect('design_model',source)
        self.assertIn('R1',ir['bom'])
        self.assertIn('agents',inspect('workbench_status',{}))
        item=dict(source,document='page',object='partpage',ref='R1')
        index=workspace.EngineeringSnapshot(self.project)
        self.assertTrue(workbench.citation(index,item)['linked'])
        with self.assertRaises(ValueError):
            workbench.citation(index,dict(item,object='partpcb'))
        with self.assertRaises(workspace.SnapshotChanged):
            workbench.citation(index,dict(item,snapshot='old'))
        args=dict(target=source,source=source,project='other',
                  left={'refs':['R1']},right={'refs':['R1']},connections=[],versions=[ir['snapshot']]*2)
        with self.assertRaises(ValueError):
            inspect('reuse_plan',dict(args,project='../other'))
        plan=inspect('reuse_plan',args)
        self.assertEqual(plan['check']['status'],'BLOCKED')
        self.assertNotIn('design',plan['check'])
        self.assertFalse(plan['authorized'])
        with self.assertRaises(ValueError):
            inspect('reuse_save',dict(args,id='bad'))
        saved=inspect('reuse_save',dict(args,id=plan['id']))
        self.assertTrue((self.project/saved['file']).is_file())
        self.assertFalse((other/'reuse').exists())
        allowed=dict(args,left=dict(refs=['R1'],license='owned'),right=dict(refs=['R1'],license='MIT'))
        unproved=inspect('reuse_plan',allowed)
        self.assertIn(unproved['check']['status'],('UNVERIFIED','BLOCKED'))
        self.assertNotIn('design',unproved['check'])
        with self.assertRaises(ValueError):
            inspect('reuse_save',dict(allowed,id=plan['id']))
        pcb=other/source['file']
        pcb.write_bytes(pcb.read_bytes()+b'\n')
        with self.assertRaises(workspace.SnapshotChanged):
            inspect('reuse_save',dict(args,id=plan['id']))

    def test_session_listing_and_3d(self):
        def editor(command,*args,**kwargs):
            result=self.editor(command,*args,**kwargs)
            if command=='invoke' and json.loads(args[args.index('--args')+1]).get('preview'):
                result.update(preview=True)
            return result
        with patch.object(driver,'call',side_effect=editor):
            conn=self.call('connect',**self.params)['connection']
            sessions=self.call('sessions')['sessions']
            self.assertEqual(sessions[0]['connection'],conn)
            self.assertNotIn('sid',sessions[0])
            self.assertTrue(self.call('3d',connection=conn)['preview'])
            self.call('disconnect',connection=conn)
            self.assertEqual(self.call('sessions')['sessions'],[])

    def test_exit_releases_only_this_shell(self):
        from reda.ops.canvas_bridge import close_owned
        with patch.dict(os.environ,REDA_VIEW_OWNER='42-100'),patch.object(driver,'call',side_effect=self.editor):
            self.call('connect',**self.params)
            close_owned('42-101')
            self.assertTrue(self.opened.exists())
            close_owned('42-100')
            self.assertFalse(self.opened.exists())
            self.assertFalse(self.call('sessions')['sessions'])

    def test_recover_registration_after_interrupted_open(self):
        from reda.ops import canvas_bridge
        with patch.dict(os.environ,REDA_VIEW_OWNER='42-100'),patch.object(driver,'call',side_effect=self.editor):
            with patch.object(canvas_bridge,'_frame',side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    self.call('connect',**self.params)
            with patch.dict(os.environ,REDA_VIEW_OWNER='43-101'):
                item,=self.call('sessions')['sessions']
                self.assertFalse(item['current'])
                self.assertNotIn('path',item)
                self.call('disconnect',connection=item['connection'])
            self.assertFalse(self.opened.exists())

    def test_one_off_provider(self):
        from reda.model import conversations
        config={'active':'base','profiles':{'base':{},'other':{}}}
        def respond(project,stage,context,infer,*args,**kwargs):
            return infer(context,'')
        with patch('reda.model.providers.settings',return_value=config), \
             patch('reda.model.orchestrator.respond',side_effect=respond), \
             patch('reda.model.providers.ask',return_value=dict(answer='ok',model='test',provider='other')) as ask:
            payload=dict(provider='base',once='other',question='test')
            conversations.handle(self.project,'project','ask',payload)
            self.assertEqual(ask.call_args.args[0],'other')
            self.assertEqual(conversations.handle(self.project,'project','thread',{})['agent']['effective'],'base')
            with self.assertRaises(ValueError):
                conversations.handle(self.project,'project','ask',dict(payload,once='unknown'))
            with self.assertRaises(ValueError):
                conversations.handle(self.project,'project','ask',dict(payload,provider='wrong'))
            self.assertEqual(ask.call_count,1)


class NativeCanvas(unittest.TestCase):
    def assert_rendered(self,frame):
        raw = base64.b64decode(frame['png'],validate=True)
        compressed = bytearray()
        offset = 8
        while offset<len(raw):
            size = int.from_bytes(raw[offset:offset+4],'big')
            if raw[offset+4:offset+8]==b'IDAT':
                compressed.extend(raw[offset+8:offset+8+size])
            offset += 12+size
        pixels = zlib.decompress(compressed)
        height = int.from_bytes(raw[20:24],'big')
        stride = len(pixels)//height
        self.assertTrue(any(any(pixels[i+1:i+stride]) for i in range(0,len(pixels),stride)),
                        f"Empty native frame for {frame['document']}, {len(raw)} bytes")

    @unittest.skipUnless(os.environ.get('REDA_CANVAS_SMOKE')=='1','requires local LCEDA and a visible temporary window')
    def test_native(self):
        source = Path(__file__).resolve().parents[1]/'hardware/BREATH-555-R3/BREATH-555-R3'
        manifest, = source.glob('*.eprj3')
        def hashes():
            return {p:driver.sha(p) for p in source.rglob('*') if p.is_file()}
        before = hashes()
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,REDA_PROJECTS=folder,
                REDA_CONFIG_HOME=folder+'/config',HTTP_PROXY='http://127.0.0.1:1',HTTPS_PROXY='http://127.0.0.1:1',
                NO_PROXY='127.0.0.1,localhost'):
            project = Path(folder).resolve()/'demo'
            stages.init(project)
            workspace.adopt(project,manifest)
            def call(action,**args):
                return dashboard('canvas_'+action,'demo','project',json.dumps(args))
            model = call('view')
            part = next(p for p in model['parts'] if p.get('peer'))
            frame = call('connect',board_file=model['board']['file'],snapshot=model['board']['snapshot'],
                         document=model['document']['id'])
            conn = frame['connection']
            try:
                for doc,obj in [(frame['document'],part['object']),(part['peer'],part['peerObject'])]:
                    result = call('locate',connection=conn,document=doc,primitive=obj)
                    self.assertIn(obj,result['selected'])
                    self.assertGreater(len(result['png']),1000)
                    self.assert_rendered(result)
                    synced = call('sync',connection=conn)
                    self.assertIn(obj,synced['selected'])
                    self.assert_rendered(synced)
                    print('native',doc,part['ref'],len(result['png']))
                self.assertTrue(call('3d',connection=conn)['preview'])
            finally:
                call('disconnect',connection=conn)
                self.assertEqual(before,hashes())

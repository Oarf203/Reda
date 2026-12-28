import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.jsonio import store
from reda.hardware_ir import edit,read
from reda.hardware_ir.document import Document
from reda.hardware_ir.service import execute
from reda.pipeline import stages
from reda.references import analysis
from reda.references.catalog import Candidate, fingerprint, sha


def document(kind,parts):
    rows = []
    def record(tag,ident,**body):
        head = dict(type=tag,id=ident,ticket=len(rows)+1)
        rows.append(json.dumps(head)+'||'+json.dumps(body)+'|')
    record('DOCHEAD','doc',docType=kind,uuid='test')
    for n,(ref,props) in enumerate(parts.items()):
        key = 'part'+ref
        record('COMPONENT',key,x=n*50,y=0,angle=0,layerId=1)
        for k,v in props['props'].items():
            record('ATTR',key+k,parentId=key,key=k,value=v)
        if kind=='PCB':
            for pin,p in props['pinInfoMap'].items():
                record('PAD_NET',json.dumps(['PAD_NET',key,pin,'pad'+pin]),padNet=p['net'])
    if kind=='SCH_PAGE':
        record('WIRE','wire')
        record('LINE','line',lineGroup='wire',startX=0,startY=0,endX=10,endY=0)
        record('ATTR','label',parentId='wire',key='NET',value='VCC',x=0,y=0)
    return '\n'.join(rows)+'\n'


class NativeEnds(unittest.TestCase):
    head = b'\xef\xbb\xbf{"type":"DOCHEAD","id":"PCB"}||{"docType":"PCB"}|\n'
    line = b'{"type":"LINE","id":"l"}||{"width":3}'
    copper = b'{"type":"POURED","id":"p"}||{"pourFill":[1]}'

    def test_native_final_pour_is_delimited_before_an_append(self):
        for end in (b'',b'\n',b'\r\n'):
            raw = self.head+self.line+b'|\n'+self.copper+end
            doc = Document(raw,'PCB')
            self.assertEqual(doc.render(),raw)
            doc.append('VIA',dict(viaDiameter=20))
            rendered = doc.render()
            self.assertIn(self.copper+b'|\n',rendered)
            self.assertTrue(rendered.endswith(b'{"viaDiameter":20}'))
            self.assertEqual(Document(rendered,'PCB').render(),rendered)
            self.assertEqual(rendered,doc.render())

    def test_native_last_edit_removal_and_legacy_terminator(self):
        doc = Document(self.head+self.copper+b'|\n'+self.line,'PCB')
        doc.get('LINE','l')['width'] = 4
        self.assertTrue(doc.render().endswith(b'{"width":4}'))
        doc.remove('LINE','l')
        self.assertEqual(doc.render(),self.head+self.copper)
        for tail in (b'|\n',b'|\n{"type":"DOCHEAD","id":"x"}||{"docType":"FOOTPRINT"}'):
            doc = Document(self.head+self.line+tail,'PCB')
            doc.get('LINE','l')['width'] = 5
            self.assertTrue(doc.render().endswith(b'{"width":5}'+tail))


class Hardware(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.project = root/'demo'
        env = patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'config'))
        env.start()
        self.addCleanup(env.stop)
        stages.init(self.project)
        self.folder = self.project/'engineering/board'
        (self.folder/'pcb').mkdir(parents=True)
        (self.folder/'sch').mkdir()
        self.source = 'engineering/board/board.eprj3'
        store(self.project/self.source,dict(format='folder',name='board'))
        self.parts = {}
        for ref,value,nets in [('R1','10k',['VCC','MID']),('R2','5k',['MID','GND']),
                                ('R3','5k',['VCC','GND'])]:
            props = {'Designator':ref,'Value':value,'Device':'dev'+ref,'Unique ID':'id'+ref,
                     'Manufacturer Part':'part'+ref,'Footprint':'0805','Supplier Footprint':'0805'}
            self.parts[ref]=dict(props=props,pinInfoMap={str(i):dict(net=n) for i,n in enumerate(nets,1)})
        self.pcb = self.folder/'pcb/test.epcb2'
        self.sheet = self.folder/'sch/test.esch2'
        self.pcb.write_text(document('PCB',self.parts),encoding='utf8')
        self.sheet.write_text(document('SCH_PAGE',self.parts),encoding='utf8')
        self.enet = self.folder/'board.enet.json'
        store(self.enet,dict(components=self.parts))
        self.bom = self.folder/'BOM.csv'
        self.bom.write_text('Designator,MPN,Value\nR1,partR1,10k\nR2,partR2,5k\nR3,partR3,5k\n')
        self.ir = read(self.project,self.source)
        self.base = dict(source=self.source,snapshot=self.ir['snapshot'])

    def call(self,operation,**args):
        return execute(self.project,operation,args)

    def test_parse_once_per_revision(self):
        from reda.checks import schematic
        from reda.ops import parse_eprj3
        with patch.object(parse_eprj3,'read_pcb',wraps=parse_eprj3.read_pcb) as pcb, \
             patch.object(schematic,'read_pages',wraps=schematic.read_pages) as pages:
            self.assertEqual(read(self.project,self.source),self.ir)
            self.assertEqual((pcb.call_count,pages.call_count),(1,1))

    def test_scoped_revision_cache(self):
        from reda.hardware_ir import read_scope
        from reda.ops import parse_eprj3
        with patch.object(parse_eprj3,'read_pcb',wraps=parse_eprj3.read_pcb) as pcb, read_scope():
            read(self.project,self.source)['components'].clear()
            self.assertEqual(read(self.project,self.source),self.ir)
            self.assertEqual(pcb.call_count,1)
            self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
            self.assertNotEqual(read(self.project,self.source)['snapshot'],self.ir['snapshot'])
            self.assertEqual(pcb.call_count,2)
            self.pcb.with_name('second.epcb2').write_bytes(self.pcb.read_bytes())
            with self.assertRaisesRegex(ValueError,'唯一PCB'):
                read(self.project,self.source)

    def test_model(self):
        self.assertEqual(self.ir['nets']['MID'],['R1.2','R2.1'])
        self.assertEqual(self.ir['baseline']['failures'],[])
        self.assertEqual(self.ir['bom']['R2']['value'],'5k')
        self.assertEqual(self.ir['links'][0]['status'],'matched')
        self.assertTrue(self.call('analyze_modules',source=self.source)['modules'])
        result = subprocess.run([sys.executable,'-B','-m','reda.hardware_ir','inspect_hardware',
                                 '--project',self.project,'--source',self.source],capture_output=True)
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertEqual(json.loads(result.stdout)['snapshot'],self.base['snapshot'])
        self.assertEqual(self.call('verify_design',source=self.source,snapshot='old')['status'],'BLOCKED')

    def test_unpublished_validation_error_leaves_no_pending(self):
        from reda.ops.edit_journal import pending
        with patch.object(edit.Revision,'verify',side_effect=ValueError('preflight')):
            with self.assertRaisesRegex(ValueError,'preflight'):
                self.call('apply',**self.base,steps=[dict(op='place_components',ref='R2',x=41,y=27)])
        self.assertEqual(pending(self.project),[])

    def test_failed_receipt_blocks_direct_retry(self):
        from reda.ops.edit_journal import pending, PendingEdit
        args = dict(self.base,steps=[dict(op='place_components',ref='R2',x=41,y=27)])
        save = edit.Index.save
        def fail(index,kind,*values):
            if kind=='edit':
                raise OSError('receipt unavailable')
            return save(index,kind,*values)
        with patch.object(edit.Index,'save',fail),self.assertRaises(PendingEdit):
            self.call('apply',**args)
        self.assertEqual(len(pending(self.project)),1)
        with self.assertRaises(PendingEdit):
            self.call('apply',**args)
        self.assertEqual(len(list((self.project/'candidates').rglob('*.eprj3'))),1)

    def test_edit_replay_restore(self):
        steps = [dict(op='set_value',ref='R2',value='6k'),dict(op='replace_component',ref='R1',donor='R3'),
                 dict(op='place_components',ref='R2',x=41,y=27),
                 dict(op='edit_schematic',file='sch/test.esch2',net='VCC',points=[[10,0],[20,0]]),
                 dict(op='route_pcb',net='VCC',layer=1,width=8,points=[[0,1],[10,1],[20,11]])]
        preview = self.call('preview',**self.base,steps=steps)
        self.assertFalse(preview['authorized'])
        receipt = self.call('apply',**self.base,steps=steps)
        revised = read(self.project,receipt['source'])
        self.assertEqual(revised['components']['R1']['mpn'],'partR3')
        self.assertEqual(revised['components']['R2']['placement']['x'],41)
        self.assertEqual(revised['bom']['R2']['value'],'6k')
        self.assertEqual(revised['pages'][0]['audit']['counts']['segments'],2)
        self.assertEqual(len(revised['geometry']['pcb/test.epcb2']),2)
        self.assertEqual(len(receipt['delta']['geometry']),2)
        self.assertEqual(revised['baseline']['failures'],[])
        self.assertEqual(read(self.project,self.source),self.ir)
        self.assertTrue(self.call('apply',**self.base,steps=steps)['replayed'])
        restored = self.call('restore',recovery=receipt['recovery'])
        self.assertEqual(restored['snapshot'],self.base['snapshot'])
        self.assertFalse(self.call('compare_design',source=self.source,candidate=restored['source'])['delta']['files'])

    def test_tombstones_preserved(self):
        old = '{"type":"LINE","id":"old","ticket":100}||{"netName":"MID"}|\n'
        deleted = '{"type":"LINE","id":"old","ticket":101}|||\n'
        history = (old+deleted).encode()
        self.pcb.write_bytes(self.pcb.read_bytes()+history)
        original = self.pcb.read_bytes()
        before = read(self.project,self.source)
        receipt = self.call('apply',source=self.source,snapshot=before['snapshot'],
                            steps=[dict(op='place_components',ref='R1',x=13,y=3)])
        copy = (self.project/receipt['source']).parent/'pcb/test.epcb2'
        self.assertTrue(copy.read_bytes().endswith(history))
        self.assertEqual(receipt['delta']['geometry'],[])
        self.assertEqual(original,self.pcb.read_bytes())

    def test_explicit_display_repair(self):
        self.pcb.write_bytes(self.pcb.read_bytes()+(
            '{"type":"PREFERENCE","id":"PREFERENCE"}||{"snap":true}|\n'
            '{"type":"PRIMITIVE","id":"[\\"PRIMITIVE\\",\\"DRC\\",0]"}||{"display":false}|\n'
            '{"type":"PRIMITIVE","id":"[\\"PRIMITIVE\\",\\"PARTITION\\",0]"}||{"pick":false}|\n'
        ).encode())
        ir = read(self.project,self.source)
        result = self.call('apply',source=self.source,snapshot=ir['snapshot'],steps=[dict(op='normalize_display')])
        path = (self.project/result['source']).parent/ir['pcb']
        doc = edit.Document(path.read_bytes(),'PCB')
        self.assertEqual([row['display'] for _,row in doc.all('PRIMITIVE')],[False,True])
        self.assertEqual(result['delta']['components'],[])
        self.assertEqual(result['delta']['nets'],[])
        self.assertEqual(result['delta']['geometry'],[])

    def test_netlist_sync(self):
        self.parts['R1']['pinInfoMap']['2']['net']='GND'
        store(self.enet,dict(components=self.parts))
        before = read(self.project,self.source)
        self.assertEqual(before['baseline']['status'],'FAIL')
        result = self.call('apply',source=self.source,snapshot=before['snapshot'],
                           steps=[dict(op='sync_pcb',pins=['R1.2'])])
        self.assertEqual(result['baseline']['failures'],[])
        self.assertEqual(read(self.project,result['source'])['components']['R1']['pins']['2'],'GND')

    def test_fail_closed(self):
        for action in [dict(op='run',script='bad'),dict(op='set_value',ref='R1',value='bad'),
                       dict(op='place_components',ref='R3',x=0,y=0),
                       dict(op='route_pcb',net='OTHER',points=[],width=5,layer=1)]:
            with self.assertRaises(ValueError):
                self.call('apply',**self.base,steps=[action])
        with patch.object(edit.Revision,'verify',side_effect=ValueError('broken')):
            with self.assertRaisesRegex(ValueError,'broken'):
                self.call('apply',**self.base,steps=[dict(op='set_value',ref='R1',value='1k')])
        self.assertFalse(list((self.project/'candidates').rglob('*.eprj3')))
        self.assertEqual(read(self.project,self.source),self.ir)
        self.bom.write_text('ref,mpn\nR1,changed\n')
        with self.assertRaisesRegex(ValueError,'版本'):
            self.call('apply',**self.base,steps=[dict(op='set_value',ref='R1',value='2k')])
        with self.assertRaises(ValueError):
            self.call('inspect_hardware',source='../other.eprj3')

    def test_modules(self):
        reports = {}
        (self.project/'checks').mkdir(exist_ok=True)
        def register(direction,voltage,ma,license='MIT'):
            ports = {'VCC':dict(direction=direction,type='power',ma=ma,voltage=voltage)}
            report = dict(snapshot=self.ir['snapshot'],refs=sorted(self.parts),ports=ports,
                          status='PASS',test='interface limits',result='test fixture')
            name = 'checks/'+fingerprint(report)+'.json'
            store(self.project/name,report)
            record = dict(status='PASS',snapshot=self.ir['snapshot'],evidence=name,
                          sha256=sha((self.project/name).read_bytes()))
            key = self.call('save_module',**self.base,refs=list(self.parts),name='divider '+direction,
                            ports=ports,license=license,records=[record])['id']
            reports[key] = self.project/name
            return key
        source = register('out',[3,4],80)
        dest = register('in',[2,5],50)
        def join(instances):
            return self.call('compose_modules',instances=dict(S=source,**instances),
                             connections=[['S.VCC',alias+'.VCC'] for alias in instances])
        self.assertEqual(len(self.call('search_modules',query='divider')),2)
        self.assertEqual(self.call('get_module',key=dest)['name'],'divider in')
        self.assertEqual(join(dict(A=dest))['status'],'PASS')
        self.assertEqual(join(dict(A=dest,B=dest))['status'],'FAIL')
        self.assertEqual(join(dict(A=register('in',[1,2],1)))['status'],'FAIL')
        self.assertEqual(join(dict(A=register('in',[2,5],1,'unknown')))['status'],'BLOCKED')
        isolated = self.call('compose_modules',instances=dict(S=source,A=dest,B=source),
                             connections=[['S.VCC','A.VCC']])
        self.assertEqual(isolated['status'],'UNVERIFIED')
        self.assertNotIn('design',isolated)
        store(reports[source],dict(status='PASS'))
        self.assertEqual(join(dict(A=dest))['status'],'UNVERIFIED')

    def test_reference_to_skill_preview(self):
        from reda import acceptance, skills
        from reda.references import service
        from reda.requirements import parse
        from reda.requirements.spec import render
        # This placement fixture has no divider and no voltage-divider acceptance item.
        self.parts['R1']['pinInfoMap']['2']['net']='GND'
        self.parts['R2']['pinInfoMap']['1']['net']='VCC'
        self.parts['U1'] = dict(props={'Designator':'U1','Unique ID':'idU1','Manufacturer Part':'TLC555QDRG4'},
                                pinInfoMap={'1':dict(net='GND'),'8':dict(net='VCC')})
        self.pcb.write_text(document('PCB',self.parts),encoding='utf8')
        self.sheet.write_text(document('SCH_PAGE',self.parts),encoding='utf8')
        store(self.enet,dict(components=self.parts))
        self.bom.write_text(self.bom.read_text()+'U1,TLC555QDRG4,\n')
        store(self.pcb.with_suffix('.topology.json'),dict(source='fixture',rails_v={'VCC':[5,5]}))
        store(self.folder/'reference.json',dict(title='S21-test Type-C LED',license='MIT',input_v=[4.5,5.5],
            safety=dict(status='pass',source='test',result='fixture',date='2026-01-01')))
        req = parse('Type-C，闪烁，输入5V，成本10元，板尺寸30x20mm')
        criteria = acceptance.build(req)
        (self.project/'spec.md').write_bytes(render(req).encode())
        def run(op,**params):
            return service.run(self.project,'P1','reference_'+op,params)
        def compare():
            search = run('search',**req['reference_search'])
            cid = next(c['id'] for c in search['candidates'] if c['title'].startswith('S21-test'))
            report = run('analyze',id=cid)
            result = run('compare',search=search['search'])
            return cid,report,result
        cid,report,result = compare()
        self.assertEqual(report['netlist_check']['conflicts'],[])
        self.assertEqual(len(report['boards']),1)
        self.assertIn(cid,result['shortlist'],result['rows'])
        run('select',comparison=result['comparison'],id=cid,reason='工程副本预览测试')
        ir = read(self.project,self.source)
        self.assertFalse(ir['baseline']['failures'],ir['baseline'])
        op = dict(step=dict(op='place_components',ref='R1',x=10,y=10),
                  impact='布局与走线',rollback='恢复原始位置',verify=[r['id'] for r in criteria['criteria']])
        execution = dict(source=self.source,snapshot=ir['snapshot'],operations=[op])
        inputs = [self.project/name for name in ('requirements.json','acceptance.json','execution.json')]
        for path,item in zip(inputs,(req,criteria,execution)):
            store(path,item)
        cmd = [sys.executable,'-B','-m','reda.references.changes',*inputs[:2],'--project',self.project,
               '--execution',inputs[2],'--out','proposals/test']
        reviewed = subprocess.run(cmd,capture_output=True)
        self.assertEqual(reviewed.returncode,0,(reviewed.stdout,reviewed.stderr))
        preview = skills.run(self.project,'proposals/test')
        self.assertEqual(preview['status'],'pending_approval')
        self.assertEqual(preview['changed_files'],['pcb/test.epcb2'])
        self.assertFalse(preview['authorized'])
        self.assertFalse(list((self.project/'candidates').rglob('*.eprj3')))
        self.parts['U1']['pinInfoMap']['8']['net']='GND'
        store(self.enet,dict(components=self.parts))
        cid,report,result = compare()
        self.assertTrue(report['netlist_check']['conflicts'])
        self.assertNotIn(cid,result['shortlist'])
        self.assertIsNone(next(r for r in result['rows'] if r['id']==cid)['score'])

    def test_authorization(self):
        with security.session(self.project,'P6'):
            with self.assertRaises(security.ApprovalRequired):
                self.call('apply',**self.base,steps=[dict(op='set_value',ref='R1',value='2k')])
        security.manage(self.project,'project','security_policy',dict(mode='read'))
        with self.assertRaises(security.AccessDenied):
            self.call('apply',**self.base,steps=[])

    def test_scoring(self):
        candidate = Candidate('divider','local','a','rev',[],license='MIT').record()
        entry = dict(status='fail',source='bench',date='2026-01-01',result='failed')
        row = analysis.evaluate(candidate,dict(facts=dict(measurement=entry)),'divider',[])
        self.assertEqual(row['breakdown']['measured']['points'],0)
        self.assertEqual(len(row['breakdown']),8)
        self.assertEqual(sum(analysis.WEIGHTS.values()),100)
        self.assertEqual((row['reuse'],row['score']),('blocked',None))

    @unittest.skipUnless(os.environ.get('REDA_EDA_SMOKE')=='1','requires local R3 files and LCEDA CLI')
    def test_lceda_copy(self):
        import shutil
        from reda.ops import driver
        source = Path(__file__).resolve().parents[1]/'projects/BREATH-555-R3/BREATH-555-R3'
        folder = self.folder.parent/source.name
        shutil.copytree(source,folder)
        path = (folder/(source.name+'.eprj3')).relative_to(self.project).as_posix()
        before = read(self.project,path)
        original = before['components']['R1']['placement']
        step = dict(op='place_components',ref='R1',x=original['x']+1,y=original['y'])
        receipt = self.call('apply',source=path,snapshot=before['snapshot'],steps=[step])
        candidate = self.project/receipt['source']
        original_format = self.call('verify_format',source=path,snapshot=before['snapshot'])
        moved_format = self.call('verify_format',source=receipt['source'],snapshot=receipt['snapshot'])
        self.assertEqual(moved_format['summary'],original_format['summary'])
        if moved_format['status']=='FAIL':
            repaired = self.call('apply',source=receipt['source'],snapshot=receipt['snapshot'],
                                 steps=[dict(op='normalize_display')])
            self.assertEqual(repaired['delta']['components'],[])
            self.assertEqual(repaired['delta']['geometry'],[])
            self.assertEqual(repaired['delta']['nets'],[])
            candidate = self.project/repaired['source']
        self.assertTrue(driver.validate(candidate.parent/before['pcb'])['ok'])
        self.assertEqual(read(self.project,path)['snapshot'],before['snapshot'])
        self.assertEqual(read(self.project,receipt['source'])['components']['R1']['placement']['x'],step['x'])
        restored = self.call('restore',recovery=receipt['recovery'])
        self.assertEqual(restored['snapshot'],before['snapshot'])

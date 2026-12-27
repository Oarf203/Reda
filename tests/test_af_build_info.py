"""Check launcher metadata and workspace labels without building a portable EXE."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
portable = runpy.run_path(str(ROOT / 'scripts/build-portable.py'))
launcher_version = portable['launcher_version']


class BuildInfoTests(unittest.TestCase):
    def test_portable_build_leaves_source_release_alone(self):
        with patch('subprocess.run') as cargo, patch.object(Path, 'read_bytes', autospec=True,
                                                           return_value=b'portable') as read:
            executable = portable['build_portable_shell']()
        args = cargo.call_args.args[0]
        target = Path(args[args.index('--target-dir') + 1])
        self.assertEqual(cargo.call_args.kwargs['env']['REDA_PORTABLE_BUILD'], '1')
        self.assertNotEqual(target.resolve(), (ROOT/'shell/target').resolve())
        self.assertEqual(executable, target/'release/reda-shell.exe')
        read.assert_called_once_with(executable)

    def test_product_version_uses_desktop_manifest_and_optional_label(self):
        version = json.loads((ROOT / 'shell/tauri.conf.json').read_text(encoding='utf8'))['version']
        for label, product in ((None, version), ('test.17', version + '+test.17')):
            attributes = launcher_version(label)
            self.assertIn(f'AssemblyInformationalVersion("{product}")', attributes)
            self.assertIn(f'AssemblyFileVersion("{version}.0")', attributes)
        with self.assertRaises(ValueError):
            launcher_version('invalid+label')

    @unittest.skipUnless(shutil.which('node'), 'requires Node.js')
    def test_workspace_uses_product_version_and_keeps_path_in_tooltip(self):
        script = r"""
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const label = {textContent:'', append(n){this.textContent+=n.textContent}, replaceChildren(){this.textContent=''}};
const document = {documentElement:{dataset:{}}, createElement:()=>({}), addEventListener(){},
  querySelector:s=>s==='#app-version'?label:{}, querySelectorAll:()=>[]};
const window = {addEventListener(){}};
const show = runInNewContext(readFileSync('ui/app.js','utf8')+'\nshowBuildInfo', {document,window});
const exe = 'D:\\Test Folder\\Reda.exe';
(async()=>{
  await show();
  assert.equal(label.textContent,'开发版');
  for(const [version,portable,text] of [
    ['7.8.9+test.17',true,'v7.8.9+test.17'], ['7.8.9',true,'v7.8.9'], ['7.8.9',false,'开发版 v7.8.9']
  ]){
    window.__TAURI__={core:{invoke:async command=>{
      assert.equal(command,'build_info');
      return {version,portable,exe};
    }}};
    await show();
    assert.equal(label.textContent,text);
    assert.equal(label.title,'Reda '+text+'\n'+exe);
  }
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        subprocess.run(['node', '-e', script], cwd=ROOT, check=True)

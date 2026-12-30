"""Run named unittest modules or full discovery against temporary offline roots."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main(args):
    root = Path(__file__).resolve().parents[1]
    canvas = args in (['--native-canvas'], ['--native-canvas','--desktop'])
    if canvas:
        args = args[1:] or ['test_canvas']
    with TemporaryDirectory(prefix='reda-test-') as folder:
        # Killed background workers cannot run their own TemporaryDirectory cleanup.
        # Keep their scratch space inside the isolated parent for the final sweep.
        scratch = str(Path(folder)/'tmp')
        Path(scratch).mkdir()
        env = dict(os.environ, TEMP=scratch, TMP=scratch, TMPDIR=scratch,
                   REDA_CONFIG_HOME=folder+'/config', REDA_PROJECTS=folder+'/projects',
                   REDA_REFERENCE_ROOTS='', REDA_EDA_SMOKE='0', REDA_CANVAS_SMOKE=str(int(canvas)),
                   REDA_CANVAS_DESKTOP=str(int(canvas)), PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1',
                   GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='init.defaultBranch', GIT_CONFIG_VALUE_0='main',
                   HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1', NO_PROXY='localhost,127.0.0.1')
        env['PYTHONPATH'] = os.pathsep.join([str(root/'tests'), str(root), env.get('PYTHONPATH','')])
        if args==['--desktop']:
            env['REDA_PYTHON'] = sys.executable
            checks = [['node','scripts/test-ui-state.mjs'], ['node','scripts/test-chat.mjs'],
                      ['node','scripts/test-archify-ui.mjs'],
                      ['node','scripts/test-learning.mjs'],
                      ['node','scripts/test-autoboard.mjs'],
                      ['node','scripts/test-decisions.mjs'],
                      ['node','scripts/test-understanding.mjs'], ['node','scripts/test-gateway.mjs'],
                      [sys.executable,'-B','-m','unittest','test_canvas','test_pcb','test_design','test_synthesis','test_inverter','test_workspace','test_e3_index',
                       'test_application','test_operations','test_library',
                       'test_agent_routing','test_native','test_tool_progress'],
                      *[['node','--check',str(path)] for path in [*sorted((root/'ui').glob('*.js')),
                                                                  root/'scripts/test-workbench.mjs']],
                      ['cargo','build','--locked','--offline','--manifest-path','shell/Cargo.toml'],
                      ['node','scripts/test-workbench.mjs','shell/target/debug/reda-shell.exe']]
            for check in checks:
                code = subprocess.call(check,cwd=root,env=env)
                if code:
                    return code
            return 0
        if args==['--all']:
            for cmd in [['unittest','discover','-s','tests'],['scripts.tool_benchmark','--strict'],
                        ['scripts.benchmark','--strict'],['scripts.profile_workflow']]:
                code = subprocess.call([sys.executable,'-B','-m',*cmd],cwd=root,env=env)
                if code:
                    return code
            return 0
        if args[:1]==['--tools']:
            code = subprocess.call([sys.executable,'-B','-m','unittest',*args[1:]],cwd=root,env=env)
            if code:
                return code
            args = ['tool_benchmark','--strict']
        if args[:1] in (['benchmark'], ['tool_benchmark'], ['profile_workflow']):
            cmd = ['scripts.'+args[0],*args[1:]]
        else:
            cmd = ['unittest',*(args or ['discover','-s','tests','-v'])]
        return subprocess.call([sys.executable,'-B','-m',*cmd],cwd=root,env=env)


if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))

"""Run named unittest modules or full discovery against temporary offline roots."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir


ROOT = Path(__file__).resolve().parents[1]


def windows_temp_parent(path):
    """Use verbatim paths for cleanup, including on hosts without long paths enabled."""
    if path.startswith('\\\\?\\'):
        return path
    if path.startswith('\\\\'):
        return '\\\\?\\UNC' + path[1:]
    return '\\\\?\\' + path


@contextmanager
def regression_directory():
    # Cargo may create descendants longer than MAX_PATH. Only tempfile needs
    # the extended prefix. CLI/Node subprocesses expect ordinary paths.
    parent = Path(gettempdir()).resolve()
    base = windows_temp_parent(str(parent)) if os.name == 'nt' else str(parent)
    with TemporaryDirectory(prefix='reda-test-', dir=base) as folder:
        yield str(parent / Path(folder).name)


def test_names(args, root=ROOT):
    """Keep test_pcb[.Class.method] and tests.test_pcb working after grouping."""
    modules = {}
    for path in (root/'tests').glob('*/test_*.py'):
        if path.stem in modules:
            raise ValueError(f'测试短名重复，请重命名 {path.stem}')
        modules[path.stem] = '.'.join(path.relative_to(root).with_suffix('').parts)
    result = []
    for arg in args:
        name, dot, member = arg.removeprefix('tests.').partition('.')
        result.append(modules[name] + dot + member if name in modules else arg)
    return result


def ui_checks(root):
    """Only local JS and in-memory tests. No desktop application is launched."""
    suites = sorted((root/'tests/ui').glob('test-*.mjs'))
    if not suites:
        raise ValueError('tests/ui 中没有前端测试')
    return [
        ['node', '--test', *map(str, suites)],
        *[['node', '--check', str(path)] for path in sorted((root/'ui').rglob('*.js'))],
        ['node', '--check', 'tests/desktop/test-workbench.mjs'],
    ]


def main(args):
    root = ROOT
    canvas = args in (['--native-canvas'], ['--native-canvas','--desktop'])
    if canvas:
        args = args[1:] or ['test_canvas']
    with regression_directory() as folder:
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
        env['PYTHONPATH'] = os.pathsep.join([str(root), env.get('PYTHONPATH','')])
        if args in (['--ui'], ['--desktop']):
            env['REDA_PYTHON'] = sys.executable
            checks = ui_checks(root)
            if args==['--desktop']:
                modules = test_names([
                    'test_canvas','test_pcb','test_design','test_synthesis','test_inverter',
                    'test_workspace','test_e3_index','test_application','test_operations',
                    'test_library','test_agent_routing','test_native','test_tool_progress',
                ])
                checks.extend([
                    [sys.executable,'-B','-m','unittest',*modules],
                    ['cargo','build','--locked','--offline','--manifest-path','shell/Cargo.toml'],
                    ['node','tests/desktop/test-workbench.mjs','shell/target/debug/reda-shell.exe'],
                ])
            for check in checks:
                code = subprocess.call(check,cwd=root,env=env)
                if code:
                    return code
            return 0
        if args==['--all']:
            for cmd in [['unittest','discover','-s','tests','-t','.'],['scripts.tool_benchmark','--strict'],
                        ['scripts.benchmark','--strict'],['scripts.profile_workflow']]:
                code = subprocess.call([sys.executable,'-B','-m',*cmd],cwd=root,env=env)
                if code:
                    return code
            return 0
        if args[:1]==['--tools']:
            code = subprocess.call([sys.executable,'-B','-m','unittest',*test_names(args[1:])],cwd=root,env=env)
            if code:
                return code
            args = ['tool_benchmark','--strict']
        if args[:1] in (['benchmark'], ['tool_benchmark'], ['profile_workflow']):
            cmd = ['scripts.'+args[0],*args[1:]]
        else:
            cmd = ['unittest',*(test_names(args) or ['discover','-s','tests','-t','.','-v'])]
        return subprocess.call([sys.executable,'-B','-m',*cmd],cwd=root,env=env)


if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))

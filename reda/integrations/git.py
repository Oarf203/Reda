"""Git adapter for a private Reda version store. Never use the user's index."""
import os
import subprocess


def environment():
    return {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}


def initialize(project, repo):
    subprocess.run(['git', 'init', '--bare', str(repo)], cwd=project, env=environment(),
                   check=True, capture_output=True, timeout=120)


def bind(project, repo):
    def git(*argv, optional=False):
        env = environment()
        cmd = ['git','-c','core.hooksPath=NUL' if os.name=='nt' else 'core.hooksPath=/dev/null',
               '-c','user.name=Reda','-c','user.email=reda@localhost','-c','commit.gpgSign=false',
               '--git-dir='+str(repo),'--work-tree='+str(project), *argv]
        try:
            result = subprocess.run(cmd, cwd=project, env=env, capture_output=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Git 操作超时') from exc
        if result.returncode and not optional:
            raise ValueError(result.stderr.decode('utf8','replace')[:600])
        return result.stdout if not result.returncode else b''
    return git

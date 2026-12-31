"""F-01 / F-04. Per-project index and immutable evidence outside imported projects."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from reda.core.digest import encode, fingerprint, sha
import json
import os
from pathlib import Path
import re
from reda.core.database import session as db_session
from tempfile import NamedTemporaryFile

from reda.core import security
from reda.core.jsonio import _unique_object

MIB = 1024**2
LIMIT = 16 * MIB
PROJECTS = Path(__file__).resolve().parents[2]/'projects'
BUILTIN_PROJECTS = {'BREATH-555-R3', 'INV48-CN', 'MP4-FM-R1', 'MP4-FM-AJ'}
R3_INPUTS = Path('BREATH-555-R3/checks/offline')
KINDS = {'.epcb2':'pcb', '.esch2':'schematic', '.eprj3':'project', '.pdf':'manual',
         '.kicad_pcb':'pcb', '.kicad_sch':'schematic', '.schdoc':'schematic',
         '.pcbdoc':'pcb', '.sch':'schematic', '.brd':'pcb'}


def kind(name):
    base = name.rsplit('/', 1)[-1].lower()
    if base.endswith('.enet.json') or base == 'actual.json':
        return 'netlist'
    if base.endswith('.topology.json'):
        return 'profile'
    if base == 'reference.json':
        return 'metadata'
    if base in ('license','license.md','license.txt','copying'):
        return 'license'
    if re.search(r'(^|[-_. ])bom([-_. ]|$)', base) and base.endswith(('.csv','.xlsx','.tsv','.txt')):
        return 'bom'
    return KINDS.get(Path(base).suffix)


@dataclass
class Candidate:
    title: str
    source: str
    origin: str
    revision: str
    files: list
    license: str = 'unknown'
    tags: str = ''
    warnings: list = field(default_factory=list)

    def record(self):
        data = asdict(self)
        data['id'] = fingerprint(data)[:20]
        data['policy'] = ('review_required' if self.license in
                          ('MIT','Apache-2.0','BSD-2-Clause','BSD-3-Clause','CC0-1.0')
                          else 'research_only')
        return data


class Index:
    @staticmethod
    def location(project):
        home = Path(os.environ.get('REDA_CONFIG_HOME') or Path.home()/'.reda')
        return home/'references'/sha(security.key(project).encode())

    @classmethod
    def peek(cls, project, category, key):
        """An evidence viewer must never create a reference store or update schema."""
        path = cls.location(project)/'index.sqlite3'
        if not path.is_file():
            return None
        with db_session(path, readonly=True) as db:
            row = db.execute('SELECT data FROM entries WHERE kind=? AND id=?',(category,key)).fetchone()
        return json.loads(row[0],object_pairs_hook=_unique_object) if row else None

    def __init__(self, project):
        self.root = self.location(project)
        self.root.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def database(self):
        with db_session(self.root/'index.sqlite3', timeout=5) as db:
            db.execute('CREATE TABLE IF NOT EXISTS entries(kind TEXT, id TEXT, data TEXT, PRIMARY KEY(kind,id))')
            yield db

    def save(self, category, key, value):
        with self.database() as db:
            db.execute('INSERT OR REPLACE INTO entries VALUES(?,?,?)', (category,key,encode(value)))

    def get(self, category, key, default=None):
        with self.database() as db:
            row = db.execute('SELECT data FROM entries WHERE kind=? AND id=?', (category,key)).fetchone()
        if row:
            return json.loads(row[0])
        if default is not None:
            return default
        raise ValueError('本项目中没有这条参考记录，请重新搜索')

    def get_many(self, categories, keys):
        """One SQLite snapshot for one bounded candidate list. Missing entries stay missing."""
        if not keys or not categories:
            return {}
        if len(keys)>500 or len(categories)>8:
            raise ValueError('索引读取范围过大')
        kinds = ','.join('?' for _ in categories)
        ids = ','.join('?' for _ in keys)
        with self.database() as db:
            rows = db.execute(f'SELECT kind,id,data FROM entries WHERE kind IN ({kinds}) AND id IN ({ids})',
                              (*categories,*keys))
            return {(kind,key):json.loads(data) for kind,key,data in rows}

    def candidates(self):
        with self.database() as db:
            rows = db.execute("SELECT data FROM entries WHERE kind='candidate' ORDER BY rowid DESC LIMIT 500")
            return [json.loads(row[0]) for row in rows]

    def put(self, data):
        digest = sha(data)
        target = self.root/digest
        if not target.exists():
            with NamedTemporaryFile(dir=self.root, delete=False) as stream:
                stream.write(data)
            os.replace(stream.name, target)
        return digest

    def read(self, digest):
        if not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('无效的证据摘要')
        data = (self.root/digest).read_bytes()
        if sha(data) != digest:
            raise ValueError('参考证据哈希不一致')
        return data


def roots(project):
    yield 'project', project.resolve()
    yield 'projects', PROJECTS
    for i, raw in enumerate(os.environ.get('REDA_REFERENCE_ROOTS','').split(os.pathsep)):
        if raw.strip():
            yield f'library{i}', Path(raw).resolve()


def local_bytes(project, origin, name):
    key, folder = origin.split('/', 1)
    root = dict(roots(project))[key]
    relative = Path(folder)/name
    if key == 'projects' and (not relative.parts or relative.parts[0] not in BUILTIN_PROJECTS
                              or any(part.startswith('.') for part in relative.parts)):
        raise ValueError('此文件不属于内置参考工程')
    path = security.safe_path(root, relative)
    if path != root/folder/name or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError('本地文件无效、含链接或超过 16 MiB')
    with path.open('rb') as stream:
        data = stream.read(LIMIT+1)
    if len(data) > LIMIT:
        raise ValueError('文件超限')
    return data


def discover(root):
    """Group an LCEDA manifest, PCB and schematic by project, not by page."""
    groups = {}
    skip = {'refs','node_modules','target','dist','tmp','out','__pycache__','proofs'}
    count = 0
    for folder, dirs, files in os.walk(root):
        base = Path(folder)
        # The development project's parent is also the default user workspace.
        # Only the bundled boards are shared with unrelated projects.
        if base == root == PROJECTS:
            dirs[:] = [d for d in dirs if d in BUILTIN_PROJECTS]
            files = []
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d.casefold() not in skip
                         and base/d != PROJECTS/R3_INPUTS
                         and (base/d).resolve() == base/d and len(base.relative_to(root).parts) < 7)
        if len(groups) >= 200 or count > 5000:
            raise ValueError('参考库过大，请缩小目录范围')
        count += len(files)
        group = base
        for parent in (base,*base.parents):
            if parent in groups and any(p.suffix.lower()=='.eprj3' or p.name=='reference.json'
                                        for p in groups[parent]):
                group = parent
                break
            if parent == root:
                break
        for file in sorted(files):
            path = base/file
            if not file.startswith('.') and kind(file) and path.resolve()==path:
                groups.setdefault(group, []).append(path)
    for folder, paths in groups.items():
        if any(kind(p.name) in ('pcb','project','schematic','manual','netlist') for p in paths):
            yield folder, paths


def local(project, index, errors):
    seen = set()
    for key, root in roots(project):
        if not root.is_dir() or root in seen:
            continue
        seen.add(root)
        try:
            groups = list(discover(root))
        except (OSError,ValueError) as exc:
            errors.append(f'{key} · {exc}')
            continue
        for folder, paths in groups:
            security.checkpoint()
            origin = key+'/'+folder.relative_to(root).as_posix()
            files, meta, total = [], {}, 0
            try:
                for p in paths:
                    name = p.relative_to(folder).as_posix()
                    data = local_bytes(project, origin, name)
                    total += len(data)
                    if total > 64*MIB or len(files) >= 100:
                        raise ValueError('单个工程超出 64 MiB 或 100 个文件')
                    files.append(dict(path=name, kind=kind(name), sha256=sha(data), size=len(data)))
                    if name=='reference.json':
                        meta = json.loads(data, object_pairs_hook=_unique_object)
                        if not isinstance(meta,dict):
                            raise ValueError('reference.json 应为对象')
                title = str(meta.get('title') or folder.name)[:120]
                tags = str(meta.get('keywords',''))[:500]
                license_id = str(meta.get('license') or 'unknown')[:80]
                # The checked-in example profile belongs only to this exact board.
                if key=='projects' and origin=='projects/BREATH-555-R3/BREATH-555-R3':
                    profile = PROJECTS/R3_INPUTS/'r3.topology.json'
                    if profile.is_file() and profile.resolve()==profile:
                        data = profile.read_bytes()
                        files.append(dict(path='pcb/PCB1.topology.json', kind='profile',
                                          sha256=index.put(data), size=len(data), bundled=True))
                yield Candidate(title,'local',origin,fingerprint(files),files,license_id,tags).record()
            except (ValueError,OSError,RecursionError) as exc:
                errors.append(f'{origin} · {exc}')

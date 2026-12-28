"""Project-local, unsigned drafts derived only from effective shared records."""
from contextlib import contextmanager
import csv
from html import escape
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from reda.core import security
from reda.core.digest import sha
from reda.core.locks import writer
from reda.core.paths import linked
from reda.pipeline import templates


def checked_path(project, name, *, internal=False):
    """Reject links in every component, including dangling links and junctions."""
    root = Path(project).resolve()
    path = root
    parts = Path(name).parts
    for index, part in enumerate(parts):
        if part in ('.', '..') or ':' in part or Path(part).anchor:
            raise ValueError('需要项目相对路径')
        path /= part
        try:
            if linked(path):
                raise ValueError('路径含链接')
            if index < len(parts) - 1 and not path.is_dir():
                raise ValueError('父路径不是目录')
            if path.is_file() and path.stat().st_nlink != 1:
                raise ValueError('需要独立项目文件')
        except FileNotFoundError:
            continue
    if not internal and security.safe_path(root, name) != path:
        raise ValueError('项目路径无效')
    return path


def database_path(project):
    return checked_path(project, '.pipeline/shared.sqlite3', internal=True)


def managed_bytes(project, owner, relative):
    """For a downstream producer taking over its own output slot, never a manual file."""
    from reda.core.database import session
    database = database_path(project)
    if not database.exists() or relative not in targets(owner):
        return None
    with session(database,readonly=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shared_drafts'").fetchone():
            return None
        manifest = db.execute('SELECT sha256 FROM shared_drafts WHERE stage=? AND path=?',
                              (owner,relative)).fetchone()
        if not manifest:
            return None
        import sqlite3
        db.row_factory = sqlite3.Row
        rows = db.execute('''SELECT * FROM records AS r WHERE owner=? AND version=(
            SELECT max(version) FROM records WHERE key=r.key) ORDER BY key''',(owner,)).fetchall()
        content = _recorded_content(owner,rows,manifest[0])
        file = checked_path(project,relative)
        if rows and sha(content)==manifest[0] and file.is_file() and file.read_bytes()==content:
            return content
    return None


def targets(owner):
    # Never take a destination from a record, imported rule or database path.
    if not isinstance(owner, str) or not re.fullmatch(r'P[0-9]+|project', owner):
        raise ValueError('无效的草稿工序')
    template = templates.builtin_for(owner)
    primary = template['rule']['files'][0] if template else ''
    if not primary.endswith(('.md', '.csv')):
        # A shared assertion cannot supply a netlist, measurement or DRC result.
        primary = f'stages/{owner}/result.md'
    name = Path(primary)
    return primary, f'stages/{owner}/{name.stem}.draft{name.suffix}'


def _markdown(text):
    plain = ' '.join(text.replace('\0', '�').split())
    return re.sub(r'([\\\x60*\[\]|!])', r'\\\1', escape(plain, quote=False))


def _cell(text):
    text = text.replace('\0', '�')
    # Quoting alone does not stop spreadsheet applications evaluating formulas.
    if text.lstrip().lstrip('\ufeff').lstrip().startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠')):
        return "'" + text
    return text


def _paragraphs(value):
    """Keep long engineering notes readable without accepting Markdown headings."""
    parts = []
    for line in value.splitlines():
        text = _markdown(line)
        if not text:
            continue
        # A continuation is still the same record, never a new section or list.
        text = re.sub(r'^([#~=]|[+-](?=\s|--))', r'\\\1', text)
        parts.append(re.sub(r'^(\d{1,9})([.)])(?=\s)', r'\1\\\2', text))
    return '\n\n  '.join(parts)


def render(owner, rows, *, legacy=False, flat=False):
    template = templates.builtin_for(owner)
    title = template['name'] if template else ('项目' if owner == 'project' else '工序 ' + owner)
    if owner == 'P5':
        output = StringIO(newline='')
        table = csv.writer(output, quoting=csv.QUOTE_ALL)
        table.writerow(['记录编号', '版本', '所属工序', '器件与封装记录', '依据', '状态'])
        for r in rows:
            table.writerow([_cell(r['key']), r['version'], owner, _cell(r['value']),
                            _cell(r['evidence']), '草稿，未签核'])
        return output.getvalue().encode('utf-8-sig')
    status = '待人工复核，未签核' if legacy else '生成时未签核，当前签认状态请查同版工序记录'
    lines = [f'# {title}草稿 · {status}', '']
    for r in rows:
        # The references reader treats every non-heading line in spec.md as
        # a requirement. Keep attribution separate from acceptance criteria.
        value = _markdown(r['value']) if legacy or flat else _paragraphs(r['value'])
        basis = _markdown(r['evidence'])
        if not legacy and not flat:
            basis = re.sub(r'^依据[：:]\s*(?=.+)', '', basis)
        lines.extend([f"## {_markdown(r['key'])} · v{r['version']} · 共享记录 {owner}",
                      '', '### 依据：' + basis, '', '- ' + value, ''])
    return '\n'.join(lines).encode('utf8')


def _recorded_content(owner,rows,digest):
    # Pre-AI and AH.1 drafts stay byte-identical until the next publication.
    current = render(owner,rows)
    if sha(current)==digest:
        return current
    old = render(owner,rows,flat=True)
    return old if sha(old)==digest else render(owner,rows,legacy=True)


def _destination(project, owner, previous, old_rows):
    for name in targets(owner):
        try:
            path = checked_path(project, name)
        except (ValueError, OSError):
            continue
        if not path.exists():
            return name, path, None
        if not previous or name != previous['path'] or not path.is_file():
            continue
        # The database can arrive with an imported project. Its hash alone
        # must not authorize replacement of arbitrary user content.
        expected = _recorded_content(owner,old_rows,previous['sha256'])
        if (sha(expected) == previous['sha256'] and path.stat().st_size == len(expected)
                and path.read_bytes() == expected):
            return name, path, expected
    raise ValueError('草稿与备用路径均受保护，已保留原文件')


@contextmanager
def publish(project, db, owner, before):
    """Hold the writer lock through commit. Restore the file if SQLite rolls back."""
    checked_path(project, '.pipeline/locks/write.lock', internal=True)
    with writer(project):
        db.execute('''CREATE TABLE IF NOT EXISTS shared_drafts(
            stage TEXT PRIMARY KEY, path TEXT, sha256 TEXT, versions TEXT)''')
        previous = db.execute('SELECT * FROM shared_drafts WHERE stage=?', (owner,)).fetchone()
        old_rows = sorted((r for r in before.values() if r['owner'] == owner), key=lambda r: r['key'])
        name, path, old = _destination(project, owner, previous, old_rows)
        rows = db.execute('''SELECT * FROM records AS r WHERE owner=? AND version=(
            SELECT max(version) FROM records WHERE key=r.key) ORDER BY key''', (owner,)).fetchall()
        data = render(owner, rows)
        digest = sha(data)
        versions = {r['key']: r['version'] for r in rows}
        db.execute('INSERT OR REPLACE INTO shared_drafts VALUES(?,?,?,?)',
                   (owner, name, digest, json.dumps(versions, ensure_ascii=False)))
        path.parent.mkdir(parents=True, exist_ok=True)
        checked_path(project, name)
        with TemporaryDirectory(dir=path.parent) as folder:
            temp = Path(folder) / 'draft'
            temp.write_bytes(data)
            security.checkpoint()
            checked_path(project, name)
            if old is None:
                # Atomic create, never replace a file that appeared meanwhile.
                if os.name == 'nt':
                    os.rename(temp, path)  # Windows rename fails if the destination exists.
                else:
                    os.link(temp, path)
                    temp.unlink()
            else:
                if path.read_bytes() != old:
                    raise ValueError('草稿已被编辑，请刷新')
                os.replace(temp, path)
            try:
                yield dict(stage=owner, path=name, sha256=digest, status='draft',
                           count=len(rows), alternate=name != targets(owner)[0])
            except BaseException:
                if checked_path(project, name).is_file() and path.read_bytes() == data:
                    if old is None:
                        path.unlink()
                    else:
                        temp.write_bytes(old)
                        os.replace(temp, path)
                raise

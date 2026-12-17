"""Version identity and the supported SKILL.md metadata subset."""
from dataclasses import dataclass
import json
import re

from reda.core.digest import fingerprint


@dataclass(frozen=True)
class Pack:
    meta: dict
    text: dict

    @property
    def digest(self):
        return fingerprint(self.meta)


def scalar(value):
    if value.startswith('"'):
        result = json.loads(value)
        if not isinstance(result,str):
            raise ValueError('需要字符串')
        return result
    if value.startswith("'"):
        if not value.endswith("'"):
            raise ValueError('未闭合单引号')
        return value[1:-1].replace("''","'")
    if value.startswith(('!','*','&','{','[')):
        raise ValueError('不支持 YAML 标签、别名或行内复合类型')
    return re.split(r'\s+#',value,maxsplit=1)[0].strip()


def header(raw):
    """Strict YAML subset for manifests. Never instantiate YAML objects."""
    lines = raw.splitlines()
    if not lines or lines[0].strip()!='---' or '---' not in lines[1:]:
        raise ValueError('缺少 SKILL.md 元数据')
    stop = lines.index('---',1)
    if stop>100:
        raise ValueError('元数据过长')
    fields = {}
    i = 1
    while i<stop:
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key,sep,value = line.partition(':')
        if not sep or not re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]*',key) or key in fields:
            raise ValueError('非法或重复的元数据字段 '+key[:64])
        value = value.strip()
        nested = []
        while i<stop and (lines[i].startswith(' ') or not lines[i].strip()):
            nested.append(lines[i].strip())
            i += 1
        if value in ('>','>-','|','|-','>+','|+'):
            fields[key] = (' ' if value[0]=='>' else '\n').join(nested).strip()
        elif key=='metadata' and not value:
            fields[key] = '\n'.join(nested)
        elif key in ('depends','tags','stages') and not value and all(x.startswith('- ') for x in nested if x):
            fields[key] = ','.join(scalar(x[2:]) for x in nested if x)
        elif any(nested):
            raise ValueError('不支持此 YAML 结构 '+key)
        else:
            fields[key] = scalar(value)
    body = '\n'.join(lines[stop+1:]).strip()
    if not body or not 1<=len(fields.get('description','').strip())<=2048:
        raise ValueError('正文或说明无效')
    if fields.get('disable-model-invocation','false').lower() not in ('false','true'):
        raise ValueError('手动调用标记无效')
    return fields,body

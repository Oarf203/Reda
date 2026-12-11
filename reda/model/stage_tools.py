"""Built-in stage plugins. Only the installed template selects the checker and inputs."""
import json
from pathlib import Path

from reda.core.jsonio import load_json
from reda.pipeline import stages, shared, lessons


def catalog(stage, project=None):
    rule = stages.card_for(project,stage)['rule']
    return {'plugin': rule['kind'], 'inputs': rule['files'],
            'tools': ['read_input', 'check_' + rule['kind'], *shared.TOOLS, 'save_lesson', 'find_lessons'],
            'arguments': {**shared.TOOLS, 'save_lesson':'id,topic,condition,method,exception,evidence', 'find_lessons':'query'}}


def execute(project, stage, name, args):
    spec = catalog(stage,project)
    if name not in spec['tools'] or not isinstance(args, dict):
        raise ValueError('该工序未登记此工具或参数无效')
    if name in shared.TOOLS:
        return shared.operate(project, stage, name, args)
    if name in ('save_lesson', 'find_lessons'):
        return lessons.access(project, stage, name, args)
    if name == 'read_input':
        file = args.get('file')
        if file not in spec['inputs']:
            raise ValueError('文件不属于本工序的输入')
        path = (project / file).resolve()
        if not path.is_relative_to(project.resolve()):
            raise ValueError('文件超出项目目录')
        with path.open('rb') as stream:
            excerpt = stream.read(4097)
        return {'file': file, 'excerpt': excerpt[:4096].decode('utf-8-sig', errors='replace'), 'truncated': len(excerpt)>4096}
    if args:
        raise ValueError('检查工具无需参数')
    state = stages.run(project, stage)
    return {key:state[key] for key in ('id','status','requires','evidence') if key in state}


def request_from(answer):
    text = answer.strip()
    if text.startswith('```json') and text.endswith('```'):
        text = text[7:-3].strip()
    try:
        value = json.loads(text)
    except ValueError:
        return None
    if isinstance(value, dict) and 'tool' in value:
        if not isinstance(value['tool'], str) or not isinstance(value.get('args'), dict):
            raise ValueError('代理工具请求格式无效')
        return value['tool'], value['args']
    return None

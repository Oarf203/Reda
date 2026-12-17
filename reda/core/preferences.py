"""Read the project-local switches for one agent."""
from reda.core.jsonio import load_json


def preferences(project, stage):
    path = project/'.pipeline/extensions.json'
    data = load_json(path) if path.exists() else {}
    return data.get(stage, {'skills':[], 'disabled':[]})

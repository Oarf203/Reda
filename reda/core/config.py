"""Resolve on each request so isolated profiles never share a cached home."""
import os
from pathlib import Path


def settings_path():
    root = os.environ.get('REDA_CONFIG_HOME') or str(Path.home() / '.reda')
    return Path(root) / 'providers.json'

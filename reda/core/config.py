"""Resolve on each request so isolated profiles never share a cached home."""
import os
from pathlib import Path


def config_home():
    return Path(os.environ.get('REDA_CONFIG_HOME') or Path.home()/'.reda')


def settings_path():
    return config_home()/'providers.json'

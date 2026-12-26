"""Reda product version shared by the engine and the desktop build."""
import re


MILESTONE = 'AH.4'


def version_for(milestone: str) -> str:
    """Number topics A..Z, AA..AZ, BA..BZ, ... and roll over on each Z."""
    match = re.fullmatch(r'([A-Z]+)(?:[.](0|[1-9][0-9]*))?', milestone)
    if not match:
        raise ValueError('专题使用大写字母，可附加修订号，例如 AH、AH.4 或 AZ')
    topic, revision = match.groups()
    index = 0
    for letter in topic:
        index = index * 26 + ord(letter) - ord('A') + 1
    major, minor = divmod(index, 26)
    # The Windows launcher also embeds these numbers in AssemblyVersion.
    if major > 65534 or (revision and (len(revision) > 5 or int(revision) > 65534)):
        raise ValueError('版本号超过 Windows 启动器支持的范围')
    return f'{major}.{minor}.{revision or "0"}'


VERSION = version_for(MILESTONE)

"""Public engineering terms shared by the native batch and explicit external fallback."""
import re

from reda.integrations.gateway_data import library_args


def public_term(value):
    if (not isinstance(value,str) or len(value)>80 or not value.isprintable()
            or re.search(r'[a-z0-9_-]{32,}|\.(?:eprj3|epcb2|esch2|ecfg|csv|tsv|md|pdf|zip)\b',value,re.I)):
        raise ValueError('只允许 1–80 字公开检索词，禁止路径、项目文件和凭据')
    # Apply the existing system-library allowlist without connecting to Gateway.
    term = ' '.join(value.split())
    try:
        library_args('devices',term)
    except ValueError as exc:
        raise ValueError('请仅输入公开型号、料号或关键词') from exc
    return term

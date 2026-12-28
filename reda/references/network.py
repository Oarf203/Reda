"""TLS and safe diagnostics shared by reference providers."""
import os
import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler

from reda.core.http import NoRedirect


def _windows_context():
    # Python on Windows imports intermediate CAs as well as roots. An expired
    # cross-certificate can shadow a current chain supplied by the server.
    default = ssl.create_default_context()
    if os.name != 'nt' or os.getenv('SSL_CERT_FILE') or os.getenv('SSL_CERT_DIR'):
        return default
    entries = default.get_ca_certs()
    now = time.time()
    valid = [ssl.cert_time_to_seconds(item['notAfter']) > now for item in entries]
    if not any(valid) or all(valid):
        return default
    ders = default.get_ca_certs(binary_form=True)
    # Only narrow the current process's trust set. Do not add a CA, disable
    # hostname checks or change the user's Windows certificate store.
    bundle = ''.join(ssl.DER_cert_to_PEM_cert(der) for der, keep in zip(ders, valid, strict=True) if keep)
    return ssl.create_default_context(cadata=bundle)


def handlers():
    return NoRedirect(), HTTPSHandler(context=_windows_context())


class SearchFailure(ValueError):
    """A local error safe to show to the user and send back to the agent."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class SourceWarning(str):
    """A safe diagnostic from a provider, also usable in the legacy list of strings."""
    def __new__(cls, source, problem):
        message = super().__new__(cls, f'{source} · {problem}')
        message.code = problem.code
        return message


def failure(exc):
    if isinstance(exc, SearchFailure):
        return exc
    if isinstance(exc, HTTPError) and type(exc.code) is int and 100<=exc.code<=599:
        exc.close()
        hint = {401:'认证失败，请检查访问凭据',403:'访问受限或配额不足',
                429:'请求过多，请稍后再试'}.get(exc.code, '请求失败或被重定向')
        return SearchFailure('http_'+str(exc.code),f'HTTP {exc.code} {hint}')
    cause = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(cause, ssl.SSLCertVerificationError):
        if getattr(cause,'verify_code',None)==10:
            return SearchFailure('tls_expired','证书链已过期，请检查系统时间、代理和证书更新')
        return SearchFailure('tls_verify','证书校验未通过，请检查系统时间和受信任证书')
    if isinstance(cause, ssl.SSLError):
        return SearchFailure('tls','安全连接失败，请检查网络和代理')
    if isinstance(cause, TimeoutError):
        return SearchFailure('timeout','连接超时，请稍后重试')
    if isinstance(cause, socket.gaierror):
        return SearchFailure('dns','域名解析失败，请检查 DNS 或代理')
    if isinstance(exc, OSError):
        return SearchFailure('network','网络连接失败，请检查网络和代理')
    return SearchFailure('invalid_response','服务响应异常，未取得可用资料')

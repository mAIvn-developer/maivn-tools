"""HTTP transport and high-level client.

The runtime separates two concerns:

* :class:`HttpTransport` is the low-level interface that performs a single
  request and returns the raw response. The default implementation uses
  Python's standard library (:mod:`urllib`) so the package has no required
  third-party dependency. Tests typically supply
  :class:`maivn_tools.testing.MockTransport` instead.

* :class:`HttpClient` wraps a transport with retries, rate limiting,
  authentication, default headers, correlation IDs, and stable error
  normalization. Connector code should depend on the client and never on a
  particular transport implementation.
"""

# pyright: strict

from __future__ import annotations

import builtins
import contextvars
import json as _json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from typing_extensions import override

from ..auth.base import AuthStrategy, NoAuth
from .errors import (
    ConnectorError,
    RateLimitError,
    TimeoutError,
    TransportError,
    normalize_status_error,
)
from .rate_limits import TokenBucket
from .retries import RetryPolicy

# MARK: Constants

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_USER_AGENT = 'maivn-tools/0.1'
# Methods whose repetition has the effect of one request (RFC 9110 idempotent methods).
_REPLAY_SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS', 'PUT', 'DELETE'})
# Failures raised before any byte of the request left: name lookup, refused
# connection, failed certificate check in the TLS handshake.
_NOT_SENT_ERRORS = (socket.gaierror, ConnectionRefusedError, ssl.SSLCertVerificationError)
# Set once the current send has received any response (a redirect is one): from then on
# the request has reached the provider, whatever a later hop fails with.
_RESPONSE_SEEN: contextvars.ContextVar[bool] = contextvars.ContextVar(
    'maivn_tools_response_seen', default=False
)

# MARK: Request / response models


@dataclass
class HttpRequest:
    """A normalized HTTP request.

    The runtime mutates ``headers`` and ``params`` to attach auth and
    correlation metadata.
    """

    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    json: Any = None
    data: bytes | None = None
    timeout: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            'method': self.method,
            'url': self.url,
            'headers': dict(self.headers),
            'params': dict(self.params),
            'json': self.json,
            'data': self.data,
            'timeout': self.timeout,
        }


@dataclass
class HttpResponse:
    """A normalized HTTP response."""

    status: int
    headers: Mapping[str, str]
    body: bytes
    url: str

    def text(self, *, encoding: str = 'utf-8', errors: str = 'replace') -> str:
        """Return the response body decoded as text."""
        return self.body.decode(encoding, errors=errors)

    def json(self) -> Any:
        """Decode the response body as JSON.

        Raises :class:`ValueError` when the body is empty or not JSON.
        """
        if not self.body:
            raise ValueError('Response body is empty; cannot decode JSON')
        return _json.loads(self.body.decode('utf-8'))

    def header(self, name: str) -> str | None:
        """Return the value of ``name`` using case-insensitive lookup."""
        target = name.lower()
        for key, value in self.headers.items():
            if key.lower() == target:
                return value
        return None


# MARK: Transports


class HttpTransport(ABC):
    """Abstract HTTP transport.

    Implementations must convert an :class:`HttpRequest` into an
    :class:`HttpResponse`. Network errors must be raised as
    :class:`TransportError` (or :class:`TimeoutError`), not provider-specific
    exceptions.
    """

    @abstractmethod
    def send(self, request: HttpRequest) -> HttpResponse:
        """Send ``request`` and return the response."""


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep connector credentials within the original HTTP origin."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        _RESPONSE_SEEN.set(True)
        source = urllib.parse.urlsplit(req.full_url)
        target = urllib.parse.urlsplit(newurl)
        source_origin = (
            source.scheme,
            source.hostname,
            source.port or (443 if source.scheme == 'https' else 80),
        )
        target_origin = (
            target.scheme,
            target.hostname,
            target.port or (443 if target.scheme == 'https' else 80),
        )
        if source_origin != target_origin or target.username is not None:
            # A policy refusal is permanent; retrying could repeat the first request's effect.
            raise ConnectorError('Cross-origin or credential-bearing HTTP redirect refused')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class UrllibTransport(HttpTransport):
    """Default transport with same-origin redirects and reusable HTTP handlers."""

    def __init__(self) -> None:
        """Build handlers once per transport, including the redirect boundary."""
        self._opener = urllib.request.build_opener(_SameOriginRedirectHandler())

    def send(self, request: HttpRequest) -> HttpResponse:
        url = request.url
        # SSRF/LFI guard: urllib.request.urlopen also handles ``file:``,
        # ``ftp:`` and ``data:`` URLs. A connector (or a model-influenced URL)
        # pointing at ``file:///etc/passwd`` would otherwise read local files,
        # so reject anything that is not plain HTTP(S) before opening it.
        scheme = urllib.parse.urlparse(url).scheme.lower()
        if scheme not in ('http', 'https'):
            raise ValueError(
                f"Unsupported URL scheme {scheme!r}: only 'http' and 'https' are allowed"
            )
        if request.params:
            sep = '&' if urllib.parse.urlparse(url).query else '?'
            url = f'{url}{sep}{urllib.parse.urlencode(request.params, doseq=True)}'

        body: bytes | None = None
        headers = dict(request.headers)
        if request.json is not None:
            body = _json.dumps(request.json).encode('utf-8')
            headers.setdefault('Content-Type', 'application/json')
        elif request.data is not None:
            body = request.data

        urllib_request = urllib.request.Request(
            url=url,
            data=body,
            headers=headers,
            method=request.method.upper(),
        )
        timeout = request.timeout if request.timeout is not None else DEFAULT_TIMEOUT_SECONDS

        seen = _RESPONSE_SEEN.set(False)
        try:
            return self._open(urllib_request, timeout, url)
        finally:
            _RESPONSE_SEEN.reset(seen)

    def _open(
        self, urllib_request: urllib.request.Request, timeout: float, url: str
    ) -> HttpResponse:
        try:
            with self._opener.open(urllib_request, timeout=timeout) as resp:
                return HttpResponse(
                    status=resp.getcode(),
                    headers={k: v for k, v in resp.headers.items()},
                    body=resp.read(),
                    url=resp.geturl(),
                )
        except urllib.error.HTTPError as exc:
            return HttpResponse(
                status=exc.code,
                headers={k: v for k, v in exc.headers.items()} if exc.headers else {},
                body=exc.read() if hasattr(exc, 'read') else b'',
                url=url,
            )
        except urllib.error.URLError as exc:
            reason = getattr(exc, 'reason', exc)
            if 'timed out' in str(reason).lower():
                raise TimeoutError(f'Request to {url} timed out') from exc
            raise TransportError(
                f'Request to {url} failed: {reason}',
                request_sent=_RESPONSE_SEEN.get() or not isinstance(reason, _NOT_SENT_ERRORS),
            ) from exc
        except TimeoutError:
            raise
        except builtins.TimeoutError as exc:
            # A socket read timeout (an OSError) is still a timeout to callers.
            raise TimeoutError(f'Request to {url} timed out') from exc
        except OSError as exc:
            raise TransportError(
                f'Request to {url} failed: {exc}',
                request_sent=_RESPONSE_SEEN.get() or not isinstance(exc, _NOT_SENT_ERRORS),
            ) from exc


# MARK: Client


class HttpClient:
    """Connector-facing HTTP client with retries, rate limits, and auth.

    Args:
        base_url: Optional base URL prepended to relative request paths.
        transport: Transport implementation. Defaults to
            :class:`UrllibTransport`.
        auth: :class:`AuthStrategy` applied to every request.
        retry: :class:`RetryPolicy` controlling retries.
        rate_limit: Optional :class:`TokenBucket` enforcing throttling.
        default_headers: Headers merged into every request. Per-request
            headers win on conflict.
        timeout: Default timeout in seconds for outgoing requests.
        user_agent: ``User-Agent`` to send when no override is supplied.
        sleep: Sleep function. Overridable for tests.
        redact: Secret values the connector puts in URLs itself (a token in
            the path). Errors raised by the client never contain them, nor the
            query-parameter values the auth strategy adds.
        idempotency_header: Header the provider honors as an idempotency
            key (``Idempotency-Key`` for Stripe and Mastodon). GET, HEAD,
            OPTIONS, PUT and DELETE are retried; any other method is retried
            only when it carries this header, or when the transport failed
            before sending it. A POST that may have taken effect is never
            sent twice.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: HttpTransport | None = None,
        auth: AuthStrategy | None = None,
        retry: RetryPolicy | None = None,
        rate_limit: TokenBucket | None = None,
        default_headers: Mapping[str, str] | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        user_agent: str = DEFAULT_USER_AGENT,
        sleep: Callable[[float], object] = time.sleep,
        redact: Iterable[str] = (),
        idempotency_header: str | None = None,
    ) -> None:
        self._base_url = base_url.rstrip('/') if base_url else None
        self._transport = transport or UrllibTransport()
        self._auth = auth or NoAuth()
        self._retry = retry or RetryPolicy()
        self._rate_limit = rate_limit
        self._default_headers = dict(default_headers or {})
        self._default_headers.setdefault('User-Agent', user_agent)
        self._timeout = timeout
        self._sleep = sleep
        self._redact = tuple(value for value in redact if value)
        self._idempotency_header = idempotency_header

    @property
    def idempotency_header(self) -> str | None:
        """Return the idempotency header the connector declared, if any."""
        return self._idempotency_header

    @property
    def auth(self) -> AuthStrategy:
        """Return the configured auth strategy."""
        return self._auth

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json: Any = None,
        data: bytes | None = None,
        timeout: float | None = None,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> HttpResponse:
        """Issue an HTTP request and return the response.

        Raises:
            ProviderError: When the response carries a 4xx or 5xx status the
                runtime maps to a stable provider error.
            TransportError: When the underlying transport fails.
        """
        url = self._resolve_url(path)
        merged_headers: dict[str, str] = dict(self._default_headers)
        merged_headers.update(headers or {})
        merged_headers.setdefault('X-Request-ID', correlation_id or uuid.uuid4().hex)
        if idempotency_key is not None:
            merged_headers.setdefault('Idempotency-Key', idempotency_key)
        request = HttpRequest(
            method=method.upper(),
            url=url,
            headers=merged_headers,
            params=dict(params or {}),
            json=json,
            data=data,
            timeout=timeout if timeout is not None else self._timeout,
        )
        supplied = dict(request.params)
        applied = self._auth.apply(request.to_dict())
        request.headers = dict(applied.get('headers') or {})
        request.params = dict(applied.get('params') or {})
        # Query parameters the auth strategy added carry credentials.
        secrets = (
            *self._redact,
            *(
                str(value)
                for key, value in request.params.items()
                if value and (key not in supplied or supplied[key] != value)
            ),
        )
        try:
            return self._send_with_retry(request)
        except Exception as error:
            # Any exception can quote the URL (http.client.InvalidURL does).
            _redact_error(error, secrets)
            raise

    def get(self, path: str, **kwargs: Any) -> HttpResponse:
        return self.request('GET', path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> HttpResponse:
        return self.request('POST', path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> HttpResponse:
        return self.request('PUT', path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> HttpResponse:
        return self.request('PATCH', path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> HttpResponse:
        return self.request('DELETE', path, **kwargs)

    def _resolve_url(self, path: str) -> str:
        if path.startswith(('http://', 'https://')):
            return path
        if self._base_url is None:
            raise ValueError(
                f'Relative path supplied to HttpClient without a base_url. path={path!r}'
            )
        if path.startswith('/'):
            return f'{self._base_url}{path}'
        return f'{self._base_url}/{path}'

    def _replay_safe(self, request: HttpRequest) -> bool:
        """Return True when sending ``request`` again cannot repeat its effect."""
        if request.method.upper() in _REPLAY_SAFE_METHODS:
            return True
        if self._idempotency_header is None:
            return False
        wanted = self._idempotency_header.lower()
        return any(
            key.lower() == wanted and value.strip() for key, value in request.headers.items()
        )

    def _send_with_retry(self, request: HttpRequest) -> HttpResponse:
        replay_safe = self._replay_safe(request)
        attempt = 1
        while True:
            self._await_rate_limit()
            try:
                response = self._transport.send(request)
            except ConnectorError as exc:
                unsent = isinstance(exc, TransportError) and not exc.request_sent
                if not (replay_safe or unsent) or not self._retry.should_retry(attempt, exc):
                    raise
                self._sleep(self._retry.backoff_seconds(attempt))
                attempt += 1
                continue

            if response.status < 400:
                return response

            error = self._build_error(response)
            # A response means the request arrived: replay it only when that is safe.
            if not replay_safe or not self._retry.should_retry(attempt, error):
                raise error

            retry_after: float | None = None
            if isinstance(error, RateLimitError):
                retry_after = error.retry_after_seconds
            self._sleep(self._retry.backoff_seconds(attempt, retry_after_seconds=retry_after))
            attempt += 1

    def _await_rate_limit(self) -> None:
        if self._rate_limit is None:
            return
        while not self._rate_limit.try_acquire():
            self._sleep(self._rate_limit.time_until_available())

    @staticmethod
    def _build_error(response: HttpResponse) -> ConnectorError:
        retry_after_header = response.header('Retry-After')
        retry_after_seconds: float | None = None
        if retry_after_header:
            try:
                retry_after_seconds = float(retry_after_header)
            except ValueError:
                retry_after_seconds = None
        message = _summarize_body(response)
        return normalize_status_error(
            response.status,
            message,
            detail={'url': response.url, 'headers': dict(response.headers)},
            retry_after_seconds=retry_after_seconds,
        )


# MARK: Helpers

_REDACTED = '[REDACTED]'


def _secret_pattern(secret: str) -> str:
    """Match ``secret`` however a URL encoder wrote it.

    Each character may appear literally or as its UTF-8 percent-escapes in
    either case, and a space also as ``+``, so ``quote``, ``quote_plus``,
    partial or mixed encodings and lower-case escapes all match.
    """
    parts: list[str] = []
    for character in secret:
        escaped = ''.join(
            '%' + ''.join(f'[{digit.upper()}{digit.lower()}]' for digit in f'{byte:02X}')
            for byte in character.encode('utf-8')
        )
        options = [re.escape(character), escaped]
        if character == ' ':
            options.append(r'\+')
        parts.append(f'(?:{"|".join(options)})')
    return ''.join(parts)


def _redact_error(error: BaseException, secrets: Sequence[str]) -> None:
    """Replace every secret, in any URL encoding, in the error and its causes.

    Covers the message arguments, a ``ConnectorError``'s ``detail``, and every
    exception in the ``__cause__``/``__context__`` chain.
    """
    unique = sorted({secret for secret in secrets if secret}, key=len, reverse=True)
    if not unique:
        return
    pattern = re.compile('|'.join(_secret_pattern(secret) for secret in unique))

    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return pattern.sub(_REDACTED, value)
        if isinstance(value, dict):
            return {key: clean(item) for key, item in cast('dict[Any, Any]', value).items()}
        if isinstance(value, list | tuple):
            items = [clean(item) for item in cast('list[Any] | tuple[Any, ...]', value)]
            return items if isinstance(value, list) else tuple(items)
        return value

    seen: set[int] = set()
    current: BaseException | None = error
    pending: list[BaseException] = []
    while current is not None or pending:
        if current is None:
            current = pending.pop()
        if id(current) in seen:
            current = None
            continue
        seen.add(id(current))
        current.args = tuple(clean(argument) for argument in current.args)
        if isinstance(current, ConnectorError):
            current.detail = clean(current.detail)
        if current.__context__ is not None and current.__context__ is not current.__cause__:
            pending.append(current.__context__)
        current = current.__cause__


def _summarize_body(response: HttpResponse) -> str:
    snippet: str
    try:
        body = response.text()
    except UnicodeDecodeError:
        body = '<binary body>'
    snippet = body.strip()
    if len(snippet) > 200:
        snippet = snippet[:200] + '...'
    return f'HTTP {response.status} for {response.url}: {snippet or "<empty body>"}'

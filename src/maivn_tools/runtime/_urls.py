"""Caller-supplied URLs a connector is about to call.

A webhook URL passed to a tool is chosen by the model, so it is checked
against the hosts the provider documents before any request: https only, no
credentials in the URL, the default port, and a host on the provider's
allowlist. Anything else (cloud metadata addresses, localhost, look-alike
domains) is refused.
"""

# pyright: strict

from __future__ import annotations

import re
import urllib.parse

# RFC 1123 label: letters, digits and inner hyphens, 1-63 characters.
_LABEL = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?')


def require_provider_url(
    url: str,
    *,
    name: str,
    hosts: tuple[str, ...] = (),
    host_suffixes: tuple[str, ...] = (),
) -> str:
    """Return ``url`` when it is https on an allowed host; raise ``ValueError`` otherwise.

    ``hosts`` match exactly; ``host_suffixes`` (``'.make.com'``) match a
    subdomain. Hosts compare case-insensitively.
    """
    allowed = ', '.join([*hosts, *(f'*{suffix}' for suffix in host_suffixes)])
    message = f'{name} must be an https URL on {allowed}'
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise ValueError(message) from error
    host = (parts.hostname or '').lower()
    on_allowlist = host in {item.lower() for item in hosts} or any(
        host.endswith(suffix.lower()) and len(host) > len(suffix) for suffix in host_suffixes
    )
    if (
        parts.scheme != 'https'
        or not on_allowlist
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
    ):
        raise ValueError(message)
    return url


def require_dns_label(value: object, *, name: str) -> str:
    """Return ``value`` when it is one RFC 1123 host label (a provider subdomain)."""
    if not isinstance(value, str) or _LABEL.fullmatch(value) is None:
        message = f'{name} must be a single host label (letters, digits and hyphens)'
        raise ValueError(message)
    return value


_ALNUM_WORDS = r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*'
# ``orgname-accountname`` or ``locator[.region[.cloud]]`` (Snowflake account identifiers).
_SNOWFLAKE_ACCOUNT = re.compile(
    r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+'
    rf'|[A-Za-z0-9]+(?:\.{_ALNUM_WORDS}(?:\.(?:aws|azure|gcp))?)?',
    re.IGNORECASE,
)


def require_snowflake_account(value: object, *, name: str) -> str:
    """Return ``value`` when it is a documented Snowflake account identifier.

    Accepted: ``orgname-accountname`` and the legacy locator forms
    ``locator``, ``locator.region`` and ``locator.region.cloud`` (cloud is
    ``aws``, ``azure`` or ``gcp``). Anything else raises ``ValueError``.
    """
    if (
        not isinstance(value, str)
        or len(value) > 253
        or _SNOWFLAKE_ACCOUNT.fullmatch(value) is None
    ):
        message = (
            f'{name} must be orgname-accountname or locator.region[.cloud] '
            '(aws, azure or gcp), without scheme, path, port or credentials'
        )
        raise ValueError(message)
    return value


def require_hostname(value: object, *, name: str) -> str:
    """Return ``value`` when it is a bare hostname: dot-separated RFC 1123 labels."""
    if (
        not isinstance(value, str)
        or len(value) > 253
        or not all(_LABEL.fullmatch(label) for label in value.split('.'))
    ):
        message = f'{name} must be a bare hostname (no scheme, path, port or credentials)'
        raise ValueError(message)
    return value


def require_https_base_url(value: str, *, name: str) -> str:
    """Return ``value`` when it is an https URL on a valid host, without credentials,
    query or fragment (a path and a port are allowed)."""
    message = f'{name} must be an https URL on a valid host'
    try:
        parts = urllib.parse.urlsplit(value)
        _ = parts.port
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError(message) from error
    if (
        parts.scheme != 'https'
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or not parts.hostname
    ):
        raise ValueError(message)
    try:
        require_hostname(parts.hostname, name=name)
    except ValueError as error:
        raise ValueError(message) from error
    return value

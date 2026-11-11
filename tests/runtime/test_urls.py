# pyright: strict
"""Configuration values that become hosts are validated (U06-D5)."""

from __future__ import annotations

import pytest

from maivn_tools.runtime._urls import require_dns_label, require_hostname, require_https_base_url


@pytest.mark.parametrize('value', ['us1', 'acme', 'my-team-01', 'A1'])
def test_labels_accepted(value: str) -> None:
    assert require_dns_label(value, name='site') == value


@pytest.mark.parametrize(
    'value', ['', 'evil.example/x#', 'a.b', '-x', 'x-', 'a b', 'a@b', 'x' * 64, 'é']
)
def test_labels_refused(value: str) -> None:
    with pytest.raises(ValueError, match='site must be a single host label'):
        require_dns_label(value, name='site')


@pytest.mark.parametrize('value', ['dev-1.us.auth0.com', 'xy12345.us-east-2.aws', 'acme'])
def test_hostnames_accepted(value: str) -> None:
    assert require_hostname(value, name='domain') == value


@pytest.mark.parametrize(
    'value', ['', 'evil.example/x', 'a..b', 'host:443', 'user@host', 'https://host', 'a.' * 130]
)
def test_hostnames_refused(value: str) -> None:
    with pytest.raises(ValueError, match='domain must be a bare hostname'):
        require_hostname(value, name='domain')


@pytest.mark.parametrize(
    'value',
    ['https://acme.okta.com', 'https://k8s.example.test:6443', 'https://bi.example.test/metabase/'],
)
def test_https_base_urls_accepted(value: str) -> None:
    assert require_https_base_url(value, name='base_url') == value


@pytest.mark.parametrize(
    'value',
    [
        'http://acme.okta.com',
        'https://user:pw@acme.okta.com',
        'https://acme.okta.com?x=1',
        'https://acme.okta.com#f',
        'acme.okta.com',
        'https://',
        'https://bad_host.example',
        'https://acme.okta.com:99999',
    ],
)
def test_https_base_urls_refused(value: str) -> None:
    with pytest.raises(ValueError, match='base_url must be an https URL'):
        require_https_base_url(value, name='base_url')

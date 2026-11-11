# pyright: strict
"""Partner-hub webhook tools only call the provider's own hosts (U06-D1)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from maivn_tools.connectors.partner_hubs.make import MakeToolSet
from maivn_tools.connectors.partner_hubs.n8n import N8nToolSet
from maivn_tools.connectors.partner_hubs.pipedream import PipedreamToolSet
from maivn_tools.connectors.partner_hubs.workato import WorkatoToolSet
from maivn_tools.testing import MockTransport, json_response

REFUSED_EVERYWHERE = (
    'http://169.254.169.254/latest/meta-data/iam',
    'https://169.254.169.254/latest/meta-data/iam',
    'https://localhost:8080/hook',
    'https://127.0.0.1/hook',
    'https://evil.example.test/hook',
    'ftp://hook.eu1.make.com/x',
    '/relative/hook',
)


def _make(transport: MockTransport) -> Callable[[str], Any]:
    toolset = MakeToolSet(
        base_url='https://eu1.make.com/api/v2', api_token='t', transport=transport
    )
    return lambda url: toolset.trigger_webhook(webhook_url=url, payload={'a': 1})


def _n8n(transport: MockTransport) -> Callable[[str], Any]:
    toolset = N8nToolSet(base_url='https://n8n.acme.test/api/v1', api_key='k', transport=transport)
    return lambda url: toolset.trigger_webhook(webhook_url=url, payload={'a': 1})


def _pipedream(transport: MockTransport) -> Callable[[str], Any]:
    toolset = PipedreamToolSet(api_token='t', transport=transport)
    return lambda url: toolset.invoke_http_trigger(trigger_url=url, payload={'a': 1})


def _workato(transport: MockTransport) -> Callable[[str], Any]:
    toolset = WorkatoToolSet(api_token='t', transport=transport)
    return lambda url: toolset.run_recipe_trigger(trigger_url=url, payload={'a': 1})


CASES: list[tuple[Callable[[MockTransport], Callable[[str], Any]], str, tuple[str, ...]]] = [
    (
        _make,
        'https://hook.eu1.make.com/abc123',
        (
            'http://hook.eu1.make.com/abc123',
            'https://hook.eu1.make.com.evil.test/abc',
            'https://user@hook.eu1.make.com/abc',
            'https://hook.eu1.make.com:8443/abc',
            'https://notmake.com/abc',
        ),
    ),
    (
        _n8n,
        'https://n8n.acme.test/webhook/order-created',
        ('http://n8n.acme.test/webhook/x', 'https://other.acme.test/webhook/x'),
    ),
    (
        _pipedream,
        'https://eo1abc.m.pipedream.net',
        ('https://pipedream.net.evil.test/x', 'https://evil.pipedream.net/x'),
    ),
    (
        _workato,
        'https://webhooks.workato.com/webhooks/rest/abc/new-order',
        ('http://webhooks.workato.com/x', 'https://workato.com.evil.test/x'),
    ),
]


@pytest.mark.parametrize(('factory', 'allowed', 'refused'), CASES)
def test_only_provider_hosts_over_https_are_called(
    factory: Callable[[MockTransport], Callable[[str], Any]],
    allowed: str,
    refused: tuple[str, ...],
) -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'accepted': True}))
    trigger = factory(transport)

    for url in (*REFUSED_EVERYWHERE, *refused):
        with pytest.raises(ValueError, match='https URL on'):
            trigger(url)
    assert transport.requests == []

    trigger(allowed)
    assert [request.url for request in transport.requests] == [allowed]

# pyright: strict
"""The Zapier trigger result never carries the secret catch-hook URL (U06-D20)."""

from __future__ import annotations

import json

import pytest

from maivn_tools.connectors.partner_hubs.zapier import ZapierConnector
from maivn_tools.runtime.errors import ProviderError
from maivn_tools.testing import MockTransport, json_response

HOOK = 'https://hooks.zapier.com/hooks/catch/123456/abcdef/'


def test_trigger_result_names_the_webhook_without_its_url() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'status': 'success'}))
    (trigger,) = ZapierConnector(webhook_urls={'new_lead': HOOK}, transport=transport).tools()

    result = trigger({'email': 'a@example.test'})

    assert result == {'status': 200, 'webhook': 'new_lead', 'delivered': True}
    assert 'catch/123456' not in json.dumps(result)
    assert 'catch/123456' not in (trigger.__doc__ or '')
    assert transport.requests[0].url == HOOK


def test_a_failed_delivery_does_not_reveal_the_url_either() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'error': 'bad'}, status=400, url=HOOK))
    (trigger,) = ZapierConnector(webhook_urls={'new_lead': HOOK}, transport=transport).tools()

    with pytest.raises(ProviderError) as caught:
        trigger({'email': 'a@example.test'})

    text = str(caught.value) + json.dumps(caught.value.detail, default=str)
    assert 'catch/123456' not in text

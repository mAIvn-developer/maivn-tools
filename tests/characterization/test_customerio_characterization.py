# pyright: strict
"""Characterization tests for the Customer.io connector (Track API + App API)."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.customerio import CustomerIOToolSet
from maivn_tools.testing import MockTransport, json_response


def _cio(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    defaults: dict[str, Any] = {
        'track_site_id': 'site-1',
        'track_api_key': 'track-secret',
        'app_api_key': 'app-secret',
    }
    defaults.update(kwargs)
    return CustomerIOToolSet(transport=transport, **defaults), transport


def test_constructor_validation() -> None:
    with pytest.raises(ValueError, match="region must be 'us' or 'eu'"):
        CustomerIOToolSet(app_api_key='k', region='ap')
    with pytest.raises(ValueError, match='provide app_api_key or track_site_id'):
        CustomerIOToolSet()
    with pytest.raises(ValueError, match='provide app_api_key or track_site_id'):
        CustomerIOToolSet(track_site_id='s')
    with pytest.raises(ValueError, match='provide app_api_key or track_site_id'):
        CustomerIOToolSet(track_api_key='k')
    CustomerIOToolSet(app_api_key='k')
    CustomerIOToolSet(track_site_id='s', track_api_key='k')


def test_clients_are_scoped_by_credentials_and_region() -> None:
    both, _ = _cio()
    only_app = CustomerIOToolSet(app_api_key='k')
    only_track = CustomerIOToolSet(track_site_id='s', track_api_key='k')
    assert both.track_client is not None
    assert both.app_client is not None
    assert only_app.track_client is None
    assert only_app.app_client is not None
    assert only_track.app_client is None
    assert only_track.track_client is not None
    assert CustomerIOToolSet._auth_for(both.app_client) is both.app_client.auth  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001


def test_missing_credentials_raise_runtime_errors() -> None:
    only_app = CustomerIOToolSet(app_api_key='k')
    only_track = CustomerIOToolSet(track_site_id='s', track_api_key='k')
    for call in (
        lambda: only_app.identify('c1', {}),
        lambda: only_app.delete_customer('c1'),
        lambda: only_app.track_event('c1', name='e'),
        lambda: only_app.track_anonymous_event(name='e'),
    ):
        with pytest.raises(RuntimeError, match='Track API credentials not configured'):
            call()
    for call in (
        lambda: only_track.send_transactional(
            transactional_message_id=1, to='a@example.test', identifiers={'id': '1'}
        ),
        only_track.list_segments,
        only_track.list_broadcasts,
        lambda: only_track.trigger_broadcast(1),
        only_track.list_campaigns,
        lambda: only_track.get_customer(email='a@example.test'),
    ):
        with pytest.raises(RuntimeError, match='App API key not configured'):
            call()


@pytest.mark.parametrize(
    ('region', 'track_host', 'app_host'),
    [
        ('us', 'https://track.customer.io', 'https://api.customer.io'),
        ('eu', 'https://track-eu.customer.io', 'https://api-eu.customer.io'),
    ],
)
def test_regional_hosts_and_credentials_do_not_cross(
    region: str, track_host: str, app_host: str
) -> None:
    tool, transport = _cio({}, {'segments': []}, region=region)
    tool.identify('c1', {'email': 'a@example.test'})
    tool.list_segments()
    track, app = transport.requests
    assert track.url == f'{track_host}/api/v1/customers/c1'
    assert track.method == 'PUT'
    assert (
        base64.b64decode(track.headers['Authorization'].removeprefix('Basic ')).decode()
        == 'site-1:track-secret'
    )
    assert app.url == f'{app_host}/v1/segments'
    assert app.headers['Authorization'] == 'Bearer app-secret'
    assert 'track-secret' not in app.headers['Authorization']
    assert 'app-secret' not in track.headers['Authorization']


def test_track_api_requests() -> None:
    tool, transport = _cio(*[{}] * 7)
    assert tool.identify('c1', {'plan': 'pro'}) == {'id': 'c1', 'status': 200}
    tool.identify('c2', {})
    assert tool.delete_customer('c1') == {'id': 'c1', 'deleted': True, 'status': 200}
    assert tool.track_event('c1', name='purchase') == {
        'customer_id': 'c1',
        'name': 'purchase',
        'status': 200,
    }
    tool.track_event('c1', name='purchase', data={'sku': 'x'}, timestamp=1_700_000_000)
    assert tool.track_anonymous_event(name='visit') == {'name': 'visit', 'status': 200}
    tool.track_anonymous_event(name='visit', data={'path': '/'}, anonymous_id='anon-1')
    base = 'https://track.customer.io'
    got = [(r.method, r.url.removeprefix(base), r.json_body) for r in transport.requests]
    assert got == [
        ('PUT', '/api/v1/customers/c1', {'plan': 'pro'}),
        ('PUT', '/api/v1/customers/c2', {}),
        ('DELETE', '/api/v1/customers/c1', None),
        ('POST', '/api/v1/customers/c1/events', {'name': 'purchase'}),
        (
            'POST',
            '/api/v1/customers/c1/events',
            {'name': 'purchase', 'data': {'sku': 'x'}, 'timestamp': 1_700_000_000},
        ),
        ('POST', '/api/v1/events', {'name': 'visit'}),
        (
            'POST',
            '/api/v1/events',
            {'name': 'visit', 'data': {'path': '/'}, 'anonymous_id': 'anon-1'},
        ),
    ]


def test_send_transactional_payload() -> None:
    tool, transport = _cio({'delivery_id': 'd1'}, {'delivery_id': 'd2'})
    assert tool.send_transactional(
        transactional_message_id='welcome', to='a@example.test', identifiers={'id': 'c1'}
    ) == {'delivery_id': 'd1'}
    tool.send_transactional(
        transactional_message_id=7,
        to='a@example.test',
        identifiers={'email': 'a@example.test'},
        message_data={'name': 'Ada'},
        from_address='noreply@example.test',
        subject='Hi',
        body='<p>x</p>',
    )
    first, second = transport.requests
    assert (first.method, first.url) == ('POST', 'https://api.customer.io/v1/send/email')
    assert first.json_body == {
        'transactional_message_id': 'welcome',
        'to': 'a@example.test',
        'identifiers': {'id': 'c1'},
    }
    assert second.json_body == {
        'transactional_message_id': 7,
        'to': 'a@example.test',
        'identifiers': {'email': 'a@example.test'},
        'message_data': {'name': 'Ada'},
        'from': 'noreply@example.test',
        'subject': 'Hi',
        'body': '<p>x</p>',
    }


_LISTS: list[tuple[str, str, str, dict[str, Any], dict[str, Any], str]] = [
    (
        'list_segments',
        '/v1/segments',
        'segments',
        {'id': 3, 'name': 'VIPs', 'description': 'd', 'type': 'dynamic', 'state': 'built'},
        {
            'segment_ref': 'segment_1',
            'name': 'VIPs',
            'description': 'd',
            'type': 'dynamic',
            'state': 'built',
        },
        'segment_id',
    ),
    (
        'list_broadcasts',
        '/v1/broadcasts',
        'broadcasts',
        {'id': 4, 'name': 'Launch', 'state': 'sent', 'type': 'email', 'created': 1700000000},
        {
            'broadcast_ref': 'broadcast_1',
            'name': 'Launch',
            'state': 'sent',
            'type': 'email',
            'created': 1700000000,
        },
        'broadcast_id',
    ),
    (
        'list_campaigns',
        '/v1/campaigns',
        'campaigns',
        {
            'id': 5,
            'name': 'Onboarding',
            'state': 'active',
            'type': 'triggered',
            'created': 1700000001,
        },
        {
            'campaign_ref': 'campaign_1',
            'name': 'Onboarding',
            'state': 'active',
            'type': 'triggered',
            'created': 1700000001,
        },
        'campaign_id',
    ),
]


@pytest.mark.parametrize(('method', 'path', 'key', 'item', 'expected', 'id_key'), _LISTS)
def test_app_listings(  # noqa: PLR0913
    method: str, path: str, key: str, item: dict[str, Any], expected: dict[str, Any], id_key: str
) -> None:
    tool, transport = _cio({key: [item, 'junk']}, {key: [item]}, {key: None}, {'raw': True})
    with_ids = getattr(tool, method)(include_ids=True)
    assert transport.requests[0].url == f'https://api.customer.io{path}'
    assert with_ids == {key: [{**expected, id_key: item['id']}], 'count': 1}
    assert getattr(tool, method)() == {key: [expected], 'count': 1}
    assert getattr(tool, method)() == {key: [], 'count': 0}
    assert getattr(tool, method)(include_raw=True) == {'raw': True}


def test_trigger_broadcast_payloads() -> None:
    tool, transport = _cio({'id': 1}, {'id': 2})
    tool.trigger_broadcast(12)
    tool.trigger_broadcast(12, ids=['c1'], emails=['a@example.test'], data={'x': 1})
    assert transport.requests[0].url == 'https://api.customer.io/v1/campaigns/12/triggers'
    assert transport.requests[0].json_body == {}
    assert transport.requests[1].json_body == {
        'ids': ['c1'],
        'emails': ['a@example.test'],
        'data': {'x': 1},
    }


def test_get_customer_by_id_or_email() -> None:
    tool, transport = _cio({'customer': {}}, {'results': []}, {'x': 1})
    tool.get_customer(customer_id='c1')
    tool.get_customer(email='a@example.test')
    tool.get_customer(email='ignored@example.test', customer_id='c2')
    assert (transport.requests[0].url, transport.requests[0].params) == (
        'https://api.customer.io/v1/customers/c1/attributes',
        {},
    )
    assert (transport.requests[1].url, transport.requests[1].params) == (
        'https://api.customer.io/v1/customers',
        {'email': 'a@example.test'},
    )
    assert transport.requests[2].url.endswith('/v1/customers/c2/attributes')


def test_validation_errors_are_raised_before_any_request() -> None:
    tool, transport = _cio()
    calls = [
        (lambda: tool.identify('', {}), 'customer_id must be a non-empty string'),
        (lambda: tool.delete_customer(''), 'customer_id must be a non-empty string'),
        (lambda: tool.track_event('', name='e'), 'customer_id and name must be non-empty'),
        (lambda: tool.track_event('c', name=''), 'customer_id and name must be non-empty'),
        (lambda: tool.track_anonymous_event(name=''), 'name must be a non-empty string'),
        (
            lambda: tool.send_transactional(
                transactional_message_id=1, to='', identifiers={'id': '1'}
            ),
            'to and identifiers',
        ),
        (
            lambda: tool.send_transactional(
                transactional_message_id=1, to='a@example.test', identifiers={}
            ),
            'to and identifiers',
        ),
        (tool.get_customer, 'provide email or customer_id'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []

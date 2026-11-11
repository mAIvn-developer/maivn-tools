# pyright: strict
"""Characterization of the Klaviyo tools: revision header, JSON:API bodies, summaries."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest

from maivn_tools.connectors.klaviyo import KlaviyoToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://a.klaviyo.com'


def _kl() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return KlaviyoToolSet(api_key='pk_fake', transport=transport), transport


def _item(**attributes: Any) -> dict[str, Any]:
    return {'id': 'id-1', 'attributes': attributes}


# MARK: - Construction


def test_headers_and_revision() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        KlaviyoToolSet(api_key='')
    kl, transport = _kl()
    transport.enqueue(json_response({'data': []}))
    kl.list_metrics()
    headers = transport.requests[0].headers
    assert headers['Authorization'] == 'Klaviyo-API-Key pk_fake'
    assert headers['revision'] == '2025-04-15'
    assert headers['Accept'] == 'application/vnd.api+json'
    assert headers['Content-Type'] == 'application/vnd.api+json'
    pinned_transport = MockTransport()
    pinned_transport.enqueue(json_response({}))
    pinned = KlaviyoToolSet(
        api_key='k',
        revision='2024-10-15',
        base_url='https://kl.example.test/',
        transport=pinned_transport,
    )
    pinned.list_metrics()
    assert pinned_transport.requests[0].headers['revision'] == '2024-10-15'
    assert pinned_transport.requests[0].url == 'https://kl.example.test/api/metrics'
    assert kl.client is kl.client


# MARK: - Table-driven listings

_LISTINGS: list[tuple[str, str, str, str, str, dict[str, Any]]] = [
    ('list_profiles', '/api/profiles', 'profiles', 'profile', 'profile_id', {}),
    ('list_lists', '/api/lists', 'lists', 'list', 'list_id', {}),
    ('list_campaigns', '/api/campaigns', 'campaigns', 'campaign', 'campaign_id', {}),
    ('list_flows', '/api/flows', 'flows', 'flow', 'flow_id', {}),
]


@pytest.mark.parametrize(('tool', 'path', 'key', 'ref', 'id_key', 'args'), _LISTINGS)
def test_listing_tools_validate_page_size_and_shape_results(  # noqa: PLR0913
    tool: str, path: str, key: str, ref: str, id_key: str, args: dict[str, Any]
) -> None:
    kl, transport = _kl()
    call = cast('Callable[..., Any]', getattr(kl, tool))
    for bad in (0, 101):
        with pytest.raises(ValueError, match='page_size must be between 1 and 100'):
            call(**args, page_size=bad)
    assert transport.requests == []
    body = {'data': [_item(name='A', first_name='Ann', email='a@example.test'), 'junk', _item()]}
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    with_ids = call(**args, page_size=5, include_ids=True)
    plain = call(**args)
    raw = call(**args, include_raw=True)
    assert transport.requests[0].url == f'{BASE}{path}'
    assert transport.requests[0].params['page[size]'] == 5
    assert transport.requests[1].params['page[size]'] == 20
    assert raw == body
    assert with_ids['count'] == 2
    assert len(with_ids[key]) == 2
    assert with_ids[key][0][f'{ref}_ref'] == f'{ref}_1'
    assert with_ids[key][1][f'{ref}_ref'] == f'{ref}_3'
    assert with_ids[key][0][id_key] == 'id-1'
    assert id_key not in plain[key][0]


def test_profile_listing_parameters_and_summary() -> None:
    kl, transport = _kl()
    transport.enqueue(
        json_response(
            {
                'data': [
                    _item(
                        first_name='Ann',
                        last_name='Lee',
                        email='a@example.test',
                        phone_number='+15550100',
                        subscriptions={'email': True},
                    ),
                    _item(email='only@example.test'),
                    {'id': 'x', 'attributes': 'bad'},
                ],
                'links': {'next': 'https://a.klaviyo.com/api/profiles?page[cursor]=nxt'},
            }
        )
    )
    transport.enqueue(json_response({'data': None, 'links': 'bad'}))
    result = kl.list_profiles(
        filter='equals(email,"a@example.test")', sort='-created', page_cursor='cur', page_size=10
    )
    empty = kl.list_profiles()
    assert transport.requests[0].params == {
        'page[size]': 10,
        'filter': 'equals(email,"a@example.test")',
        'sort': '-created',
        'page[cursor]': 'cur',
    }
    assert transport.requests[1].params == {'page[size]': 20}
    ann, only, bare = result['profiles']
    assert ann == {
        'profile_ref': 'profile_1',
        'name': 'Ann Lee',
        'email': 'a@example.test',
        'phone_number': '+15550100',
        'subscriptions': {'email': True},
    }
    assert only['name'] == 'only@example.test'
    assert bare['name'] == ''
    assert result['next_cursor'].endswith('nxt')
    assert empty == {'profiles': [], 'count': 0, 'next_cursor': None}


def test_campaign_filter_and_summary() -> None:
    kl, transport = _kl()
    transport.enqueue(
        json_response(
            {'data': [_item(name='Spring', status='Draft', created_at='c', send_time='s')]}
        )
    )
    transport.enqueue(json_response({'data': []}))
    result = kl.list_campaigns(filter='equals(messages.channel,"email")', page_size=3)
    kl.list_campaigns()
    assert transport.requests[0].params == {
        'page[size]': 3,
        'filter': 'equals(messages.channel,"email")',
    }
    assert 'filter' not in transport.requests[1].params
    assert result['campaigns'][0] == {
        'campaign_ref': 'campaign_1',
        'name': 'Spring',
        'status': 'Draft',
        'created_at': 'c',
        'send_time': 's',
    }


# MARK: - Writes


def test_profile_mutations() -> None:
    kl, transport = _kl()
    for _ in range(5):
        transport.enqueue(json_response({'data': {}}))
    kl.get_profile('01ABC')
    kl.create_profile(email='a@example.test')
    kl.create_profile(
        email='b@example.test',
        phone_number='+15550101',
        attributes={'first_name': 'Bea', 'email': 'ignored'},
    )
    kl.create_profile(phone_number='+15550102')
    kl.update_profile('01ABC', {'first_name': 'New'})
    got, email_only, full, phone_only, updated = transport.requests
    assert got.url == f'{BASE}/api/profiles/01ABC'
    assert email_only.json_body == {
        'data': {'type': 'profile', 'attributes': {'email': 'a@example.test'}}
    }
    assert full.json_body['data']['attributes'] == {
        'first_name': 'Bea',
        'email': 'b@example.test',
        'phone_number': '+15550101',
    }
    assert phone_only.json_body['data']['attributes'] == {'phone_number': '+15550102'}
    assert (updated.method, updated.url) == ('PATCH', f'{BASE}/api/profiles/01ABC')
    assert updated.json_body == {
        'data': {'type': 'profile', 'id': '01ABC', 'attributes': {'first_name': 'New'}}
    }
    with pytest.raises(ValueError, match='profile_id must be a non-empty string'):
        kl.get_profile('')
    with pytest.raises(ValueError, match='provide email or phone_number'):
        kl.create_profile()
    with pytest.raises(ValueError, match='profile_id and attributes must be non-empty'):
        kl.update_profile('', {'a': 1})
    with pytest.raises(ValueError, match='profile_id and attributes must be non-empty'):
        kl.update_profile('01ABC', {})


def test_list_membership_mutations() -> None:
    kl, transport = _kl()
    transport.enqueue(json_response({}, status=204))
    transport.enqueue(json_response({}, status=204))
    transport.enqueue(json_response({'data': {}}))
    added = kl.add_profiles_to_list('L1', ['p1', 'p2'])
    removed = kl.remove_profiles_from_list('L1', ['p1'])
    kl.create_list(name='VIPs')
    add, remove, create = transport.requests
    assert add.url == f'{BASE}/api/lists/L1/relationships/profiles'
    assert add.json_body == {
        'data': [{'type': 'profile', 'id': 'p1'}, {'type': 'profile', 'id': 'p2'}]
    }
    assert (remove.method, remove.json_body) == (
        'DELETE',
        {'data': [{'type': 'profile', 'id': 'p1'}]},
    )
    assert added == {'list_id': 'L1', 'added': ['p1', 'p2'], 'status': 204}
    assert removed == {'list_id': 'L1', 'removed': ['p1'], 'status': 204}
    assert create.json_body == {'data': {'type': 'list', 'attributes': {'name': 'VIPs'}}}
    for call in (kl.add_profiles_to_list, kl.remove_profiles_from_list):
        with pytest.raises(ValueError, match='list_id and profile_ids must be non-empty'):
            call('', ['p1'])
        with pytest.raises(ValueError, match='list_id and profile_ids must be non-empty'):
            call('L1', [])
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        kl.create_list(name='')


def test_track_event_bodies() -> None:
    kl, transport = _kl()
    for _ in range(3):
        transport.enqueue(json_response({}, status=202))
    kl.track_event(metric_name='Placed Order', profile_email='a@example.test')
    kl.track_event(
        metric_name='Viewed',
        profile_id='01ABC',
        properties={'sku': 'X'},
        value=9.5,
        time='2026-05-01T00:00:00Z',
    )
    kl.track_event(metric_name='Both', profile_email='a@example.test', profile_id='01ABC')
    email, by_id, both = transport.requests
    assert email.url == f'{BASE}/api/events'
    assert email.json_body['data']['attributes'] == {
        'metric': {'data': {'type': 'metric', 'attributes': {'name': 'Placed Order'}}},
        'profile': {
            'data': {'type': 'profile', 'attributes': {'email': 'a@example.test'}},
        },
        'properties': {},
    }
    assert by_id.json_body['data']['attributes']['profile']['data'] == {
        'type': 'profile',
        'attributes': {},
        'id': '01ABC',
    }
    assert by_id.json_body['data']['attributes']['properties'] == {'sku': 'X'}
    assert by_id.json_body['data']['attributes']['value'] == 9.5
    assert by_id.json_body['data']['attributes']['time'] == '2026-05-01T00:00:00Z'
    assert both.json_body['data']['attributes']['profile']['data']['id'] == '01ABC'
    assert both.json_body['data']['attributes']['profile']['data']['attributes'] == {
        'email': 'a@example.test'
    }
    with pytest.raises(ValueError, match='metric_name must be a non-empty string'):
        kl.track_event(metric_name='', profile_email='a@example.test')
    with pytest.raises(ValueError, match='provide profile_email or profile_id'):
        kl.track_event(metric_name='x')


def test_get_campaign_and_metrics() -> None:
    kl, transport = _kl()
    transport.enqueue(json_response({'data': {}}))
    transport.enqueue(json_response({'data': []}))
    kl.get_campaign('C1')
    kl.list_metrics()
    assert transport.requests[0].url == f'{BASE}/api/campaigns/C1'
    assert transport.requests[1].url == f'{BASE}/api/metrics'
    with pytest.raises(ValueError, match='campaign_id must be a non-empty string'):
        kl.get_campaign('')

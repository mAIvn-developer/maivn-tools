# pyright: strict, reportPrivateUsage=false
"""Characterization of the Iterable tools: list ids, user/event bodies, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.iterable import IterableToolSet
from maivn_tools.connectors.iterable.connector import _coerce_id
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.iterable.com'


def _it() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return IterableToolSet(api_key='it-fake', transport=transport), transport


# MARK: - Helpers and construction


def test_id_coercion_shapes() -> None:
    assert _coerce_id(None, key='list_id') is None
    assert _coerce_id(5, key='list_id') == 5
    assert _coerce_id('abc', key='list_id') == 'abc'
    assert _coerce_id({'list_id': 1, 'id': 2}, key='list_id') == 1
    assert _coerce_id({'id': 2}, key='list_id') == 2
    assert _coerce_id({'campaign_id': 3}, key='list_id') == 3
    assert _coerce_id({'other': 1.5}, key='list_id') is None
    assert _coerce_id([{}, 4], key='list_id') == 4
    assert _coerce_id(({'id': 5},), key='list_id') == 5
    assert _coerce_id([], key='list_id') is None
    assert _coerce_id(1.5, key='list_id') is None


def test_constructor_and_header_auth() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        IterableToolSet(api_key='')
    it, transport = _it()
    transport.enqueue(json_response({'lists': []}))
    it.list_lists()
    assert transport.requests[0].url == f'{BASE}/api/lists'
    assert transport.requests[0].headers['Api-Key'] == 'it-fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    IterableToolSet(
        api_key='k', base_url='https://it.example.test/', transport=custom_transport
    ).list_lists()
    assert custom_transport.requests[0].url == 'https://it.example.test/api/lists'
    assert it.client is it.client


# MARK: - Users and events


def test_user_requests() -> None:
    it, transport = _it()
    for _ in range(5):
        transport.enqueue(json_response({'code': 'Success'}))
    it.update_user(email='a@example.test')
    it.update_user(
        user_id='u1',
        data_fields={'plan': 'pro'},
        prefer_user_id=False,
        merge_nested_objects=True,
    )
    it.get_user(email='a@example.test')
    it.delete_user('a@example.test')
    it.update_user(email='a@example.test', user_id='u1')
    by_email, by_id, got, deleted, both = transport.requests
    assert by_email.url == f'{BASE}/api/users/update'
    assert by_email.json_body == {
        'preferUserId': True,
        'mergeNestedObjects': False,
        'email': 'a@example.test',
    }
    assert by_id.json_body == {
        'preferUserId': False,
        'mergeNestedObjects': True,
        'userId': 'u1',
        'dataFields': {'plan': 'pro'},
    }
    assert (got.url, got.params) == (f'{BASE}/api/users/getByEmail', {'email': 'a@example.test'})
    assert (deleted.method, deleted.url) == ('DELETE', f'{BASE}/api/users/a%40example.test')
    assert both.json_body['email'] == 'a@example.test'
    assert both.json_body['userId'] == 'u1'
    with pytest.raises(ValueError, match='email or user_id is required'):
        it.update_user()
    with pytest.raises(ValueError, match='email is required'):
        it.get_user(email='')
    with pytest.raises(ValueError, match='email is required'):
        it.delete_user('')


def test_event_and_purchase_tracking() -> None:
    it, transport = _it()
    for _ in range(4):
        transport.enqueue(json_response({'code': 'Success'}))
    it.track_event(event_name='signup', email='a@example.test')
    it.track_event(
        event_name='signup',
        user_id='u1',
        data_fields={'source': 'web'},
        created_at=1_700_000_000,
    )
    it.track_purchase(user={'email': 'a@example.test'}, items=[{'id': 'sku', 'price': 5}], total=5)
    it.track_purchase(
        user={'email': 'a@example.test'},
        items=[{'id': 'sku'}],
        total=5.5,
        created_at=1,
        data_fields={'promo': 'x'},
    )
    by_email, full, purchase, purchase_full = transport.requests
    assert by_email.url == f'{BASE}/api/events/track'
    assert by_email.json_body == {'eventName': 'signup', 'email': 'a@example.test'}
    assert full.json_body == {
        'eventName': 'signup',
        'userId': 'u1',
        'dataFields': {'source': 'web'},
        'createdAt': 1_700_000_000,
    }
    assert purchase.url == f'{BASE}/api/commerce/trackPurchase'
    assert purchase.json_body == {
        'user': {'email': 'a@example.test'},
        'items': [{'id': 'sku', 'price': 5}],
        'total': 5,
    }
    assert purchase_full.json_body['createdAt'] == 1
    assert purchase_full.json_body['dataFields'] == {'promo': 'x'}
    with pytest.raises(ValueError, match='event_name is required'):
        it.track_event(event_name='', email='a@example.test')
    with pytest.raises(ValueError, match='email or user_id is required'):
        it.track_event(event_name='signup')
    with pytest.raises(ValueError, match='user, items, and total are required'):
        it.track_purchase(user={}, items=[{'id': 'x'}], total=1)


# MARK: - Lists, campaigns, templates


def test_list_listing_and_membership() -> None:
    it, transport = _it()
    body = {
        'lists': [{'id': 7, 'name': 'VIPs', 'listType': 'Standard', 'createdAt': 1}, 'junk', {}]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    transport.enqueue(json_response({'code': 'Success'}))
    transport.enqueue(json_response({'code': 'Success'}))
    result = it.list_lists(include_ids=True)
    plain = it.list_lists()
    odd = it.list_lists()
    it.add_subscribers(list_id={'list_id': 7}, subscribers=[{'email': 'a@example.test'}])
    it.remove_subscribers(list_id=7, subscribers=[{'email': 'a@example.test'}])
    assert result['lists'][0] == {
        'list_ref': 'list_1',
        'name': 'VIPs',
        'list_type': 'Standard',
        'created_at': 1,
        'list_id': 7,
    }
    assert result['lists'][1]['list_ref'] == 'list_3'
    assert 'list_id' not in plain['lists'][0]
    assert odd == {'lists': []}
    add, remove = transport.requests[3:]
    assert add.url == f'{BASE}/api/lists/subscribe'
    assert add.json_body == {'listId': 7, 'subscribers': [{'email': 'a@example.test'}]}
    assert remove.url == f'{BASE}/api/lists/unsubscribe'
    assert remove.json_body['listId'] == 7
    for call in (it.add_subscribers, it.remove_subscribers):
        with pytest.raises(ValueError, match='list_id and subscribers are required'):
            call(list_id=None, subscribers=[{'email': 'x'}])
        with pytest.raises(ValueError, match='list_id and subscribers are required'):
            call(list_id=7, subscribers=[])


def test_campaign_and_template_listings() -> None:
    it, transport = _it()
    campaigns = {
        'campaigns': [
            {'id': 3, 'templateId': 9, 'name': 'Spring', 'campaignState': 'Running'},
            'junk',
            {},
        ]
    }
    templates = {
        'templates': [
            {'templateId': 9, 'name': 'Welcome', 'templateType': 'Base', 'messageMedium': 'Email'},
            'junk',
            {},
        ]
    }
    transport.enqueue(json_response(campaigns))
    transport.enqueue(json_response(campaigns))
    transport.enqueue(json_response(['x']))
    transport.enqueue(json_response(templates))
    transport.enqueue(json_response(templates))
    transport.enqueue(json_response(['x']))
    with_ids = it.list_campaigns(include_ids=True)
    plain = it.list_campaigns()
    odd = it.list_campaigns()
    tpl_ids = it.list_templates(template_type='Base', message_medium='Email', include_ids=True)
    tpl_plain = it.list_templates()
    tpl_odd = it.list_templates()
    requests = transport.requests
    assert requests[0].url == f'{BASE}/api/campaigns'
    assert with_ids['campaigns'][0] == {
        'campaign_ref': 'campaign_1',
        'name': 'Spring',
        'campaign_state': 'Running',
        'message_medium': '',
        'send_size': None,
        'created_at': '',
        'updated_at': '',
        'campaign_id': 3,
        'template_id': 9,
    }
    assert with_ids['campaigns'][1]['campaign_ref'] == 'campaign_3'
    assert 'campaign_id' not in plain['campaigns'][0]
    assert odd == {'campaigns': []}
    assert requests[3].url == f'{BASE}/api/templates'
    assert requests[3].params == {'templateType': 'Base', 'messageMedium': 'Email'}
    assert requests[4].params == {}
    assert tpl_ids['templates'][0] == {
        'template_ref': 'template_1',
        'name': 'Welcome',
        'template_type': 'Base',
        'message_medium': 'Email',
        'created_at': '',
        'updated_at': '',
        'template_id': 9,
    }
    assert tpl_ids['templates'][1]['template_ref'] == 'template_3'
    assert 'template_id' not in tpl_plain['templates'][0]
    assert tpl_odd == {'templates': []}

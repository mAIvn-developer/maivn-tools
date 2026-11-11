# pyright: strict, reportPrivateUsage=false
"""Characterization of the Braze tools: endpoint routing, id coercion, mutual exclusions."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.braze import BrazeToolSet
from maivn_tools.connectors.braze.connector import _coerce_id
from maivn_tools.testing import MockTransport, json_response

REST = 'https://rest.iad-01.braze.example'


def _braze() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return BrazeToolSet(
        rest_endpoint=f'{REST}/', api_key='braze-fake', transport=transport
    ), transport


# MARK: - Helpers and construction


def test_id_coercion_shapes() -> None:
    assert _coerce_id(None, key='campaign_id') is None
    assert _coerce_id(5, key='campaign_id') == 5
    assert _coerce_id('abc', key='campaign_id') == 'abc'
    assert _coerce_id({'campaign_id': 'a', 'id': 'b'}, key='campaign_id') == 'a'
    assert _coerce_id({'id': 'b'}, key='campaign_id') == 'b'
    assert _coerce_id({'canvas_id': 'c'}, key='campaign_id') == 'c'
    assert _coerce_id({'segment_id': 'd'}, key='campaign_id') == 'd'
    assert _coerce_id({'other': 1.5}, key='campaign_id') is None
    assert _coerce_id([{}, 'second'], key='campaign_id') == 'second'
    assert _coerce_id(({'id': 'third'},), key='campaign_id') == 'third'
    assert _coerce_id([], key='campaign_id') is None
    assert _coerce_id(1.5, key='campaign_id') is None


def test_constructor_and_bearer_auth() -> None:
    with pytest.raises(ValueError, match='rest_endpoint and api_key are required'):
        BrazeToolSet(rest_endpoint='', api_key='k')
    with pytest.raises(ValueError, match='rest_endpoint and api_key are required'):
        BrazeToolSet(rest_endpoint=REST, api_key='')
    braze, transport = _braze()
    transport.enqueue(json_response({'message': 'success'}))
    braze.track_users(events=[{'external_id': 'u1', 'name': 'x', 'time': 't'}])
    request = transport.requests[0]
    assert request.url == f'{REST}/users/track'
    assert request.headers['Authorization'] == 'Bearer braze-fake'
    assert braze.client is braze.client


# MARK: - Users


def test_track_users_bodies() -> None:
    braze, transport = _braze()
    for _ in range(3):
        transport.enqueue(json_response({'message': 'success'}))
    braze.track_users(attributes=[{'external_id': 'u1', 'plan': 'pro'}])
    braze.track_users(purchases=[{'external_id': 'u1', 'product_id': 'p'}])
    braze.track_users(
        attributes=[{'external_id': 'u1'}],
        events=[{'external_id': 'u1', 'name': 'x'}],
        purchases=[{'external_id': 'u1'}],
    )
    attributes, purchases, everything = transport.requests
    assert attributes.json_body == {'attributes': [{'external_id': 'u1', 'plan': 'pro'}]}
    assert set(purchases.json_body) == {'purchases'}
    assert set(everything.json_body) == {'attributes', 'events', 'purchases'}
    with pytest.raises(ValueError, match='Provide attributes, events, or purchases'):
        braze.track_users()


def test_export_and_delete_users() -> None:
    braze, transport = _braze()
    for _ in range(4):
        transport.enqueue(json_response({'message': 'success'}))
    braze.export_user_ids(external_ids=['u1'], fields_to_export=['email'])
    braze.export_user_ids(email_address='a@example.test')
    braze.delete_users(external_ids=['u1', 'u2'])
    braze.delete_users(braze_ids=['b1'])
    by_ids, by_email, delete_external, delete_braze = transport.requests
    assert by_ids.url == f'{REST}/users/export/ids'
    assert by_ids.json_body == {'external_ids': ['u1'], 'fields_to_export': ['email']}
    assert by_email.json_body == {'email_address': 'a@example.test'}
    assert delete_external.url == f'{REST}/users/delete'
    assert delete_external.json_body == {'external_ids': ['u1', 'u2']}
    assert delete_braze.json_body == {'braze_ids': ['b1']}
    with pytest.raises(ValueError, match='external_ids or email_address is required'):
        braze.export_user_ids()
    with pytest.raises(ValueError, match='Provide only one identifier type: external_ids or email'):
        braze.export_user_ids(external_ids=['u1'], email_address='a@example.test')
    with pytest.raises(ValueError, match='external_ids or braze_ids is required'):
        braze.delete_users()
    with pytest.raises(ValueError, match='Provide only one identifier type: external_ids or braze'):
        braze.delete_users(external_ids=['u1'], braze_ids=['b1'])
    assert len(transport.requests) == 4


# MARK: - Messaging


def test_send_messages_and_triggers() -> None:
    braze, transport = _braze()
    for _ in range(6):
        transport.enqueue(json_response({'message': 'success'}))
    braze.send_messages(external_user_ids=['u1'], messages={'email': {'subject': 'Hi'}})
    braze.send_messages(segment_id='seg', campaign_id='camp', send_id='send-1')
    braze.trigger_campaign(campaign_id='camp')
    braze.trigger_campaign(
        campaign_id={'campaign_id': 'camp2'},
        recipients=[{'external_user_id': 'u1'}],
        trigger_properties={'k': 'v'},
    )
    braze.trigger_canvas(canvas_id='cv', broadcast=True)
    braze.trigger_canvas(
        canvas_id=[{'canvas_id': 'cv2'}],
        recipients=[{'external_user_id': 'u1'}],
        canvas_entry_properties={'k': 'v'},
    )
    direct, by_campaign, plain, full, canvas_broadcast, canvas_full = transport.requests
    assert direct.url == f'{REST}/messages/send'
    assert direct.json_body == {
        'external_user_ids': ['u1'],
        'messages': {'email': {'subject': 'Hi'}},
    }
    assert by_campaign.json_body == {
        'segment_id': 'seg',
        'campaign_id': 'camp',
        'send_id': 'send-1',
    }
    assert plain.url == f'{REST}/campaigns/trigger/send'
    assert plain.json_body == {'campaign_id': 'camp', 'broadcast': False}
    assert full.json_body == {
        'campaign_id': 'camp2',
        'broadcast': False,
        'recipients': [{'external_user_id': 'u1'}],
        'trigger_properties': {'k': 'v'},
    }
    assert canvas_broadcast.url == f'{REST}/canvas/trigger/send'
    assert canvas_broadcast.json_body == {'canvas_id': 'cv', 'broadcast': True}
    assert canvas_full.json_body == {
        'canvas_id': 'cv2',
        'broadcast': False,
        'recipients': [{'external_user_id': 'u1'}],
        'canvas_entry_properties': {'k': 'v'},
    }


def test_messaging_validation() -> None:
    braze, transport = _braze()
    with pytest.raises(ValueError, match='external_user_ids or segment_id is required'):
        braze.send_messages(messages={'a': 1})
    with pytest.raises(ValueError, match='messages or campaign_id is required'):
        braze.send_messages(external_user_ids=['u1'])
    bad_ids: list[Any] = [None, '', 0, {}, []]
    for bad in bad_ids:
        with pytest.raises(ValueError, match='campaign_id is required'):
            braze.trigger_campaign(campaign_id=bad)
        with pytest.raises(ValueError, match='canvas_id is required'):
            braze.trigger_canvas(canvas_id=bad)
    with pytest.raises(
        ValueError, match='broadcast=True cannot be combined with a recipients list'
    ):
        braze.trigger_campaign(campaign_id='c', broadcast=True, recipients=[{'x': 1}])
    with pytest.raises(
        ValueError, match='broadcast=True cannot be combined with a recipients list'
    ):
        braze.trigger_canvas(canvas_id='c', broadcast=True, recipients=[{'x': 1}])
    assert transport.requests == []


# MARK: - Listings and subscriptions


def test_campaign_and_canvas_listings() -> None:
    braze, transport = _braze()
    transport.enqueue(
        json_response(
            {
                'campaigns': [
                    {'id': 'c1', 'name': 'Welcome', 'is_api_campaign': False, 'tags': ['a']},
                    'junk',
                    {},
                ],
                'message': 'success',
            }
        )
    )
    transport.enqueue(json_response(['unexpected']))
    transport.enqueue(
        json_response(
            {'canvases': [{'id': 'cv1', 'name': 'Onboard'}, 'junk', {}], 'message': 'success'}
        )
    )
    transport.enqueue(json_response('unexpected'))
    campaigns = braze.list_campaigns(
        page=2, include_archived=True, sort_direction='asc', include_ids=True
    )
    odd_campaigns = braze.list_campaigns()
    canvases = braze.list_canvases(
        page=1, include_archived=True, sort_direction='asc', include_ids=True
    )
    odd_canvases = braze.list_canvases()
    listing, _, canvas_listing, _ = transport.requests
    assert listing.url == f'{REST}/campaigns/list'
    assert listing.params == {'page': 2, 'include_archived': 'true', 'sort_direction': 'asc'}
    assert canvas_listing.url == f'{REST}/canvas/list'
    assert canvas_listing.params == {'page': 1, 'include_archived': 'true', 'sort_direction': 'asc'}
    assert campaigns['campaigns'][0] == {
        'campaign_ref': 'campaign_1',
        'name': 'Welcome',
        'is_api_campaign': False,
        'tags': ['a'],
        'last_edited': '',
        'campaign_id': 'c1',
    }
    assert campaigns['campaigns'][1]['campaign_ref'] == 'campaign_3'
    assert campaigns['message'] == 'success'
    assert odd_campaigns == {'campaigns': [], 'message': None}
    assert canvases['canvases'][0] == {
        'canvas_ref': 'canvas_1',
        'name': 'Onboard',
        'tags': [],
        'last_edited': '',
        'canvas_id': 'cv1',
    }
    assert canvases['canvases'][1]['canvas_ref'] == 'canvas_3'
    assert odd_canvases == {'canvases': [], 'message': None}


def test_subscriptions_and_segment_export() -> None:
    braze, transport = _braze()
    for _ in range(3):
        transport.enqueue(json_response({'message': 'success'}))
    braze.subscribe_users(
        subscription_group_id='grp',
        subscription_state='subscribed',
        external_ids=['u1'],
        email=['a@example.test'],
        phone=['+15550100'],
    )
    braze.subscribe_users(subscription_group_id='grp', subscription_state='unsubscribed')
    braze.export_segment(segment_id='seg', fields_to_export=['email'])
    full, bare, export = transport.requests
    assert full.url == f'{REST}/subscription/status/set'
    assert full.json_body == {
        'subscription_group_id': 'grp',
        'subscription_state': 'subscribed',
        'external_id': ['u1'],
        'email': ['a@example.test'],
        'phone': ['+15550100'],
    }
    assert bare.json_body == {'subscription_group_id': 'grp', 'subscription_state': 'unsubscribed'}
    assert export.url == f'{REST}/users/export/segment'
    assert export.json_body == {'segment_id': 'seg', 'fields_to_export': ['email']}
    with pytest.raises(
        ValueError, match='subscription_group_id and subscription_state are required'
    ):
        braze.subscribe_users(subscription_group_id='', subscription_state='subscribed')
    with pytest.raises(ValueError, match='subscription_state must be subscribed or unsubscribed'):
        braze.subscribe_users(subscription_group_id='grp', subscription_state='paused')
    with pytest.raises(ValueError, match='segment_id and fields_to_export are required'):
        braze.export_segment(segment_id='seg', fields_to_export=[])

# pyright: strict, reportPrivateUsage=false
"""Characterization of the Marketo tools: lead id extraction, paging params, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.marketo import MarketoToolSet
from maivn_tools.connectors.marketo.connector import _coerce_id, _extract_lead_ids
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://123-ABC-456.mktorest.com'


def _mk() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return (
        MarketoToolSet(munchkin_id='123-ABC-456', access_token='mkto-fake', transport=transport),
        transport,
    )


# MARK: - Helpers and construction


def test_id_coercion_shapes() -> None:
    assert _coerce_id(None, key='k') is None
    assert _coerce_id(5, key='k') == 5
    assert _coerce_id('abc', key='k') == 'abc'
    assert _coerce_id({'k': 'a', 'id': 'b'}, key='k') == 'a'
    for other in ('id', 'campaign_id', 'program_id', 'list_id'):
        assert _coerce_id({other: 7}, key='k') == 7
    assert _coerce_id({'other': 1.5}, key='k') is None
    assert _coerce_id([{}, 'second'], key='k') == 'second'
    assert _coerce_id(({'id': 9},), key='k') == 9
    assert _coerce_id([], key='k') is None
    assert _coerce_id(1.5, key='k') is None


def test_lead_id_extraction_limits() -> None:
    assert _extract_lead_ids([{'id': 1}, {'id': '2'}]) == [1, '2']
    with pytest.raises(ValueError, match="each lead in input must include an 'id'"):
        _extract_lead_ids([{'id': 1}, {'email': 'x'}])
    with pytest.raises(ValueError, match='input must contain at least one lead id'):
        _extract_lead_ids([])
    assert len(_extract_lead_ids([{'id': i} for i in range(300)])) == 300
    with pytest.raises(ValueError, match='at most 300 leads may be processed per call'):
        _extract_lead_ids([{'id': i} for i in range(301)])


def test_constructor_host_and_bearer_auth() -> None:
    with pytest.raises(ValueError, match='munchkin_id and access_token are required'):
        MarketoToolSet(munchkin_id='', access_token='t')
    with pytest.raises(ValueError, match='munchkin_id and access_token are required'):
        MarketoToolSet(munchkin_id='m', access_token='')
    mk, transport = _mk()
    transport.enqueue(json_response({'result': []}))
    mk.list_static_lists(batch_size=1)
    assert transport.requests[0].url == f'{BASE}/rest/v1/lists.json'
    assert transport.requests[0].headers['Authorization'] == 'Bearer mkto-fake'
    assert mk.client is mk.client


# MARK: - Leads


def test_lead_lookup_and_writes() -> None:
    mk, transport = _mk()
    for _ in range(5):
        transport.enqueue(json_response({'success': True}))
    mk.get_lead_by_filter(filter_type='email', filter_values=['a@example.test', 'b@example.test'])
    mk.get_lead_by_filter(
        filter_type='id',
        filter_values=['1'],
        fields=['email', 'firstName'],
        batch_size=50,
        next_page_token='tok',
    )
    mk.create_or_update_leads(action='createOrUpdate', input=[{'email': 'a@example.test'}])
    mk.create_or_update_leads(action='updateOnly', input=[{'id': 1}], lookup_field='id')
    mk.delete_leads([1, 2])
    plain, full, upsert, update, delete = transport.requests
    assert plain.url == f'{BASE}/rest/v1/leads.json'
    assert plain.params == {
        'filterType': 'email',
        'filterValues': 'a@example.test,b@example.test',
        'batchSize': 300,
    }
    assert full.params == {
        'filterType': 'id',
        'filterValues': '1',
        'batchSize': 50,
        'fields': 'email,firstName',
        'nextPageToken': 'tok',
    }
    assert upsert.json_body == {
        'action': 'createOrUpdate',
        'lookupField': 'email',
        'input': [{'email': 'a@example.test'}],
    }
    assert update.json_body['lookupField'] == 'id'
    assert delete.url == f'{BASE}/rest/v1/leads/delete.json'
    assert delete.json_body == {'input': [{'id': 1}, {'id': 2}]}
    with pytest.raises(ValueError, match='filter_type and filter_values are required'):
        mk.get_lead_by_filter(filter_type='', filter_values=['x'])
    with pytest.raises(ValueError, match='action and input are required'):
        mk.create_or_update_leads(action='createOnly', input=[])
    with pytest.raises(ValueError, match='action and input are required'):
        mk.create_or_update_leads(action='', input=[{'email': 'x'}])
    with pytest.raises(ValueError, match='invalid action'):
        mk.create_or_update_leads(action='merge', input=[{'email': 'x'}])
    with pytest.raises(ValueError, match='ids must be non-empty'):
        mk.delete_leads([])


# MARK: - Programs, campaigns, lists


def test_program_listing_parameters() -> None:
    mk, transport = _mk()
    transport.enqueue(json_response({'result': []}))
    transport.enqueue(json_response({'result': []}))
    transport.enqueue(json_response({'result': []}))
    mk.list_programs()
    mk.list_programs(
        max_return=50,
        offset=10,
        status='on',
        earliest_updated_at='2026-01-01',
        latest_updated_at='2026-02-01',
    )
    mk.list_programs(earliest_updated_at='2026-01-01')
    plain, full, one_bound = transport.requests
    assert plain.url == f'{BASE}/rest/asset/v1/programs.json'
    assert plain.params == {'maxReturn': 200, 'offset': 0}
    assert full.params == {
        'maxReturn': 50,
        'offset': 10,
        'status': 'on',
        'earliestUpdatedAt': '2026-01-01',
        'latestUpdatedAt': '2026-02-01',
    }
    assert one_bound.params == {'maxReturn': 200, 'offset': 0}
    for bad in (0, 201):
        with pytest.raises(ValueError, match='max_return must be between 1 and 200'):
            mk.list_programs(max_return=bad)


def test_campaign_listing_and_trigger() -> None:
    mk, transport = _mk()
    body = {
        'result': [
            {'id': 11, 'programId': 3, 'name': 'Nurture', 'type': 'trigger', 'active': True},
            'junk',
            {},
        ],
        'nextPageToken': 'nxt',
        'moreResult': True,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    transport.enqueue(json_response({'success': True}))
    transport.enqueue(json_response({'success': True}))
    result = mk.list_campaigns(
        program_name='Prog', is_trigger=False, batch_size=5, next_page_token='tok', include_ids=True
    )
    plain = mk.list_campaigns()
    odd = mk.list_campaigns()
    mk.trigger_campaign(11, input=[{'id': 1}])
    mk.trigger_campaign(
        {'campaign_id': 12}, input=[{'id': 1}], tokens=[{'name': '{{my.t}}', 'value': 'v'}]
    )
    first, second = transport.requests[:2]
    assert first.url == f'{BASE}/rest/v1/campaigns.json'
    assert first.params == {
        'batchSize': 5,
        'programName': 'Prog',
        'isTriggerable': 'false',
        'nextPageToken': 'tok',
    }
    assert second.params == {'batchSize': 25}
    assert result['campaigns'][0] == {
        'campaign_ref': 'campaign_1',
        'name': 'Nurture',
        'program_name': '',
        'type': 'trigger',
        'active': True,
        'workspace_name': '',
        'created_at': '',
        'updated_at': '',
        'campaign_id': 11,
        'program_id': 3,
    }
    assert result['campaigns'][1]['campaign_ref'] == 'campaign_3'
    assert result['next_page_token'] == 'nxt'
    assert result['more_result'] is True
    assert 'campaign_id' not in plain['campaigns'][0]
    assert odd == {'campaigns': [], 'next_page_token': None, 'more_result': None}
    plain_trigger, token_trigger = transport.requests[3:]
    assert plain_trigger.url == f'{BASE}/rest/v1/campaigns/11/trigger.json'
    assert plain_trigger.json_body == {'input': {'leads': [{'id': 1}]}}
    assert token_trigger.url == f'{BASE}/rest/v1/campaigns/12/trigger.json'
    assert token_trigger.json_body['input']['tokens'] == [{'name': '{{my.t}}', 'value': 'v'}]
    for bad in (0, 301):
        with pytest.raises(ValueError, match='batch_size must be between 1 and 300'):
            mk.list_campaigns(batch_size=bad)
    with pytest.raises(ValueError, match='campaign_id and input are required'):
        mk.trigger_campaign(None, input=[{'id': 1}])
    with pytest.raises(ValueError, match='campaign_id and input are required'):
        mk.trigger_campaign(11, input=[])


def test_static_list_listing_and_membership() -> None:
    mk, transport = _mk()
    body = {
        'result': [{'id': 4, 'name': 'VIPs', 'computedUrl': 'u'}, 'junk', {}],
        'nextPageToken': 'nxt',
        'moreResult': False,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    transport.enqueue(json_response({'success': True}))
    transport.enqueue(json_response({'success': True}))
    result = mk.list_static_lists(batch_size=5, next_page_token='tok', include_ids=True)
    plain = mk.list_static_lists()
    odd = mk.list_static_lists()
    mk.add_leads_to_list({'list_id': 4}, input=[{'id': 1}, {'id': 2}])
    mk.remove_leads_from_list(4, input=[{'id': 3}])
    first, second = transport.requests[:2]
    assert first.params == {'batchSize': 5, 'nextPageToken': 'tok'}
    assert second.params == {'batchSize': 25}
    assert result['lists'][0] == {
        'list_ref': 'list_1',
        'name': 'VIPs',
        'program_name': '',
        'workspace_name': '',
        'computed_url': 'u',
        'created_at': '',
        'updated_at': '',
        'list_id': 4,
    }
    assert result['lists'][1]['list_ref'] == 'list_3'
    assert result['more_result'] is False
    assert 'list_id' not in plain['lists'][0]
    assert odd == {'lists': [], 'next_page_token': None, 'more_result': None}
    add, remove = transport.requests[3:]
    assert (add.method, add.url) == ('POST', f'{BASE}/rest/v1/lists/4/leads.json')
    assert add.params == {'id': [1, 2]}
    assert (remove.method, remove.url) == ('DELETE', f'{BASE}/rest/v1/lists/4/leads.json')
    assert remove.params == {'id': [3]}
    for bad in (0, 301):
        with pytest.raises(ValueError, match='batch_size must be between 1 and 300'):
            mk.list_static_lists(batch_size=bad)
    with pytest.raises(ValueError, match='list_id and input are required'):
        mk.add_leads_to_list(None, input=[{'id': 1}])
    with pytest.raises(ValueError, match='list_id and input are required'):
        mk.add_leads_to_list(4, input=[])
    with pytest.raises(ValueError, match='list_id and input are required'):
        mk.remove_leads_from_list(None, input=[{'id': 1}])
    with pytest.raises(ValueError, match='list_id and input are required'):
        mk.remove_leads_from_list(4, input=[])
    with pytest.raises(ValueError, match="each lead in input must include an 'id'"):
        mk.remove_leads_from_list(4, input=[{'email': 'x'}])


def test_bulk_export() -> None:
    mk, transport = _mk()
    transport.enqueue(json_response({'result': [{'exportId': 'e1'}]}))
    mk.create_bulk_lead_export(
        fields=['email'], filter={'createdAt': {'startAt': 's', 'endAt': 'e'}}
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/bulk/v1/leads/export/create.json'
    assert request.json_body == {
        'fields': ['email'],
        'format': 'CSV',
        'filter': {'createdAt': {'startAt': 's', 'endAt': 'e'}},
    }
    with pytest.raises(ValueError, match='fields and filter are required'):
        mk.create_bulk_lead_export(fields=[], filter={'a': 1})


@pytest.mark.parametrize(
    'action', ['createOnly', 'updateOnly', 'createOrUpdate', 'createDuplicate']
)
def test_every_documented_lead_action_is_accepted(action: str) -> None:
    mk, transport = _mk()
    transport.enqueue(json_response({'success': True}))
    mk.create_or_update_leads(action=action, input=[{'email': 'a@example.test'}])
    assert transport.requests[0].json_body['action'] == action

# pyright: strict, reportPrivateUsage=false
"""Characterization of the Meta Ads tools: versioned paths, id coercion, listings, insights."""

from __future__ import annotations

import json
from typing import Any

import pytest

from maivn_tools.connectors.meta_ads import MetaAdsToolSet
from maivn_tools.connectors.meta_ads.connector import _coerce_id
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://graph.facebook.com/v25.0'


def _meta() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return MetaAdsToolSet(access_token='meta-fake', transport=transport), transport


# MARK: - Id coercion and construction


def test_id_coercion_shapes() -> None:
    assert _coerce_id(None, key='k') is None
    assert _coerce_id(5, key='k') == 5
    assert _coerce_id('act_5', key='k') == 'act_5'
    assert _coerce_id({'k': 'a', 'id': 'b'}, key='k') == 'a'
    assert _coerce_id({'id': 'b'}, key='k') == 'b'
    assert _coerce_id({'campaign_id': 'c'}, key='k') == 'c'
    assert _coerce_id({'ad_account_id': 'd'}, key='k') == 'd'
    assert _coerce_id({'ad_id': 'e'}, key='k') == 'e'
    assert _coerce_id({'adset_id': 'f'}, key='k') == 'f'
    assert _coerce_id({'other': 'x', 'k': 1.5}, key='k') is None
    assert _coerce_id([{}, 'g'], key='k') == 'g'
    assert _coerce_id(({'id': 'h'},), key='k') == 'h'
    assert _coerce_id([], key='k') is None
    assert _coerce_id(1.5, key='k') is None


def test_constructor_token_goes_in_the_query_and_versions_the_path() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        MetaAdsToolSet(access_token='')
    meta, transport = _meta()
    transport.enqueue(json_response({'id': 'act_1'}))
    meta.get_ad_account('act_1')
    request = transport.requests[0]
    assert request.url == f'{BASE}/act_1'
    assert request.params == {'access_token': 'meta-fake'}
    pinned_transport = MockTransport()
    pinned_transport.enqueue(json_response({}))
    pinned = MetaAdsToolSet(
        access_token='t',
        graph_version='v22.0',
        base_url='https://graph.example.test/',
        transport=pinned_transport,
    )
    pinned.get_ad_account('act_1')
    assert pinned_transport.requests[0].url == 'https://graph.example.test/v22.0/act_1'
    assert meta.client is meta.client


# MARK: - Accounts


def test_list_ad_accounts() -> None:
    meta, transport = _meta()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {'id': 'act_1', 'name': 'Acme', 'account_status': 1, 'currency': 'USD'},
                    'junk',
                    {'id': 'act_3'},
                ],
                'paging': {'cursors': {'after': 'x'}},
            }
        )
    )
    transport.enqueue(json_response(['not', 'a', 'dict']))
    result = meta.list_ad_accounts(user_id='123', fields=['name'], limit=5, include_ids=True)
    assert meta.list_ad_accounts() == {'accounts': [], 'paging': None}
    first, second = transport.requests
    assert first.url == f'{BASE}/123/adaccounts'
    assert first.params == {'access_token': 'meta-fake', 'limit': 5, 'fields': 'name'}
    assert second.url == f'{BASE}/me/adaccounts'
    assert second.params['fields'] == 'name,account_status,currency,timezone_name,business_name'
    assert result['accounts'][0] == {
        'account_ref': 'account_1',
        'name': 'Acme',
        'account_status': 1,
        'currency': 'USD',
        'timezone_name': '',
        'business_name': '',
        'ad_account_id': 'act_1',
    }
    assert result['accounts'][1]['account_ref'] == 'account_3'
    assert result['paging'] == {'cursors': {'after': 'x'}}


def test_get_ad_account_fields_and_validation() -> None:
    meta, transport = _meta()
    transport.enqueue(json_response({}))
    meta.get_ad_account({'ad_account_id': 'act_1'}, fields=['name', 'currency'])
    assert transport.requests[0].params == {'access_token': 'meta-fake', 'fields': 'name,currency'}
    bad_ids: list[Any] = [None, 0, '', {}, []]
    for bad in bad_ids:
        with pytest.raises(ValueError, match='ad_account_id is required'):
            meta.get_ad_account(bad)
    assert len(transport.requests) == 1


# MARK: - Campaigns, ad sets, ads, audiences


def test_campaign_listing() -> None:
    meta, transport = _meta()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {
                        'id': '11',
                        'name': 'Spring',
                        'objective': 'OUTCOME_SALES',
                        'daily_budget': '500',
                    },
                    'junk',
                    {},
                ],
                'paging': {},
            }
        )
    )
    transport.enqueue(json_response({}))
    result = meta.list_campaigns(
        'act_1', fields=['name'], limit=3, effective_status=['ACTIVE', 'PAUSED'], include_ids=True
    )
    meta.list_campaigns('act_1')
    first, second = transport.requests
    assert first.url == f'{BASE}/act_1/campaigns'
    assert first.params == {
        'access_token': 'meta-fake',
        'limit': 3,
        'fields': 'name',
        'effective_status': ['ACTIVE', 'PAUSED'],
    }
    assert 'effective_status' not in second.params
    assert 'objective' in second.params['fields']
    assert result['campaigns'][0]['campaign_id'] == '11'
    assert result['campaigns'][0]['daily_budget'] == '500'
    assert result['campaigns'][1]['campaign_ref'] == 'campaign_3'
    with pytest.raises(ValueError, match='ad_account_id is required'):
        meta.list_campaigns(None)


def test_create_update_delete_campaign() -> None:
    meta, transport = _meta()
    for _ in range(4):
        transport.enqueue(json_response({'id': '11'}))
    meta.create_campaign('act_1', name='Spring', objective='OUTCOME_SALES')
    meta.create_campaign(
        {'id': 'act_1'},
        name='Summer',
        objective='OUTCOME_LEADS',
        status='ACTIVE',
        special_ad_categories=['HOUSING'],
        daily_budget=1000,
        lifetime_budget=50000,
    )
    meta.update_campaign({'campaign_id': '11'}, fields={'status': 'PAUSED'})
    meta.delete_campaign('11')
    minimal, full, updated, deleted = transport.requests
    assert (minimal.method, minimal.url) == ('POST', f'{BASE}/act_1/campaigns')
    assert minimal.params == {
        'access_token': 'meta-fake',
        'name': 'Spring',
        'objective': 'OUTCOME_SALES',
        'status': 'PAUSED',
        'special_ad_categories': [],
    }
    assert full.params['special_ad_categories'] == ['HOUSING']
    assert full.params['daily_budget'] == 1000
    assert full.params['lifetime_budget'] == 50000
    assert updated.url == f'{BASE}/11'
    assert updated.params == {'access_token': 'meta-fake', 'status': 'PAUSED'}
    assert (deleted.method, deleted.url) == ('DELETE', f'{BASE}/11')
    with pytest.raises(ValueError, match='ad_account_id, name, and objective are required'):
        meta.create_campaign('act_1', name='', objective='x')
    with pytest.raises(ValueError, match='ad_account_id, name, and objective are required'):
        meta.create_campaign(None, name='x', objective='y')
    with pytest.raises(ValueError, match='invalid status'):
        meta.create_campaign('act_1', name='x', objective='y', status='RUNNING')
    with pytest.raises(ValueError, match='campaign_id and fields are required'):
        meta.update_campaign('11', fields={})
    with pytest.raises(ValueError, match='campaign_id and fields are required'):
        meta.update_campaign(None, fields={'a': 1})
    with pytest.raises(ValueError, match='campaign_id is required'):
        meta.delete_campaign(None)


def test_ad_set_ad_and_audience_listings() -> None:
    meta, transport = _meta()
    transport.enqueue(
        json_response(
            {'data': [{'id': 's1', 'name': 'Set', 'billing_event': 'IMPRESSIONS'}, 'junk', {}]}
        )
    )
    transport.enqueue(
        json_response({'data': [{'id': 'a1', 'name': 'Ad', 'created_time': 't'}, 'junk', {}]})
    )
    transport.enqueue(
        json_response({'data': [{'id': 'c1', 'name': 'Aud', 'approximate_count': 9}, 'junk', {}]})
    )
    for _ in range(3):
        transport.enqueue(json_response([]))
    sets = meta.list_ad_sets('act_1', fields=['name'], limit=4, include_ids=True)
    ads = meta.list_ads('act_1', fields=['name'], limit=4, include_ids=True)
    audiences = meta.list_custom_audiences('act_1', fields=['name'], limit=4, include_ids=True)
    assert meta.list_ad_sets('act_1') == {'ad_sets': [], 'paging': None}
    assert meta.list_ads('act_1') == {'ads': [], 'paging': None}
    assert meta.list_custom_audiences('act_1') == {'audiences': [], 'paging': None}
    urls = [r.url.removeprefix(BASE) for r in transport.requests]
    assert urls == ['/act_1/adsets', '/act_1/ads', '/act_1/customaudiences'] * 2
    assert transport.requests[0].params == {
        'access_token': 'meta-fake',
        'limit': 4,
        'fields': 'name',
    }
    assert sets['ad_sets'][0]['ad_set_id'] == 's1'
    assert sets['ad_sets'][0]['billing_event'] == 'IMPRESSIONS'
    assert sets['ad_sets'][1]['ad_set_ref'] == 'ad_set_3'
    assert ads['ads'][0]['ad_id'] == 'a1'
    assert ads['ads'][1]['ad_ref'] == 'ad_3'
    assert audiences['audiences'][0]['approximate_count'] == 9
    assert audiences['audiences'][0]['audience_id'] == 'c1'
    assert audiences['audiences'][1]['audience_ref'] == 'audience_3'
    assert 'optimization_goal' in transport.requests[3].params['fields']
    for call in (meta.list_ad_sets, meta.list_ads, meta.list_custom_audiences):
        with pytest.raises(ValueError, match='ad_account_id is required'):
            call(None)


def test_summaries_hide_ids_by_default() -> None:
    meta, transport = _meta()
    for _ in range(3):
        transport.enqueue(json_response({'data': [{'id': 'x1'}]}))
    assert 'ad_set_id' not in meta.list_ad_sets('act_1')['ad_sets'][0]
    assert 'ad_id' not in meta.list_ads('act_1')['ads'][0]
    assert 'audience_id' not in meta.list_custom_audiences('act_1')['audiences'][0]


# MARK: - Insights


def test_insights_parameters_and_validation() -> None:
    meta, transport = _meta()
    transport.enqueue(json_response({'data': []}))
    transport.enqueue(json_response({'data': []}))
    meta.get_insights('act_1')
    meta.get_insights(
        {'id': '11'},
        level='campaign',
        fields=['impressions', 'spend'],
        time_range={'since': '2026-05-01', 'until': '2026-05-07'},
        breakdowns=['age', 'gender'],
        limit=5,
    )
    plain, full = transport.requests
    assert plain.url == f'{BASE}/act_1/insights'
    assert plain.params == {'access_token': 'meta-fake', 'level': 'ad', 'limit': 25}
    assert full.url == f'{BASE}/11/insights'
    assert full.params['fields'] == 'impressions,spend'
    assert json.loads(full.params['time_range']) == {'since': '2026-05-01', 'until': '2026-05-07'}
    assert full.params['breakdowns'] == 'age,gender'
    assert full.params['level'] == 'campaign'
    with pytest.raises(ValueError, match='node_id is required'):
        meta.get_insights(None)
    with pytest.raises(ValueError, match='level must be account/campaign/adset/ad'):
        meta.get_insights('act_1', level='creative')


def test_account_ids_are_hidden_by_default() -> None:
    meta, transport = _meta()
    transport.enqueue(json_response({'data': [{'id': 'act_1', 'name': 'Acme'}]}))
    assert 'ad_account_id' not in meta.list_ad_accounts()['accounts'][0]


@pytest.mark.parametrize('status', ['ACTIVE', 'PAUSED', 'ARCHIVED', 'DELETED'])
def test_every_documented_campaign_status_is_accepted(status: str) -> None:
    meta, transport = _meta()
    transport.enqueue(json_response({'id': '11'}))
    meta.create_campaign('act_1', name='Spring', objective='OUTCOME_SALES', status=status)
    assert transport.requests[0].params['status'] == status


@pytest.mark.parametrize('level', ['account', 'campaign', 'adset', 'ad'])
def test_every_documented_insights_level_is_accepted(level: str) -> None:
    meta, transport = _meta()
    transport.enqueue(json_response({'data': []}))
    meta.get_insights('act_1', level=level)
    assert transport.requests[0].params['level'] == level

# pyright: strict, reportPrivateUsage=false
"""Characterization of the LinkedIn Ads tools: Rest.li encodings, id coercion, summaries."""

from __future__ import annotations

import json
from typing import Any

import pytest

from maivn_tools.connectors.linkedin_ads import LinkedInAdsToolSet
from maivn_tools.connectors.linkedin_ads.connector import (
    _coerce_int_id,
    _restli_date,
    _restli_date_range,
    _restli_urn_list,
)
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.linkedin.com'


def _li() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return LinkedInAdsToolSet(access_token='li-fake', transport=transport), transport


# MARK: - Rest.li encodings


def test_restli_encoders() -> None:
    assert _restli_date({'year': 2026, 'month': 5, 'day': 14}) == '(year:2026,month:5,day:14)'
    assert _restli_date({'year': 2026, 'month': 5}) == '(year:2026,month:5)'
    assert _restli_date({}) == '()'
    assert (
        _restli_date_range(
            {
                'start': {'year': 2026, 'month': 5, 'day': 1},
                'end': {'year': 2026, 'month': 5, 'day': 31},
            }
        )
        == '(start:(year:2026,month:5,day:1),end:(year:2026,month:5,day:31))'
    )
    assert _restli_date_range({'start': {'year': 2026}}) == '(start:(year:2026))'
    assert _restli_date_range({}) == '()'
    assert _restli_urn_list(['urn:li:sponsoredAccount:1', 'urn:li:sponsoredAccount:2']) == (
        'List(urn:li:sponsoredAccount:1,urn:li:sponsoredAccount:2)'
    )


def test_integer_id_coercion() -> None:
    assert _coerce_int_id(None, key='k') is None
    assert _coerce_int_id(7, key='k') == 7
    assert _coerce_int_id('8', key='k') == 8
    assert _coerce_int_id('x', key='k') is None
    assert _coerce_int_id({'k': 9, 'id': 1}, key='k') == 9
    assert _coerce_int_id({'k': 'bad', 'id': '10'}, key='k') == 10
    assert _coerce_int_id({'other': 1}, key='k') is None
    assert _coerce_int_id([{'x': 1}, 'bad', {'id': 11}], key='k') == 11
    assert _coerce_int_id(({'id': 12},), key='k') == 12
    assert _coerce_int_id([], key='k') is None
    assert _coerce_int_id(1.5, key='k') is None


# MARK: - Construction


def test_headers_and_validation() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        LinkedInAdsToolSet(access_token='')
    li, transport = _li()
    transport.enqueue(json_response({'id': 1}))
    li.get_ad_account(1)
    headers = transport.requests[0].headers
    assert headers['Authorization'] == 'Bearer li-fake'
    assert headers['LinkedIn-Version'] == '202605'
    assert headers['X-Restli-Protocol-Version'] == '2.0.0'
    pinned_transport = MockTransport()
    pinned_transport.enqueue(json_response({}))
    pinned = LinkedInAdsToolSet(
        access_token='li-fake',
        linkedin_version='202601',
        base_url='https://li.example.test/',
        transport=pinned_transport,
    )
    pinned.get_ad_account(1)
    assert pinned_transport.requests[0].headers['LinkedIn-Version'] == '202601'
    assert pinned_transport.requests[0].url == 'https://li.example.test/rest/adAccounts/1'
    assert li.client is li.client


# MARK: - Accounts and campaigns


def test_list_ad_accounts_request_and_summary() -> None:
    li, transport = _li()
    transport.enqueue(
        json_response(
            {
                'elements': [
                    {'id': 5, 'name': 'Acme', 'status': 'ACTIVE', 'currency': 'USD'},
                    'junk',
                    {'id': 6},
                ],
                'paging': {'start': 0, 'count': 2},
            }
        )
    )
    transport.enqueue(json_response(['not', 'a', 'dict']))
    transport.enqueue(json_response({'elements': 'bad'}))
    result = li.list_ad_accounts(
        q='search', search={'status': {'values': ['ACTIVE']}}, count=5, start=10, include_ids=True
    )
    assert li.list_ad_accounts() == {'accounts': [], 'paging': None}
    assert li.list_ad_accounts() == {'accounts': [], 'paging': None}
    request = transport.requests[0]
    assert request.url == f'{BASE}/rest/adAccounts'
    assert request.headers['X-RestLi-Method'] == 'FINDER'
    assert request.params['q'] == 'search'
    assert request.params['count'] == 5
    assert request.params['start'] == 10
    assert json.loads(request.params['search']) == {'status': {'values': ['ACTIVE']}}
    assert 'search' not in transport.requests[1].params
    assert result['accounts'][0] == {
        'account_ref': 'account_1',
        'name': 'Acme',
        'status': 'ACTIVE',
        'type': '',
        'currency': 'USD',
        'reference': '',
        'ad_account_id': 5,
    }
    assert result['accounts'][1]['account_ref'] == 'account_3'
    assert result['paging'] == {'start': 0, 'count': 2}


def test_account_and_campaign_ids_are_required() -> None:
    li, transport = _li()
    bad_ids: list[Any] = [None, 0, 'abc', {}, []]
    for bad in bad_ids:
        with pytest.raises(ValueError, match='ad_account_id is required'):
            li.get_ad_account(bad)
        with pytest.raises(ValueError, match='ad_account_id is required'):
            li.list_campaigns(bad)
        with pytest.raises(ValueError, match='ad_account_id is required'):
            li.list_creatives(bad)
    with pytest.raises(ValueError, match='ad_account_id and campaign_id are required'):
        li.get_campaign(ad_account_id=1, campaign_id=None)
    with pytest.raises(ValueError, match='ad_account_id and campaign_id are required'):
        li.get_campaign(ad_account_id=0, campaign_id=2)
    with pytest.raises(ValueError, match='ad_account_id, campaign_id, and patch are required'):
        li.update_campaign(ad_account_id=1, campaign_id=2, patch={})
    with pytest.raises(ValueError, match='ad_account_id, campaign_id, and patch are required'):
        li.update_campaign(ad_account_id=1, campaign_id=0, patch={'status': 'PAUSED'})
    assert transport.requests == []


def test_campaign_listing_paging_and_summary() -> None:
    li, transport = _li()
    transport.enqueue(
        json_response(
            {
                'elements': [
                    {
                        'id': 11,
                        'name': 'Spring',
                        'status': 'ACTIVE',
                        'costType': 'CPC',
                        'dailyBudget': {'amount': '5'},
                    },
                    'junk',
                    {'id': 12},
                ],
                'metadata': {'nextPageToken': 'next'},
            }
        )
    )
    transport.enqueue(json_response({'elements': [], 'metadata': 'bad'}))
    result = li.list_campaigns(
        {'ad_account_id': 5}, page_size=5000, page_token='tok', include_ids=True
    )
    plain = li.list_campaigns('5')
    first, second = transport.requests
    assert first.url == f'{BASE}/rest/adAccounts/5/adCampaigns'
    assert first.params == {'q': 'search', 'pageSize': 1000, 'pageToken': 'tok'}
    assert first.headers['X-RestLi-Method'] == 'FINDER'
    assert second.params == {'q': 'search', 'pageSize': 100}
    assert result['campaigns'][0]['cost_type'] == 'CPC'
    assert result['campaigns'][0]['daily_budget'] == {'amount': '5'}
    assert result['campaigns'][0]['campaign_id'] == 11
    assert result['campaigns'][1]['campaign_ref'] == 'campaign_3'
    assert result['next_page_token'] == 'next'
    assert plain == {'campaigns': [], 'next_page_token': None}


def test_get_and_update_campaign() -> None:
    li, transport = _li()
    transport.enqueue(json_response({'id': 11}))
    transport.enqueue(json_response({}))
    li.get_campaign(ad_account_id={'id': 5}, campaign_id=[{'campaign_id': 11}])
    li.update_campaign(ad_account_id=5, campaign_id='11', patch={'status': 'PAUSED'})
    got, patched = transport.requests
    assert got.url == f'{BASE}/rest/adAccounts/5/adCampaigns/11'
    assert (patched.method, patched.url) == ('POST', f'{BASE}/rest/adAccounts/5/adCampaigns/11')
    assert patched.headers['X-RestLi-Method'] == 'PARTIAL_UPDATE'
    assert patched.json_body == {'patch': {'$set': {'status': 'PAUSED'}}}


def test_creative_listing() -> None:
    li, transport = _li()
    transport.enqueue(
        json_response(
            {
                'elements': [
                    {
                        'id': 'urn:li:sponsoredCreative:1',
                        'status': 'ACTIVE',
                        'reviewStatus': 'APPROVED',
                        'createdAt': 1,
                    },
                    'junk',
                    {},
                ],
                'metadata': {'nextPageToken': 'n'},
            }
        )
    )
    transport.enqueue(json_response({}))
    result = li.list_creatives(5, page_size=2000, page_token='t', include_ids=True)
    li.list_creatives(5)
    first, second = transport.requests
    assert first.url == f'{BASE}/rest/adAccounts/5/creatives'
    assert first.params == {'q': 'criteria', 'pageSize': 1000, 'pageToken': 't'}
    assert second.params == {'q': 'criteria', 'pageSize': 100}
    assert result['creatives'][0]['creative_id'] == 'urn:li:sponsoredCreative:1'
    assert result['creatives'][0]['review_status'] == 'APPROVED'
    assert result['creatives'][1]['creative_ref'] == 'creative_3'
    assert result['next_page_token'] == 'n'


# MARK: - Analytics and audiences


def test_ad_analytics_parameters() -> None:
    li, transport = _li()
    transport.enqueue(json_response({'elements': []}))
    transport.enqueue(json_response({'elements': []}))
    date_range = {
        'start': {'year': 2026, 'month': 5, 'day': 1},
        'end': {'year': 2026, 'month': 5, 'day': 7},
    }
    li.ad_analytics(pivot='CAMPAIGN', date_range=date_range)
    li.ad_analytics(
        pivot='CREATIVE',
        date_range=date_range,
        time_granularity='MONTHLY',
        accounts=['urn:li:sponsoredAccount:5'],
        campaigns=['urn:li:sponsoredCampaign:11'],
        creatives=['urn:li:sponsoredCreative:1', 'urn:li:sponsoredCreative:2'],
        fields=['impressions', 'clicks'],
    )
    plain, full = transport.requests
    assert plain.url == f'{BASE}/rest/adAnalytics'
    assert plain.params == {
        'q': 'analytics',
        'pivot': 'CAMPAIGN',
        'timeGranularity': 'DAILY',
        'dateRange': '(start:(year:2026,month:5,day:1),end:(year:2026,month:5,day:7))',
    }
    assert full.params['accounts'] == 'List(urn:li:sponsoredAccount:5)'
    assert full.params['campaigns'] == 'List(urn:li:sponsoredCampaign:11)'
    assert full.params['creatives'] == 'List(urn:li:sponsoredCreative:1,urn:li:sponsoredCreative:2)'
    assert full.params['fields'] == 'impressions,clicks'
    assert full.params['timeGranularity'] == 'MONTHLY'
    with pytest.raises(ValueError, match='invalid pivot'):
        li.ad_analytics(pivot='MEMBER_JOB_TITLE', date_range=date_range)
    with pytest.raises(ValueError, match='pivot and date_range are required'):
        li.ad_analytics(pivot='', date_range=date_range)


def test_dmp_segments() -> None:
    li, transport = _li()
    transport.enqueue(
        json_response(
            {
                'elements': [
                    {
                        'id': 3,
                        'segment': 'urn:li:adSegment:3',
                        'name': 'Buyers',
                        'audienceSizeLowerBound': 300,
                    },
                    'junk',
                    {},
                ],
                'paging': {'total': 2},
            }
        )
    )
    result = li.list_dmp_segments(
        account='urn:li:sponsoredAccount:5', count=5, start=2, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/rest/dmpSegments'
    assert request.params == {
        'q': 'account',
        'account': 'urn:li:sponsoredAccount:5',
        'count': 5,
        'start': 2,
    }
    assert result['segments'][0]['audience_size_lower'] == 300
    assert result['segments'][0]['segment_id'] == 3
    assert result['segments'][0]['segment_urn'] == 'urn:li:adSegment:3'
    assert result['segments'][1]['segment_ref'] == 'segment_3'
    assert result['paging'] == {'total': 2}
    with pytest.raises(ValueError, match='account is required'):
        li.list_dmp_segments(account='')


def test_adding_users_to_segments_resolves_segment_ids() -> None:
    li, transport = _li()
    for _ in range(6):
        transport.enqueue(json_response({}))
    users = [{'action': 'ADD', 'userIds': [{'idType': 'SHA256_EMAIL', 'idValue': 'abc'}]}]
    li.add_users_to_dmp_segment(segment_id=3, users=users)
    li.add_users_to_dmp_segment(segment_id={'segment_id': 4, 'id': 99}, users=users)
    li.add_users_to_dmp_segment(segment_id={'id': 5}, users=users)
    li.add_users_to_dmp_segment(segment_id=[{'other': 1}, {'id': 6}], users=users)
    li.add_users_to_dmp_segment(segment_id=[{'other': 1}, '7'], users=users)
    li.add_users_to_dmp_segment(segment_id=('8',), users=users)
    assert [r.url.split('/')[-2] for r in transport.requests] == ['3', '4', '5', '6', '7', '8']
    assert transport.requests[0].url == f'{BASE}/rest/dmpSegments/3/users'
    assert transport.requests[0].json_body == {'elements': users}
    bad_segments: list[Any] = [None, 0, {}, [], [{}]]
    for bad in bad_segments:
        with pytest.raises(ValueError, match='segment_id and users are required'):
            li.add_users_to_dmp_segment(segment_id=bad, users=users)
    with pytest.raises(ValueError, match='segment_id and users are required'):
        li.add_users_to_dmp_segment(segment_id=3, users=[])


def test_creative_ids_are_hidden_and_stray_segment_items_skipped() -> None:
    li, transport = _li()
    transport.enqueue(json_response({'elements': [{'id': 'urn:li:sponsoredCreative:1'}]}))
    transport.enqueue(json_response({}))
    assert 'creative_id' not in li.list_creatives(5)['creatives'][0]
    li.add_users_to_dmp_segment(segment_id=[{'other': 1}, 5, '7'], users=[{'action': 'ADD'}])
    assert transport.requests[-1].url == f'{BASE}/rest/dmpSegments/7/users'

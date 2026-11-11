# pyright: strict, reportPrivateUsage=false
"""Characterization of the TikTok Ads tools: JSON-encoded params, id coercion, summaries."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, cast

import pytest

from maivn_tools.connectors.tiktok_ads import TikTokAdsToolSet
from maivn_tools.connectors.tiktok_ads.connector import _coerce_id
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://business-api.tiktok.com/open_api/v1.3'


def _tt() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return TikTokAdsToolSet(access_token='tt-fake', transport=transport), transport


def _page(*rows: Any, page_info: Any = None) -> dict[str, Any]:
    return {'code': 0, 'message': 'OK', 'data': {'list': list(rows), 'page_info': page_info}}


# MARK: - Helpers and construction


def test_id_coercion_shapes() -> None:
    assert _coerce_id(None, key='campaign_id') is None
    assert _coerce_id(5, key='campaign_id') == 5
    assert _coerce_id('abc', key='campaign_id') == 'abc'
    assert _coerce_id({'campaign_id': 'a', 'id': 'b'}, key='campaign_id') == 'a'
    for other in ('id', 'ad_id', 'adgroup_id', 'advertiser_id'):
        assert _coerce_id({other: 'x'}, key='campaign_id') == 'x'
    assert _coerce_id({'other': 1.5}, key='campaign_id') is None
    assert _coerce_id([{}, 'second'], key='campaign_id') == 'second'
    assert _coerce_id(({'id': 'third'},), key='campaign_id') == 'third'
    assert _coerce_id([], key='campaign_id') is None
    assert _coerce_id(1.5, key='campaign_id') is None


def test_constructor_and_header_auth() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        TikTokAdsToolSet(access_token='')
    tt, transport = _tt()
    transport.enqueue(json_response(_page()))
    tt.list_campaigns(advertiser_id='a1')
    assert transport.requests[0].headers['Access-Token'] == 'tt-fake'
    assert transport.requests[0].url == f'{BASE}/campaign/get/'
    assert tt.client is tt.client


# MARK: - Advertisers and reports


def test_advertiser_reads_and_reports() -> None:
    tt, transport = _tt()
    for _ in range(3):
        transport.enqueue(json_response({'code': 0}))
    tt.list_advertisers(app_id='app-1', secret='secret-fake')
    tt.get_advertiser_info(advertiser_ids=['a1', 'a2'])
    tt.get_reports(
        advertiser_id='a1',
        report_type='BASIC',
        data_level='AUCTION_CAMPAIGN',
        dimensions=['campaign_id'],
        metrics=['spend', 'impressions'],
        start_date='2026-05-01',
        end_date='2026-05-07',
        page=2,
        page_size=50,
    )
    advertisers, info, report = transport.requests
    assert advertisers.url == f'{BASE}/oauth2/advertiser/get/'
    assert advertisers.params == {'app_id': 'app-1', 'secret': 'secret-fake'}
    assert info.url == f'{BASE}/advertiser/info/'
    assert json.loads(info.params['advertiser_ids']) == ['a1', 'a2']
    assert report.url == f'{BASE}/report/integrated/get/'
    assert json.loads(report.params['dimensions']) == ['campaign_id']
    assert json.loads(report.params['metrics']) == ['spend', 'impressions']
    assert report.params['page'] == 2
    assert report.params['page_size'] == 50
    with pytest.raises(ValueError, match='app_id and secret are required'):
        tt.list_advertisers(app_id='', secret='s')
    with pytest.raises(ValueError, match='advertiser_ids is required'):
        tt.get_advertiser_info(advertiser_ids=[])
    with pytest.raises(ValueError, match='are required'):
        tt.get_reports(
            advertiser_id='',
            report_type='BASIC',
            data_level='x',
            dimensions=['d'],
            metrics=['m'],
            start_date='a',
            end_date='b',
        )


# MARK: - Table-driven listings

_LISTINGS: list[tuple[str, str, str, str, dict[str, str]]] = [
    (
        'list_campaigns',
        'campaigns',
        'campaign',
        '/campaign/get/',
        {'campaign_id': 'c1', 'advertiser_id': 'a1'},
    ),
    (
        'list_ad_groups',
        'ad_groups',
        'ad_group',
        '/adgroup/get/',
        {'adgroup_id': 'g1', 'campaign_id': 'c1'},
    ),
    (
        'list_ads',
        'ads',
        'ad',
        '/ad/get/',
        {'ad_id': 'ad1', 'adgroup_id': 'g1', 'campaign_id': 'c1'},
    ),
]


@pytest.mark.parametrize(('tool', 'key', 'ref', 'path', 'ids'), _LISTINGS)
def test_listing_tools(tool: str, key: str, ref: str, path: str, ids: dict[str, str]) -> None:
    tt, transport = _tt()
    call = cast('Callable[..., Any]', getattr(tt, tool))
    transport.enqueue(
        json_response(_page({**ids, 'status': 'ENABLE'}, 'junk', {}, page_info={'page': 2}))
    )
    transport.enqueue(json_response(_page({**ids})))
    result = call(
        advertiser_id='a1', filtering={'status': 'ENABLE'}, page=2, page_size=5, include_ids=True
    )
    plain = call(advertiser_id='a1')
    first, second = transport.requests
    assert first.url == f'{BASE}{path}'
    assert first.params['advertiser_id'] == 'a1'
    assert first.params['page'] == 2
    assert first.params['page_size'] == 5
    assert json.loads(first.params['filtering']) == {'status': 'ENABLE'}
    assert 'filtering' not in second.params
    assert second.params['page_size'] == 10
    rows = result[key]
    assert len(rows) == 2
    assert rows[0][f'{ref}_ref'] == f'{ref}_1'
    assert rows[1][f'{ref}_ref'] == f'{ref}_3'
    for id_key, value in ids.items():
        assert rows[0][id_key] == value
        assert id_key not in plain[key][0]
    assert result['page_info'] == {'page': 2}
    assert result['code'] == 0
    assert result['message'] == 'OK'
    with pytest.raises(ValueError, match='advertiser_id is required'):
        call(advertiser_id='')


def test_audience_listing() -> None:
    tt, transport = _tt()
    transport.enqueue(
        json_response(
            _page(
                {'audience_id': 'au1', 'audience_name': 'Buyers', 'cover_num': 1000},
                'junk',
                {},
                page_info={'total_number': 3},
            )
        )
    )
    transport.enqueue(json_response(_page({'audience_id': 'au1'})))
    result = tt.list_audiences(advertiser_id='a1', page=3, page_size=4, include_ids=True)
    plain = tt.list_audiences(advertiser_id='a1')
    first, second = transport.requests
    assert first.url == f'{BASE}/dmp/custom_audience/list/'
    assert first.params == {'advertiser_id': 'a1', 'page': 3, 'page_size': 4}
    assert second.params == {'advertiser_id': 'a1', 'page': 1, 'page_size': 10}
    assert result['audiences'][0]['audience_id'] == 'au1'
    assert result['audiences'][0]['cover_num'] == 1000
    assert result['audiences'][1]['audience_ref'] == 'audience_3'
    assert 'audience_id' not in plain['audiences'][0]
    with pytest.raises(ValueError, match='advertiser_id is required'):
        tt.list_audiences(advertiser_id='')


# MARK: - Campaign writes


def test_campaign_creation_and_update() -> None:
    tt, transport = _tt()
    for _ in range(4):
        transport.enqueue(json_response({'code': 0}))
    tt.create_campaign(advertiser_id='a1', campaign_name='Spring', objective_type='TRAFFIC')
    tt.create_campaign(
        advertiser_id='a1',
        campaign_name='Summer',
        objective_type='CONVERSIONS',
        budget_mode='BUDGET_MODE_TOTAL',
        budget=500.0,
    )
    tt.update_campaign(advertiser_id='a1', campaign_id={'campaign_id': 'c1'}, fields={'budget': 10})
    tt.update_campaign(advertiser_id='a1', campaign_id=['c2'], fields={'campaign_name': 'New'})
    minimal, full, update_dict, update_list = transport.requests
    assert minimal.url == f'{BASE}/campaign/create/'
    assert minimal.json_body == {
        'advertiser_id': 'a1',
        'campaign_name': 'Spring',
        'objective_type': 'TRAFFIC',
        'budget_mode': 'BUDGET_MODE_DAY',
    }
    assert full.json_body['budget'] == 500.0
    assert full.json_body['budget_mode'] == 'BUDGET_MODE_TOTAL'
    assert update_dict.url == f'{BASE}/campaign/update/'
    assert update_dict.json_body == {'advertiser_id': 'a1', 'campaign_id': 'c1', 'budget': 10}
    assert update_list.json_body['campaign_id'] == 'c2'
    with pytest.raises(ValueError, match='advertiser_id, campaign_name, and objective_type'):
        tt.create_campaign(advertiser_id='a1', campaign_name='', objective_type='TRAFFIC')
    with pytest.raises(ValueError, match='advertiser_id, campaign_id, and fields are required'):
        tt.update_campaign(advertiser_id='', campaign_id='c1', fields={'a': 1})
    with pytest.raises(ValueError, match='advertiser_id, campaign_id, and fields are required'):
        tt.update_campaign(advertiser_id='a1', campaign_id=None, fields={'a': 1})
    with pytest.raises(ValueError, match='advertiser_id, campaign_id, and fields are required'):
        tt.update_campaign(advertiser_id='a1', campaign_id='c1', fields={})


def test_campaign_status_updates() -> None:
    tt, transport = _tt()
    transport.enqueue(json_response({'code': 0}))
    tt.update_campaign_status(
        advertiser_id='a1',
        campaign_ids=['c1', {'campaign_id': 'c2'}, None, {}, 7],
        operation_status='DISABLE',
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/campaign/status/update/'
    assert request.json_body == {
        'advertiser_id': 'a1',
        'campaign_ids': ['c1', 'c2', 7],
        'operation_status': 'DISABLE',
    }
    with pytest.raises(ValueError, match='operation_status must be ENABLE/DISABLE/DELETE'):
        tt.update_campaign_status(advertiser_id='a1', campaign_ids=['c1'], operation_status='PAUSE')
    with pytest.raises(ValueError, match='campaign_ids must contain at least one valid id'):
        tt.update_campaign_status(
            advertiser_id='a1', campaign_ids=[None, {}], operation_status='ENABLE'
        )
    with pytest.raises(ValueError, match='are required'):
        tt.update_campaign_status(advertiser_id='a1', campaign_ids=[], operation_status='ENABLE')
    assert len(transport.requests) == 1


@pytest.mark.parametrize('status', ['ENABLE', 'DISABLE', 'DELETE'])
def test_every_documented_campaign_operation_status_is_accepted(status: str) -> None:
    tt, transport = _tt()
    transport.enqueue(json_response({'code': 0}))
    tt.update_campaign_status(advertiser_id='a1', campaign_ids=['c1'], operation_status=status)
    assert transport.requests[0].json_body['operation_status'] == status

# pyright: strict
"""Characterization tests for the Google Ads connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.google_ads import GoogleAdsToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://googleads.googleapis.com'


def _ga(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        GoogleAdsToolSet(
            access_token='ga-secret', developer_token='dev-secret', transport=transport, **kwargs
        ),
        transport,
    )


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_auth_headers() -> None:
    with pytest.raises(ValueError, match='access_token and developer_token are required'):
        GoogleAdsToolSet(access_token='', developer_token='d')
    with pytest.raises(ValueError, match='access_token and developer_token are required'):
        GoogleAdsToolSet(access_token='t', developer_token='')
    tool, transport = _ga({'resourceNames': []})
    tool.list_accessible_customers()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v24/customers:listAccessibleCustomers'
    assert request.headers['Authorization'] == 'Bearer ga-secret'
    assert request.headers['developer-token'] == 'dev-secret'
    assert 'login-customer-id' not in request.headers
    assert tool.client is tool.client
    manager, transport2 = _ga({}, login_customer_id='999-888-7777', api_version='v20')
    manager.list_accessible_customers()
    assert transport2.requests[0].headers['login-customer-id'] == '999-888-7777'
    assert transport2.requests[0].url == f'{_BASE}/v20/customers:listAccessibleCustomers'


def test_auth_strategy_description_hides_secrets() -> None:
    tool, _ = _ga()
    description = tool.client.auth.describe()
    assert description == {'mode': 'oauth2_auth_code', 'scheme': 'google-ads-oauth'}
    assert 'ga-secret' not in str(description)
    assert 'dev-secret' not in str(description)


def test_customer_id_resolution_shapes() -> None:
    tool, transport = _ga(*[{}] * 7)
    tool.search(customer_id='123-456-7890', query='SELECT campaign.id FROM campaign')
    tool.search(customer_id='1234567890', query='q')
    tool.search(customer_id={'customer_id': '111-222-3333'}, query='q')
    tool.search(customer_id={'id': '000', 'customer_id': '444-555-6666'}, query='q')
    tool.search(customer_id={'resourceName': 'customers/7778889999/campaigns/1'}, query='q')
    tool.search(customer_id=[{'x': 1}, '5551112222'], query='q')
    tool.search(customer_id=({'resourceName': 'customers/3334445555'},), query='q')
    assert [r.url.split('/customers/')[1] for r in transport.requests] == [
        '1234567890/googleAds:search',
        '1234567890/googleAds:search',
        '1112223333/googleAds:search',
        '4445556666/googleAds:search',
        '7778889999/googleAds:search',
        '5551112222/googleAds:search',
        '3334445555/googleAds:search',
    ]


def test_customer_id_resolution_failures() -> None:
    tool, transport = _ga()
    for bad in _vals(
        '', None, 5, {}, {'x': 1}, {'resourceName': 'campaigns/1'}, {'customer_id': 5}, [], [{}]
    ):
        with pytest.raises(ValueError, match='customer_id and query are required'):
            tool.search(customer_id=bad, query='q')
    with pytest.raises(ValueError, match='customer_id and query are required'):
        tool.search(customer_id='123', query='')
    with pytest.raises(ValueError, match='customer_id and query are required'):
        tool.search_stream(customer_id='', query='q')
    with pytest.raises(ValueError, match='customer_id and query are required'):
        tool.search_stream(customer_id='123', query='')
    assert transport.requests == []


def test_search_and_stream_bodies() -> None:
    tool, transport = _ga({'results': []}, {'results': []}, {'results': []})
    tool.search(customer_id='123', query='SELECT 1')
    tool.search(customer_id='123', query='SELECT 1', page_size=50, page_token='next')
    tool.search_stream(customer_id='123', query='SELECT 1')
    first, second, third = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/v24/customers/123/googleAds:search')
    assert first.json_body == {'query': 'SELECT 1', 'pageSize': 1000}
    assert second.json_body == {'query': 'SELECT 1', 'pageSize': 50, 'pageToken': 'next'}
    assert third.url == f'{_BASE}/v24/customers/123/googleAds:searchStream'
    assert third.json_body == {'query': 'SELECT 1'}


# (method, kwargs, path suffix, json body)
_MUTATIONS: list[tuple[str, dict[str, Any], str, dict[str, Any]]] = [
    (
        'mutate_campaigns',
        {'customer_id': '123', 'operations': [{'create': {}}]},
        '/customers/123/campaigns:mutate',
        {'operations': [{'create': {}}], 'partialFailure': False, 'validateOnly': False},
    ),
    (
        'mutate_campaigns',
        {
            'customer_id': '123',
            'operations': [{'update': {}}],
            'partial_failure': True,
            'validate_only': True,
        },
        '/customers/123/campaigns:mutate',
        {'operations': [{'update': {}}], 'partialFailure': True, 'validateOnly': True},
    ),
    (
        'mutate_ad_groups',
        {'customer_id': '123', 'operations': [{'create': {}}]},
        '/customers/123/adGroups:mutate',
        {'operations': [{'create': {}}], 'partialFailure': False},
    ),
    (
        'mutate_ad_group_ads',
        {'customer_id': '123', 'operations': [{'create': {}}], 'partial_failure': True},
        '/customers/123/adGroupAds:mutate',
        {'operations': [{'create': {}}], 'partialFailure': True},
    ),
    (
        'mutate_campaign_budgets',
        {'customer_id': '123', 'operations': [{'create': {}}]},
        '/customers/123/campaignBudgets:mutate',
        {'operations': [{'create': {}}]},
    ),
    (
        'upload_click_conversions',
        {'customer_id': '123', 'conversions': [{'gclid': 'g'}]},
        '/customers/123:uploadClickConversions',
        {'conversions': [{'gclid': 'g'}], 'partialFailure': True},
    ),
    (
        'upload_click_conversions',
        {'customer_id': '123', 'conversions': [{'gclid': 'g'}], 'partial_failure': False},
        '/customers/123:uploadClickConversions',
        {'conversions': [{'gclid': 'g'}], 'partialFailure': False},
    ),
    (
        'upload_offline_user_data',
        {'customer_id': '123', 'operations': [{'create': {}}]},
        '/customers/123:uploadUserData',
        {'operations': [{'create': {}}], 'enablePartialFailure': True},
    ),
    (
        'upload_offline_user_data',
        {'customer_id': '123', 'operations': [{'create': {}}], 'enable_partial_failure': False},
        '/customers/123:uploadUserData',
        {'operations': [{'create': {}}], 'enablePartialFailure': False},
    ),
]


@pytest.mark.parametrize(('method', 'kwargs', 'suffix', 'body'), _MUTATIONS)
def test_mutation_and_upload_bodies(
    method: str, kwargs: dict[str, Any], suffix: str, body: dict[str, Any]
) -> None:
    tool, transport = _ga({'ok': True})
    assert getattr(tool, method)(**kwargs) == {'ok': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.json_body) == (
        'POST',
        f'{_BASE}/v24{suffix}',
        body,
    )


@pytest.mark.parametrize(
    ('method', 'empty_key'),
    [
        ('mutate_campaigns', 'operations'),
        ('mutate_ad_groups', 'operations'),
        ('mutate_ad_group_ads', 'operations'),
        ('mutate_campaign_budgets', 'operations'),
        ('upload_click_conversions', 'conversions'),
        ('upload_offline_user_data', 'operations'),
    ],
)
def test_mutations_require_customer_and_payload(method: str, empty_key: str) -> None:
    tool, transport = _ga()
    with pytest.raises(ValueError, match=f'customer_id and {empty_key} are required'):
        getattr(tool, method)(customer_id='', **{empty_key: [{'a': 1}]})
    with pytest.raises(ValueError, match=f'customer_id and {empty_key} are required'):
        getattr(tool, method)(customer_id='123', **{empty_key: []})
    assert transport.requests == []

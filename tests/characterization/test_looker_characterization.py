# pyright: strict
"""Characterization tests for the Looker connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.looker import LookerToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response, text_response

BASE = 'https://acme.looker.test'


def _looker(*responses: Any) -> tuple[LookerToolSet, MockTransport]:
    transport = MockTransport()
    for response in responses:
        transport.enqueue(
            response if isinstance(response, HttpResponse) else json_response(response)
        )
    return (
        LookerToolSet(base_url=f'{BASE}/', access_token='lk-fake', transport=transport),
        transport,
    )


def test_constructor_uses_the_token_scheme_and_validates() -> None:
    looker, transport = _looker({'id': 1})
    looker.me()
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/4.0/user'
    assert request.headers['Authorization'] == 'token lk-fake'
    assert looker.client.auth is not None
    with pytest.raises(ValueError, match='base_url and access_token are required'):
        LookerToolSet(base_url='', access_token='t')
    with pytest.raises(ValueError, match='base_url and access_token are required'):
        LookerToolSet(base_url=BASE, access_token='')


# MARK: - Looks


def test_list_looks_summaries_and_passthrough() -> None:
    looker, transport = _looker(
        [
            {'id': 5, 'title': 'Revenue', 'description': None, 'view_count': 9, 'updated_at': 't'},
            'junk',
            {'id': 7},
        ],
        {'message': 'not a list'},
        [],
    )
    result = looker.list_looks(fields='id,title', limit=5, offset=10, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/4.0/looks'
    assert request.params == {'limit': 5, 'fields': 'id,title', 'offset': 10}
    assert result['looks'][0] == {
        'look_ref': 'look_1',
        'title': 'Revenue',
        'description': '',
        'view_count': 9,
        'updated_at': 't',
        'look_id': 5,
    }
    assert result['looks'][1]['look_ref'] == 'look_3'
    assert result['looks'][1]['view_count'] == 0
    assert looker.list_looks() == {'message': 'not a list'}
    assert transport.requests[1].params == {'limit': 25}


def test_look_summaries_hide_ids_by_default() -> None:
    looker, _ = _looker([{'id': 5, 'title': 'x'}])
    assert 'look_id' not in looker.list_looks()['looks'][0]


def test_get_and_run_look() -> None:
    looker, transport = _looker(
        {'id': 5},
        {'id': 5},
        [{'a': 1}],
        text_response('a,b\n1,2'),
        [],
    )
    looker.get_look(5, fields='id,title')
    looker.get_look(5)
    assert looker.run_look(5, result_format='json_detail', limit=10) == [{'a': 1}]
    assert looker.run_look(5, result_format='csv') == {'status': 200, 'body': 'a,b\n1,2'}
    looker.run_look(5)
    get, get_bare, run, run_csv, run_default = transport.requests
    assert get.url == f'{BASE}/api/4.0/looks/5'
    assert get.params == {'fields': 'id,title'}
    assert get_bare.params == {}
    assert run.url == f'{BASE}/api/4.0/looks/5/run/json_detail'
    assert run.params == {'limit': 10}
    assert run_csv.params == {}
    assert run_default.url == f'{BASE}/api/4.0/looks/5/run/json'
    with pytest.raises(ValueError, match='look_id is required'):
        looker.get_look(0)
    with pytest.raises(ValueError, match='look_id is required'):
        looker.run_look(0)
    with pytest.raises(ValueError, match='invalid result_format'):
        looker.run_look(5, result_format='pdf')
    with pytest.raises(ValueError, match='invalid result_format'):
        looker.run_look(5, result_format='json/../../user')


# MARK: - Dashboards


def test_dashboards() -> None:
    looker, transport = _looker(
        [
            {
                'id': 'd1',
                'title': 'KPIs',
                'description': 'About',
                'view_count': 3,
                'updated_at': 't',
            },
            'junk',
        ],
        {'message': 'not a list'},
        {'id': 'd1'},
        {'id': 'd1'},
    )
    result = looker.list_dashboards(fields='id,title', include_ids=True)
    assert transport.requests[0].url == f'{BASE}/api/4.0/dashboards'
    assert transport.requests[0].params == {'fields': 'id,title'}
    assert result['dashboards'] == [
        {
            'dashboard_ref': 'dashboard_1',
            'title': 'KPIs',
            'description': 'About',
            'view_count': 3,
            'updated_at': 't',
            'dashboard_id': 'd1',
        }
    ]
    assert looker.list_dashboards() == {'message': 'not a list'}
    assert transport.requests[1].params == {}
    looker.get_dashboard('d1', fields='id')
    looker.get_dashboard('d1')
    assert transport.requests[2].url == f'{BASE}/api/4.0/dashboards/d1'
    assert transport.requests[2].params == {'fields': 'id'}
    assert transport.requests[3].params == {}
    with pytest.raises(ValueError, match='dashboard_id is required'):
        looker.get_dashboard('')


def test_dashboard_summaries_hide_ids_by_default() -> None:
    looker, _ = _looker([{'id': 'd1'}])
    assert 'dashboard_id' not in looker.list_dashboards()['dashboards'][0]


# MARK: - Queries and users


def test_create_and_run_query() -> None:
    looker, transport = _looker({'id': 11}, {'id': 12}, [{'rows': 1}], text_response('csv-body'))
    looker.create_query(
        model='sales',
        view='orders',
        fields=['orders.id', 'orders.total'],
        filters={'orders.status': 'complete'},
        sorts=['orders.total desc'],
        limit=100,
    )
    looker.create_query(model='sales', view='orders', fields=['orders.id'])
    assert looker.run_query(11) == [{'rows': 1}]
    assert looker.run_query(11, result_format='csv') == {'status': 200, 'body': 'csv-body'}
    full, bare, run, run_csv = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/api/4.0/queries')
    assert full.json_body == {
        'model': 'sales',
        'view': 'orders',
        'fields': ['orders.id', 'orders.total'],
        'filters': {'orders.status': 'complete'},
        'sorts': ['orders.total desc'],
        'limit': 100,
    }
    assert bare.json_body == {'model': 'sales', 'view': 'orders', 'fields': ['orders.id']}
    assert run.url == f'{BASE}/api/4.0/queries/11/run/json'
    assert run_csv.url == f'{BASE}/api/4.0/queries/11/run/csv'
    with pytest.raises(ValueError, match='model, view, and fields are required'):
        looker.create_query(model='', view='v', fields=['f'])
    with pytest.raises(ValueError, match='model, view, and fields are required'):
        looker.create_query(model='m', view='v', fields=[])
    with pytest.raises(ValueError, match='query_id is required'):
        looker.run_query(0)


def test_list_users_summaries() -> None:
    looker, transport = _looker(
        [
            {
                'id': 1,
                'display_name': 'Ann Lee',
                'first_name': 'Ann',
                'email': 'ann@example.test',
                'is_disabled': True,
            },
            'junk',
            {'id': 3, 'first_name': 'Bob'},
        ],
        {'message': 'not a list'},
    )
    result = looker.list_users(limit=5, offset=2, sorts='id', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/4.0/users'
    assert request.params == {'limit': 5, 'offset': 2, 'sorts': 'id'}
    assert result['users'][0] == {
        'user_ref': 'user_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'is_disabled': True,
        'user_id': 1,
    }
    assert result['users'][1] == {
        'user_ref': 'user_3',
        'name': 'Bob',
        'email': '',
        'is_disabled': False,
        'user_id': 3,
    }
    assert looker.list_users() == {'message': 'not a list'}
    assert transport.requests[1].params == {'limit': 25}


def test_user_summaries_hide_ids_by_default() -> None:
    looker, _ = _looker([{'id': 1}])
    assert 'user_id' not in looker.list_users()['users'][0]


def test_search_content_url_encodes_the_search_terms() -> None:
    looker, transport = _looker({'content': []}, {'content': []})
    looker.search_content('sales / q1 & more?', types='dashboard,look', limit=5, offset=3)
    looker.search_content('plain')
    quoted, plain = transport.requests
    assert quoted.url == f'{BASE}/api/4.0/content/sales%20%2F%20q1%20%26%20more%3F'
    assert quoted.params == {'limit': 5, 'types': 'dashboard,look', 'offset': 3}
    assert plain.params == {'limit': 25}
    with pytest.raises(ValueError, match='terms is required'):
        looker.search_content('')

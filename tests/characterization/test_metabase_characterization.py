# pyright: strict
"""Characterization tests for the Metabase connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.metabase import MetabaseToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://metabase.example.test'


def _mb(*bodies: Any, **kwargs: Any) -> tuple[MetabaseToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    options: dict[str, Any] = {'base_url': f'{BASE}/', 'api_key': 'mb-fake'}
    options.update(kwargs)
    return MetabaseToolSet(transport=transport, **options), transport


def test_auth_header_depends_on_key_kind() -> None:
    mb, transport = _mb({'id': 1})
    mb.get_current_user()
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/user/current'
    assert request.headers['X-API-KEY'] == 'mb-fake'
    assert 'X-Metabase-Session' not in request.headers
    assert mb.client.auth is not None
    session, session_transport = _mb({'id': 1}, key_kind='session')
    session.get_current_user()
    assert session_transport.requests[0].headers['X-Metabase-Session'] == 'mb-fake'
    assert 'X-API-KEY' not in session_transport.requests[0].headers


def test_constructor_validation() -> None:
    with pytest.raises(ValueError, match='base_url and api_key are required'):
        MetabaseToolSet(base_url='', api_key='k')
    with pytest.raises(ValueError, match='base_url and api_key are required'):
        MetabaseToolSet(base_url=BASE, api_key='')
    with pytest.raises(ValueError, match='key_kind must be api or session'):
        MetabaseToolSet(base_url=BASE, api_key='k', key_kind='cookie')


# MARK: - Cards


def test_list_cards_summaries() -> None:
    mb, transport = _mb(
        [
            {
                'id': 1,
                'name': 'Revenue',
                'description': None,
                'display': 'bar',
                'creator': {'email': 'ann@example.test'},
                'updated_at': 't',
            },
            'junk',
            {'id': 3, 'creator': 'bad'},
        ],
        [{'id': 1}, {'id': 2}, {'id': 3}],
        [{'id': 1}, {'id': 2}],
        {'message': 'not a list'},
    )
    result = mb.list_cards(collection_id=7, archived=True, limit=50, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/card'
    assert request.params == {'archived': 'true', 'collection_id': 7}
    assert result['totalAvailable'] == 3
    assert result['cards'][0] == {
        'card_ref': 'card_1',
        'name': 'Revenue',
        'description': '',
        'display': 'bar',
        'creator_email': 'ann@example.test',
        'updated_at': 't',
        'card_id': 1,
    }
    assert result['cards'][1]['card_ref'] == 'card_3'
    assert result['cards'][1]['creator_email'] == ''
    limited = mb.list_cards(limit=2)
    assert transport.requests[1].params == {'archived': 'false'}
    assert [c['card_ref'] for c in limited['cards']] == ['card_1', 'card_2']
    assert limited['totalAvailable'] == 3
    assert 'card_id' not in limited['cards'][0]
    unlimited = mb.list_cards(limit=0)
    assert len(unlimited['cards']) == 2
    assert mb.list_cards() == {'message': 'not a list'}


def test_get_and_run_card() -> None:
    mb, transport = _mb({'id': 1}, {'data': {}}, {'data': {}})
    mb.get_card(1)
    mb.run_card_query(1, parameters=[{'type': 'category', 'value': ['a']}])
    mb.run_card_query(1)
    get, run, run_bare = transport.requests
    assert get.url == f'{BASE}/api/card/1'
    assert (run.method, run.url) == ('POST', f'{BASE}/api/card/1/query')
    assert run.json_body == {'parameters': [{'type': 'category', 'value': ['a']}]}
    assert run_bare.json_body is None
    with pytest.raises(ValueError, match='card_id is required'):
        mb.get_card(0)
    with pytest.raises(ValueError, match='card_id is required'):
        mb.run_card_query(0)


# MARK: - Dashboards and catalog


def test_list_dashboards_summaries() -> None:
    mb, transport = _mb(
        [
            {
                'id': 4,
                'name': 'KPIs',
                'description': 'About',
                'creator': {'email': 'bob@example.test'},
                'updated_at': 't',
            },
            'junk',
            {'id': 6, 'description': None, 'creator': 'bad'},
        ],
        [{'id': 1}, {'id': 2}, {'id': 3}],
        {'message': 'not a list'},
    )
    result = mb.list_dashboards(f='mine', limit=50, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/dashboard'
    assert request.params == {'f': 'mine'}
    assert result['totalAvailable'] == 3
    assert result['dashboards'][0] == {
        'dashboard_ref': 'dashboard_1',
        'name': 'KPIs',
        'description': 'About',
        'creator_email': 'bob@example.test',
        'updated_at': 't',
        'dashboard_id': 4,
    }
    assert result['dashboards'][1]['dashboard_ref'] == 'dashboard_3'
    assert result['dashboards'][1]['creator_email'] == ''
    limited = mb.list_dashboards(limit=2)
    assert transport.requests[1].params == {}
    assert len(limited['dashboards']) == 2
    assert 'dashboard_id' not in limited['dashboards'][0]
    assert mb.list_dashboards() == {'message': 'not a list'}


def test_dashboards_databases_and_collections() -> None:
    mb, transport = _mb({'id': 4}, {'data': []}, [])
    mb.get_dashboard(4)
    mb.list_databases()
    mb.list_collections()
    assert [r.url for r in transport.requests] == [
        f'{BASE}/api/dashboard/4',
        f'{BASE}/api/database',
        f'{BASE}/api/collection',
    ]
    with pytest.raises(ValueError, match='dashboard_id is required'):
        mb.get_dashboard(0)


# MARK: - Dataset queries and search


def test_query_dataset_native_and_structured() -> None:
    mb, transport = _mb({'data': {}}, {'data': {}})
    mb.query_dataset(
        database=2,
        native={'query': 'SELECT 1', 'template-tags': {}},
        parameters=[{'type': 'category'}],
    )
    mb.query_dataset(database=2, query_type='query', query={'source-table': 5, 'limit': 10})
    native, structured = transport.requests
    assert (native.method, native.url) == ('POST', f'{BASE}/api/dataset')
    assert native.json_body == {
        'database': 2,
        'type': 'native',
        'native': {'query': 'SELECT 1', 'template-tags': {}},
        'parameters': [{'type': 'category'}],
    }
    assert structured.json_body == {
        'database': 2,
        'type': 'query',
        'query': {'source-table': 5, 'limit': 10},
    }
    with pytest.raises(ValueError, match='database is required'):
        mb.query_dataset(database=0, native={'query': 'x'})
    with pytest.raises(ValueError, match='query_type must be native or query'):
        mb.query_dataset(database=2, query_type='mbql', native={'query': 'x'})
    with pytest.raises(ValueError, match='native is required when query_type=native'):
        mb.query_dataset(database=2)
    with pytest.raises(ValueError, match='query is required when query_type=query'):
        mb.query_dataset(database=2, query_type='query')
    assert len(transport.requests) == 2


def test_search() -> None:
    mb, transport = _mb({'data': []}, {'data': []})
    mb.search('revenue', models=['card', 'dashboard'], limit=5)
    mb.search('revenue')
    full, bare = transport.requests
    assert full.url == f'{BASE}/api/search'
    assert full.params == {'q': 'revenue', 'models': ['card', 'dashboard'], 'limit': 5}
    assert bare.params == {'q': 'revenue'}
    with pytest.raises(ValueError, match='q is required'):
        mb.search('')

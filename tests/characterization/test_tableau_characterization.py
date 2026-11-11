# pyright: strict
"""Characterization of the Tableau tools: site paths, container parsing, view exports."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.tableau import TableauToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

SERVER = 'https://tableau.example.test'
API = f'{SERVER}/api/3.24'
SITE = f'{API}/sites/site-1'


def _tab() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return (
        TableauToolSet(
            server_url=f'{SERVER}/', site_id='site-1', auth_token='tok-fake', transport=transport
        ),
        transport,
    )


# MARK: - Construction


def test_constructor_header_auth_and_versioned_paths() -> None:
    with pytest.raises(ValueError, match='are required'):
        TableauToolSet(server_url='', site_id='s', auth_token='t')
    with pytest.raises(ValueError, match='are required'):
        TableauToolSet(server_url=SERVER, site_id='', auth_token='t')
    with pytest.raises(ValueError, match='are required'):
        TableauToolSet(server_url=SERVER, site_id='s', auth_token='')
    tab, transport = _tab()
    transport.enqueue(json_response({'serverInfo': {}}))
    transport.enqueue(json_response({}))
    tab.get_server_info()
    tab.list_sites(page_size=5, page_number=2)
    info, sites = transport.requests
    assert info.url == f'{API}/serverinfo'
    assert info.headers['X-Tableau-Auth'] == 'tok-fake'
    assert sites.url == f'{API}/sites'
    assert sites.params == {'pageSize': 5, 'pageNumber': 2}
    pinned_transport = MockTransport()
    pinned_transport.enqueue(json_response({}))
    pinned = TableauToolSet(
        server_url=SERVER,
        site_id='s',
        auth_token='t',
        api_version='3.19',
        transport=pinned_transport,
    )
    pinned.get_job('job-1')
    assert pinned_transport.requests[0].url == f'{SERVER}/api/3.19/sites/s/jobs/job-1'
    assert tab.client is tab.client


# MARK: - Listings


def test_project_listing_and_container_shapes() -> None:
    tab, transport = _tab()
    transport.enqueue(
        json_response(
            {
                'projects': {
                    'project': [
                        {
                            'id': 'p1',
                            'name': 'Default',
                            'description': None,
                            'contentPermissions': 'ManagedByOwner',
                        },
                        'junk',
                        {},
                    ]
                },
                'pagination': {'pageNumber': '1'},
            }
        )
    )
    transport.enqueue(json_response({'projects': {'project': {'name': 'not-a-list'}}}))
    transport.enqueue(json_response({'projects': 'not-a-dict'}))
    transport.enqueue(json_response({}))
    result = tab.list_projects(page_size=10, page_number=3, include_ids=True)
    odd = tab.list_projects()
    string_container = tab.list_projects()
    empty = tab.list_projects()
    assert transport.requests[0].url == f'{SITE}/projects'
    assert transport.requests[0].params == {'pageSize': 10, 'pageNumber': 3}
    assert result['projects'][0] == {
        'project_ref': 'project_1',
        'name': 'Default',
        'description': '',
        'content_permissions': 'ManagedByOwner',
        'project_id': 'p1',
    }
    assert result['projects'][1]['project_ref'] == 'project_3'
    assert result['pagination'] == {'pageNumber': '1'}
    assert odd == {'projects': {'project': {'name': 'not-a-list'}}}
    assert string_container == {'projects': [], 'pagination': None}
    assert empty == {'projects': [], 'pagination': None}


def test_workbook_and_datasource_listings() -> None:
    tab, transport = _tab()
    transport.enqueue(
        json_response(
            {
                'workbooks': {
                    'workbook': [
                        {
                            'id': 'w1',
                            'name': 'Sales',
                            'owner': {'name': 'ann'},
                            'project': {'name': 'Default'},
                            'updatedAt': 't',
                        },
                        'junk',
                        {'owner': 'bad'},
                    ]
                }
            }
        )
    )
    transport.enqueue(json_response({'workbooks': {'workbook': 'bad'}}))
    transport.enqueue(
        json_response(
            {
                'datasources': {
                    'datasource': [
                        {
                            'id': 'd1',
                            'name': 'Orders',
                            'type': 'sqlserver',
                            'owner': {'name': 'ann'},
                        },
                        'junk',
                        {},
                    ]
                },
                'pagination': {'totalAvailable': '3'},
            }
        )
    )
    transport.enqueue(json_response({'datasources': {'datasource': 'bad'}}))
    workbooks = tab.list_workbooks(filter='name:eq:Sales', sort='name:asc', include_ids=True)
    raw_workbooks = tab.list_workbooks()
    datasources = tab.list_datasources(page_size=5, page_number=2, include_ids=True)
    raw_datasources = tab.list_datasources()
    first = transport.requests[0]
    assert first.url == f'{SITE}/workbooks'
    assert first.params == {
        'pageSize': 25,
        'pageNumber': 1,
        'filter': 'name:eq:Sales',
        'sort': 'name:asc',
    }
    assert transport.requests[1].params == {'pageSize': 25, 'pageNumber': 1}
    assert workbooks['workbooks'][0] == {
        'workbook_ref': 'workbook_1',
        'name': 'Sales',
        'description': '',
        'owner_name': 'ann',
        'project_name': 'Default',
        'updated_at': 't',
        'workbook_id': 'w1',
    }
    assert workbooks['workbooks'][1]['owner_name'] == ''
    assert workbooks['workbooks'][1]['workbook_ref'] == 'workbook_3'
    assert raw_workbooks == {'workbooks': {'workbook': 'bad'}}
    assert transport.requests[2].url == f'{SITE}/datasources'
    assert transport.requests[2].params == {'pageSize': 5, 'pageNumber': 2}
    assert datasources['datasources'][0]['datasource_id'] == 'd1'
    assert datasources['datasources'][0]['owner_name'] == 'ann'
    assert datasources['datasources'][1]['datasource_ref'] == 'datasource_3'
    assert datasources['pagination'] == {'totalAvailable': '3'}
    assert raw_datasources == {'datasources': {'datasource': 'bad'}}


def test_views_for_workbook_and_view_export() -> None:
    tab, transport = _tab()
    transport.enqueue(
        json_response(
            {
                'views': {
                    'view': [
                        {'id': 'v1', 'name': 'Overview', 'contentUrl': 'Sales/Overview'},
                        'junk',
                        {},
                    ]
                }
            }
        )
    )
    transport.enqueue(json_response({'views': {'view': 'bad'}}))
    for _ in range(6):
        transport.enqueue(
            HttpResponse(status=200, headers={}, body=b'a,b\n1,2\n', url='https://example.test/')
        )
    ids = tab.list_views_for_workbook('w1', include_ids=True)
    raw = tab.list_views_for_workbook('w1')
    assert transport.requests[0].url == f'{SITE}/workbooks/w1/views'
    assert ids['views'][0] == {
        'view_ref': 'view_1',
        'name': 'Overview',
        'content_url': 'Sales/Overview',
        'view_url_name': '',
        'view_id': 'v1',
    }
    assert ids['views'][1]['view_ref'] == 'view_3'
    assert raw == {'views': {'view': 'bad'}}
    results = [
        tab.query_view_data('v1'),
        tab.query_view_data('v1', format='data', max_age=5),
        tab.query_view_data('v1', format='excel'),
        tab.query_view_data('v1', format='image'),
        tab.query_view_data('v1', format='pdf'),
    ]
    paths = [r.url.removeprefix(f'{SITE}/views/v1/') for r in transport.requests[2:7]]
    assert paths == ['data', 'data', 'crosstab/excel', 'image', 'pdf']
    assert transport.requests[2].params == {}
    assert transport.requests[3].params == {'maxAge': 5}
    assert results[0] == {'status': 200, 'format': 'csv', 'body': 'a,b\n1,2\n'}
    assert results[2]['format'] == 'excel'
    with pytest.raises(ValueError, match='invalid format'):
        tab.query_view_data('v1', format='html')
    with pytest.raises(ValueError, match='view_id is required'):
        tab.query_view_data('')
    with pytest.raises(ValueError, match='workbook_id is required'):
        tab.list_views_for_workbook('')


# MARK: - Workbooks, refreshes, jobs


def test_workbook_actions() -> None:
    tab, transport = _tab()
    for _ in range(5):
        transport.enqueue(json_response({}))
    transport.enqueue(json_response({}, status=204))
    tab.get_workbook('w1')
    tab.refresh_workbook('w1')
    tab.refresh_datasource('d1')
    tab.get_job('job-1')
    deleted = tab.delete_workbook('w2')
    get, refresh, ds_refresh, job, delete = transport.requests[:5]
    assert get.url == f'{SITE}/workbooks/w1'
    assert (refresh.method, refresh.url, refresh.json_body) == (
        'POST',
        f'{SITE}/workbooks/w1/refresh',
        {},
    )
    assert ds_refresh.url == f'{SITE}/datasources/d1/refresh'
    assert job.url == f'{SITE}/jobs/job-1'
    assert (delete.method, delete.url) == ('DELETE', f'{SITE}/workbooks/w2')
    assert deleted == {'workbook_id': 'w2', 'deleted': True, 'status': 200}
    for call in (tab.get_workbook, tab.refresh_workbook, tab.refresh_datasource, tab.get_job):
        with pytest.raises(ValueError, match='is required'):
            call('')


def test_workbook_id_resolution_for_deletion() -> None:
    tab, transport = _tab()
    for _ in range(4):
        transport.enqueue(json_response({}, status=204))
    tab.delete_workbook({'workbook_id': 'a', 'id': 'ignored'})
    tab.delete_workbook({'id': 'b'})
    tab.delete_workbook([{'id': 'c'}])
    tab.delete_workbook(('d',))
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['a', 'b', 'c', 'd']
    bad_ids: list[Any] = [{}, {'id': ''}, [], [{}], 5, None]
    for bad in bad_ids:
        with pytest.raises(ValueError, match='could not resolve workbook_id'):
            tab.delete_workbook(bad)
    with pytest.raises(ValueError, match='workbook_id is required'):
        tab.delete_workbook('')
    assert len(transport.requests) == 4


def test_ids_are_hidden_by_default_in_summaries() -> None:
    tab, transport = _tab()
    transport.enqueue(json_response({'projects': {'project': [{'id': 'p1', 'name': 'P'}]}}))
    transport.enqueue(json_response({'views': {'view': [{'id': 'v1', 'name': 'V'}]}}))
    transport.enqueue(json_response({'datasources': {'datasource': [{'id': 'd1', 'name': 'D'}]}}))
    assert 'project_id' not in tab.list_projects()['projects'][0]
    assert 'view_id' not in tab.list_views_for_workbook('w1')['views'][0]
    assert 'datasource_id' not in tab.list_datasources()['datasources'][0]

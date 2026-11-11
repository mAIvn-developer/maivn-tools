# pyright: strict
"""Characterization of the Sigma tools: paging, summaries, export and embed bodies."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.sigma import SigmaToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://aws-api.sigmacomputing.com'


def _sigma() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return SigmaToolSet(access_token='sigma-fake', transport=transport), transport


# MARK: - Construction


def test_constructor_bearer_auth_and_base_url() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        SigmaToolSet(access_token='')
    sigma, transport = _sigma()
    transport.enqueue(json_response({'entries': []}))
    sigma.list_schedules()
    assert transport.requests[0].url == f'{BASE}/v2/schedules'
    assert transport.requests[0].headers['Authorization'] == 'Bearer sigma-fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    SigmaToolSet(
        access_token='t', base_url='https://sigma.example.test/', transport=custom_transport
    ).list_schedules()
    assert custom_transport.requests[0].url == 'https://sigma.example.test/v2/schedules'
    assert sigma.client is sigma.client


# MARK: - Table-driven listings

_LISTINGS: list[tuple[str, str, str, str, str, str]] = [
    ('list_workbooks', '/v2/workbooks', 'workbooks', 'workbook', 'workbook_id', 'workbookId'),
    ('list_datasets', '/v2/datasets', 'datasets', 'dataset', 'dataset_id', 'datasetId'),
    ('list_members', '/v2/members', 'members', 'member', 'member_id', 'memberId'),
]


@pytest.mark.parametrize(('tool', 'path', 'key', 'ref', 'id_key', 'id_field'), _LISTINGS)
def test_listing_tools(  # noqa: PLR0913
    tool: str, path: str, key: str, ref: str, id_key: str, id_field: str
) -> None:
    sigma, transport = _sigma()
    call = getattr(sigma, tool)
    body = {
        'entries': [
            {
                id_field: 'x1',
                'name': 'One',
                'ownerEmail': 'o@example.test',
                'email': 'm@example.test',
            },
            'junk',
            {'id': 'x3', 'createdByEmail': 'c@example.test'},
        ],
        'nextPage': 'tok',
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'detail': 'no entries'}))
    result = call(page='p1', limit=5, include_ids=True)
    plain = call()
    odd = call()
    first, second, _ = transport.requests
    assert first.url == f'{BASE}{path}'
    assert first.params == {'limit': 5, 'page': 'p1'}
    assert second.params == {'limit': 25}
    rows = result[key]
    assert len(rows) == 2
    assert rows[0][f'{ref}_ref'] == f'{ref}_1'
    assert rows[1][f'{ref}_ref'] == f'{ref}_2'
    assert rows[0][id_key] == 'x1'
    assert rows[1][id_key] == 'x3'
    assert id_key not in plain[key][0]
    assert result['nextPage'] == 'tok'
    assert odd == {'detail': 'no entries'}


def test_summary_field_fallbacks() -> None:
    sigma, transport = _sigma()
    transport.enqueue(
        json_response({'entries': [{'createdByEmail': 'c@example.test', 'description': None}]})
    )
    transport.enqueue(json_response({'entries': [{'createdByEmail': 'c@example.test'}]}))
    transport.enqueue(
        json_response(
            {
                'entries': [
                    {
                        'firstName': 'Ann',
                        'lastName': 'Lee',
                        'memberType': 'admin',
                        'isArchived': True,
                    },
                    {'displayName': 'Display', 'type': 'viewer'},
                ]
            }
        )
    )
    workbook = sigma.list_workbooks()['workbooks'][0]
    dataset = sigma.list_datasets()['datasets'][0]
    members = sigma.list_members()['members']
    assert workbook['owner_email'] == 'c@example.test'
    assert workbook['description'] == ''
    assert dataset['owner_email'] == 'c@example.test'
    assert members[0]['name'] == 'Ann Lee'
    assert members[0]['member_type'] == 'admin'
    assert members[0]['is_archived'] is True
    assert members[1]['name'] == 'Display'
    assert members[1]['member_type'] == 'viewer'


# MARK: - Lookups, export, schedules, embeds


def test_lookups_and_schedules() -> None:
    sigma, transport = _sigma()
    for _ in range(4):
        transport.enqueue(json_response({'ok': True}))
    sigma.get_workbook('wb1')
    sigma.get_dataset('ds1')
    sigma.list_schedules(page='p1', limit=5)
    sigma.list_schedules()
    workbook, dataset, paged, plain = transport.requests
    assert workbook.url == f'{BASE}/v2/workbooks/wb1'
    assert dataset.url == f'{BASE}/v2/datasets/ds1'
    assert paged.params == {'limit': 5, 'page': 'p1'}
    assert plain.params == {'limit': 25}
    with pytest.raises(ValueError, match='workbook_id is required'):
        sigma.get_workbook('')
    with pytest.raises(ValueError, match='dataset_id is required'):
        sigma.get_dataset('')


def test_export_bodies_and_validation() -> None:
    sigma, transport = _sigma()
    transport.enqueue(json_response({'queryId': 'q1'}))
    transport.enqueue(json_response({'queryId': 'q2'}))
    sigma.export_workbook(workbook_id='wb1', format='csv')
    sigma.export_workbook(
        workbook_id='wb1',
        format='xlsx',
        element_id='el1',
        parameters={'region': 'EU'},
        row_limit=100,
        offset=10,
        export_as='report',
    )
    minimal, full = transport.requests
    assert minimal.url == f'{BASE}/v2/workbooks/wb1/export'
    assert minimal.json_body == {'format': 'csv'}
    assert full.json_body == {
        'format': 'xlsx',
        'elementId': 'el1',
        'parameters': {'region': 'EU'},
        'rowLimit': 100,
        'offset': 10,
        'exportAs': 'report',
    }
    for fmt in ('json', 'jsonl', 'pdf', 'png'):
        transport.enqueue(json_response({}))
        sigma.export_workbook(workbook_id='wb1', format=fmt)
        assert transport.requests[-1].json_body == {'format': fmt}
    with pytest.raises(ValueError, match='format must be csv/json/jsonl/pdf/png/xlsx'):
        sigma.export_workbook(workbook_id='wb1', format='docx')
    with pytest.raises(ValueError, match='workbook_id and format are required'):
        sigma.export_workbook(workbook_id='', format='csv')


def test_embed_bodies_and_validation() -> None:
    sigma, transport = _sigma()
    transport.enqueue(json_response({'embedUrl': 'u'}))
    transport.enqueue(json_response({'embedUrl': 'u'}))
    sigma.create_embed(workbook_id='wb1')
    sigma.create_embed(workbook_id='wb1', embed_type='public', source_type='page', source_id='p1')
    transport.enqueue(json_response({'embedUrl': 'u'}))
    sigma.create_embed(workbook_id='wb1', source_type='element', source_id='e1')
    plain, full, element = transport.requests
    assert element.json_body == {'embedType': 'secure', 'sourceType': 'element', 'sourceId': 'e1'}
    assert plain.url == f'{BASE}/v2/workbooks/wb1/embeds'
    assert plain.json_body == {'embedType': 'secure', 'sourceType': 'workbook'}
    assert full.json_body == {'embedType': 'public', 'sourceType': 'page', 'sourceId': 'p1'}
    with pytest.raises(ValueError, match='source_type must be workbook/page/element'):
        sigma.create_embed(workbook_id='wb1', source_type='dashboard')
    with pytest.raises(ValueError, match='workbook_id is required'):
        sigma.create_embed(workbook_id='')

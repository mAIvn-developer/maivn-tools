# pyright: strict
"""Characterization tests for the Cloudflare connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.cloudflare import CloudflareToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://cf.example.test/client/v4'


def _cf(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return CloudflareToolSet(
        api_token='cf-secret', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='api_token is required'):
        CloudflareToolSet(api_token='')
    tool, transport = _cf({'success': True})
    tool.verify_token()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/user/tokens/verify'
    assert request.headers['Authorization'] == 'Bearer cf-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    CloudflareToolSet(api_token='t', transport=default).verify_token()
    assert default.requests[0].url == 'https://api.cloudflare.com/client/v4/user/tokens/verify'


def test_zone_listing_params_summary_and_raw() -> None:
    zone = {'id': 'z1', 'name': 'example.test', 'status': 'active', 'plan': {'name': 'Pro'}}
    bare = {'id': 'z2', 'plan': 'odd'}
    tool, transport = _cf(
        {'result': [zone, 'junk', bare], 'result_info': {'page': 2}},
        {'result': [zone]},
        {'raw': True},
        {'result': None},
    )
    result = tool.list_zones(
        name='example.test', status='active', page=2, per_page=10, include_ids=True
    )
    assert transport.requests[0].url == f'{_BASE}/zones'
    assert transport.requests[0].params == {
        'page': 2,
        'per_page': 10,
        'name': 'example.test',
        'status': 'active',
    }
    assert result['result_info'] == {'page': 2}
    assert result['zones'][0] == {
        'zone_ref': 'zone_1',
        'name': 'example.test',
        'status': 'active',
        'plan': 'Pro',
        'zone_id': 'z1',
    }
    assert result['zones'][1] == {
        'zone_ref': 'zone_3',
        'name': '',
        'status': '',
        'plan': '',
        'zone_id': 'z2',
    }
    plain = tool.list_zones()
    assert transport.requests[1].params == {'page': 1, 'per_page': 25}
    assert 'zone_id' not in plain['zones'][0]
    assert plain['result_info'] == {}
    assert tool.list_zones(include_metadata=False, per_page=50) == {'raw': True}
    assert transport.requests[2].params['per_page'] == 50
    assert tool.list_zones()['zones'] == []


def test_summary_mode_caps_page_size_while_raw_mode_does_not() -> None:
    tool, transport = _cf({'result': []}, {'result': []}, {}, {})
    tool.list_zones(per_page=50)
    tool.list_dns_records('z1', per_page=100)
    tool.list_zones(per_page=50, include_metadata=False)
    tool.list_dns_records('z1', per_page=100, include_metadata=False)
    assert [r.params['per_page'] for r in transport.requests] == [25, 25, 50, 100]


def test_listing_per_page_validation() -> None:
    tool, transport = _cf({'result': []}, {'result': []})
    for bad in (0, 51):
        with pytest.raises(ValueError, match='per_page must be between 1 and 50'):
            tool.list_zones(per_page=bad)
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            tool.list_dns_records('z1', per_page=bad)
    tool.list_zones(per_page=1)
    tool.list_dns_records('z1', per_page=1)
    assert [r.params['per_page'] for r in transport.requests] == [1, 1]


def test_dns_record_listing() -> None:
    record = {
        'id': 'r1',
        'type': 'A',
        'name': 'www',
        'content': '203.0.113.9',
        'ttl': 300,
        'proxied': True,
    }
    tool, transport = _cf(
        {'result': [record, 'junk', {'id': 'r2'}], 'result_info': {'total_count': 2}},
        {'result': [record]},
        {'raw': 1},
        {},
    )
    result = tool.list_dns_records(
        {'zone_id': 'z1'},
        type='A',
        name='www',
        content='203.0.113.9',
        page=3,
        per_page=5,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/zones/z1/dns_records'
    assert request.params == {
        'page': 3,
        'per_page': 5,
        'type': 'A',
        'name': 'www',
        'content': '203.0.113.9',
    }
    assert result['records'][0] == {
        'record_ref': 'record_1',
        'type': 'A',
        'name': 'www',
        'content': '203.0.113.9',
        'ttl': 300,
        'proxied': True,
        'record_id': 'r1',
    }
    assert result['records'][1] == {
        'record_ref': 'record_3',
        'type': '',
        'name': '',
        'content': '',
        'ttl': 0,
        'proxied': False,
        'record_id': 'r2',
    }
    assert result['result_info'] == {'total_count': 2}
    plain = tool.list_dns_records('z1')
    assert 'record_id' not in plain['records'][0]
    assert transport.requests[1].params == {'page': 1, 'per_page': 25}
    assert tool.list_dns_records('z1', include_metadata=False) == {'raw': 1}
    assert tool.list_dns_records('z1') == {'records': [], 'result_info': {}}


# (method, kwargs, http method, path, json body)
_CASES: list[tuple[str, dict[str, Any], str, str, Any]] = [
    ('get_zone', {'zone_id': 'z1'}, 'GET', '/zones/z1', None),
    ('get_zone', {'zone_id': {'zone_id': 'z2'}}, 'GET', '/zones/z2', None),
    ('get_zone', {'zone_id': {'id': 'z3'}}, 'GET', '/zones/z3', None),
    ('get_zone', {'zone_id': {'zone_id': 'wins', 'id': 'loses'}}, 'GET', '/zones/wins', None),
    ('get_zone', {'zone_id': [{'id': 'z4'}, 'ignored']}, 'GET', '/zones/z4', None),
    (
        'create_dns_record',
        {'zone_id': 'z1', 'type': 'A', 'name': 'www', 'content': '203.0.113.9'},
        'POST',
        '/zones/z1/dns_records',
        {'type': 'A', 'name': 'www', 'content': '203.0.113.9', 'ttl': 1, 'proxied': False},
    ),
    (
        'create_dns_record',
        {
            'zone_id': 'z1',
            'type': 'MX',
            'name': 'mail',
            'content': 'mx.example.test',
            'ttl': 300,
            'proxied': True,
            'priority': 10,
        },
        'POST',
        '/zones/z1/dns_records',
        {
            'type': 'MX',
            'name': 'mail',
            'content': 'mx.example.test',
            'ttl': 300,
            'proxied': True,
            'priority': 10,
        },
    ),
    (
        'update_dns_record',
        {'zone_id': 'z1', 'record_id': {'id': 'r1'}, 'content': '203.0.113.10'},
        'PATCH',
        '/zones/z1/dns_records/r1',
        {'content': '203.0.113.10'},
    ),
    (
        'update_dns_record',
        {
            'zone_id': 'z1',
            'record_id': 'r1',
            'type': 'A',
            'name': 'x',
            'content': 'c',
            'ttl': 60,
            'proxied': False,
        },
        'PATCH',
        '/zones/z1/dns_records/r1',
        {'type': 'A', 'name': 'x', 'content': 'c', 'ttl': 60, 'proxied': False},
    ),
    (
        'delete_dns_record',
        {'zone_id': 'z1', 'record_id': 'r1'},
        'DELETE',
        '/zones/z1/dns_records/r1',
        None,
    ),
    (
        'purge_cache',
        {'zone_id': 'z1', 'purge_everything': True},
        'POST',
        '/zones/z1/purge_cache',
        {'purge_everything': True},
    ),
    (
        'purge_cache',
        {'zone_id': 'z1', 'files': ['https://example.test/a.css']},
        'POST',
        '/zones/z1/purge_cache',
        {'files': ['https://example.test/a.css']},
    ),
    (
        'purge_cache',
        {'zone_id': 'z1', 'tags': ['t'], 'hosts': ['h.example.test']},
        'POST',
        '/zones/z1/purge_cache',
        {'tags': ['t'], 'hosts': ['h.example.test']},
    ),
    (
        'create_r2_bucket',
        {'account_id': 'acc1', 'name': 'assets'},
        'POST',
        '/accounts/acc1/r2/buckets',
        {'name': 'assets'},
    ),
    (
        'create_r2_bucket',
        {'account_id': 'acc1', 'name': 'assets', 'location_hint': 'weur'},
        'POST',
        '/accounts/acc1/r2/buckets',
        {'name': 'assets', 'locationHint': 'weur'},
    ),
]


@pytest.mark.parametrize(('method', 'kwargs', 'verb', 'path', 'body'), _CASES)
def test_request_shapes(
    method: str, kwargs: dict[str, Any], verb: str, path: str, body: Any
) -> None:
    tool, transport = _cf({'success': True})
    assert getattr(tool, method)(**kwargs) == {'success': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        {},
        body,
    )


_VALIDATION: list[tuple[str, dict[str, Any], str]] = [
    ('get_zone', {'zone_id': ''}, 'zone_id is required'),
    ('get_zone', {'zone_id': None}, 'zone_id must be a non-empty string'),
    ('get_zone', {'zone_id': {'x': 1}}, 'zone_id must be a non-empty string'),
    ('get_zone', {'zone_id': []}, 'zone_id must be a non-empty string'),
    ('list_dns_records', {'zone_id': ''}, 'zone_id is required'),
    (
        'create_dns_record',
        {'zone_id': 'z', 'type': '', 'name': 'n', 'content': 'c'},
        'type, name, and content are required',
    ),
    (
        'create_dns_record',
        {'zone_id': 'z', 'type': 'A', 'name': '', 'content': 'c'},
        'are required',
    ),
    (
        'create_dns_record',
        {'zone_id': 'z', 'type': 'A', 'name': 'n', 'content': ''},
        'are required',
    ),
    ('update_dns_record', {'zone_id': 'z', 'record_id': 'r'}, 'at least one update field'),
    ('update_dns_record', {'zone_id': 'z', 'record_id': ''}, 'record_id is required'),
    (
        'delete_dns_record',
        {'zone_id': 'z', 'record_id': {'x': 1}},
        'record_id must be a non-empty string',
    ),
    ('purge_cache', {'zone_id': 'z'}, 'Provide purge_everything=True, files, tags, or hosts'),
    (
        'purge_cache',
        {'zone_id': 'z', 'files': [], 'tags': [], 'hosts': []},
        'Provide purge_everything',
    ),
    ('list_workers', {'account_id': ''}, 'account_id is required'),
    ('list_r2_buckets', {'account_id': ''}, 'account_id is required'),
    ('create_r2_bucket', {'account_id': '', 'name': 'n'}, 'account_id and name are required'),
    ('create_r2_bucket', {'account_id': 'a', 'name': ''}, 'account_id and name are required'),
]


@pytest.mark.parametrize(('method', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _cf()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(**kwargs)
    assert transport.requests == []


def test_list_workers_summary_cap_and_raw() -> None:
    workers = [
        {'id': f'w{i}', 'created_on': 'c', 'modified_on': 'm', 'etag': 'e'} for i in range(30)
    ]
    tool, transport = _cf(
        {'result': workers}, {'result': workers[:2]}, {'raw': 1}, {'result': None}
    )
    result = tool.list_workers('acc1', include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/accounts/acc1/workers/scripts'
    assert len(result['workers']) == 25
    assert result['workers'][0] == {
        'worker_ref': 'worker_1',
        'name': 'w0',
        'created_on': 'c',
        'modified_on': 'm',
        'etag': 'e',
        'script_id': 'w0',
    }
    plain = tool.list_workers('acc1')
    assert 'script_id' not in plain['workers'][0]
    assert tool.list_workers('acc1', include_metadata=False) == {'raw': 1}
    assert tool.list_workers('acc1') == {'workers': []}


def test_list_workers_skips_non_dict_entries() -> None:
    tool, _ = _cf({'result': ['junk', {'id': 'w1'}]})
    assert [w['worker_ref'] for w in tool.list_workers('acc1')['workers']] == ['worker_2']


def test_list_r2_buckets_shapes() -> None:
    bucket = {'name': 'assets', 'creation_date': 'd', 'location': 'WEUR'}
    tool, transport = _cf(
        {'result': {'buckets': [bucket, 'junk', {}]}},
        {'result': [bucket]},
        {'result': 'oops'},
        {'result': {}},
        {'raw': 1},
        {'result': {'buckets': [bucket] * 30}},
    )
    first = tool.list_r2_buckets('acc1')
    assert transport.requests[0].url == f'{_BASE}/accounts/acc1/r2/buckets'
    assert first['buckets'] == [
        {'bucket_ref': 'bucket_1', 'name': 'assets', 'creation_date': 'd', 'location': 'WEUR'},
        {'bucket_ref': 'bucket_3', 'name': '', 'creation_date': '', 'location': ''},
    ]
    assert tool.list_r2_buckets('acc1')['buckets'][0]['name'] == 'assets'
    assert tool.list_r2_buckets('acc1') == {'buckets': []}
    assert tool.list_r2_buckets('acc1') == {'buckets': []}
    assert tool.list_r2_buckets('acc1', include_metadata=False) == {'raw': 1}
    assert len(tool.list_r2_buckets('acc1')['buckets']) == 25

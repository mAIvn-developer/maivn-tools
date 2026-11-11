# pyright: strict, reportPrivateUsage=false
"""Characterization of the Stitch tools: region hosts, int id coercion, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.stitch import StitchToolSet
from maivn_tools.connectors.stitch.connector import _coerce_int_id
from maivn_tools.testing import MockTransport, json_response


def _st(region: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    kwargs: dict[str, Any] = {} if region is None else {'region': region}
    return StitchToolSet(access_token='st-fake', transport=transport, **kwargs), transport


NA = 'https://api.stitchdata.com/v4'


# MARK: - Helpers and construction


def test_int_id_coercion_shapes() -> None:
    assert _coerce_int_id(5, 'id') == 5
    assert _coerce_int_id('7', 'id') == 7
    assert _coerce_int_id({'source_id': 3, 'id': 4}, 'source_id', 'id') == 3
    assert _coerce_int_id({'source_id': 'x', 'id': '4'}, 'source_id', 'id') == 4
    assert _coerce_int_id({'source_id': 'x', 'id': 9}, 'source_id', 'id') == 9
    assert _coerce_int_id({'wrapper': {'id': 8}}, 'source_id', 'id') == 8
    assert _coerce_int_id({'junk': 'x', 'wrapper': [{'id': 6}]}, 'id') == 6
    assert _coerce_int_id([{'x': 1}, '2'], 'id') == 2
    assert _coerce_int_id(({'id': 1},), 'id') == 1
    with pytest.raises(ValueError, match="could not coerce 'abc' to int"):
        _coerce_int_id('abc', 'id')
    bad_values: list[Any] = [{}, {'id': 'x'}, {'a': {'b': 1}}, [], [{}], None, 1.5]
    for bad in bad_values:
        with pytest.raises(ValueError, match='could not extract an int ID'):
            _coerce_int_id(bad, 'id')


def test_constructor_regions_and_bearer_auth() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        StitchToolSet(access_token='')
    with pytest.raises(ValueError, match='region must be na or eu'):
        StitchToolSet(access_token='t', region='apac')
    na, na_transport = _st()
    eu, eu_transport = _st('eu')
    na_transport.enqueue(json_response([]))
    eu_transport.enqueue(json_response([]))
    na.list_sources()
    eu.list_sources()
    assert na_transport.requests[0].url == f'{NA}/sources'
    assert na_transport.requests[0].headers['Authorization'] == 'Bearer st-fake'
    assert eu_transport.requests[0].url == 'https://api.eu-central-1.stitchdata.com/v4/sources'
    assert na.client is na.client


# MARK: - Sources


def test_source_listing_shapes() -> None:
    st, transport = _st()
    sources: list[Any] = [
        {
            'id': 11,
            'display_name': 'Postgres',
            'type': 'platform.postgres',
            'schedule': {'frequency_in_minutes': 30},
            'paused_at': None,
            'current_status': {'status': 'ok'},
        },
        'junk',
        {
            'name': 'Plain',
            'frequency_in_minutes': 60,
            'paused_at': 'yesterday',
            'current_status': 'bad',
        },
    ]
    transport.enqueue(json_response(sources))
    transport.enqueue(json_response({'data': sources}))
    transport.enqueue(json_response({'data': None}))
    transport.enqueue(json_response(sources))
    from_list = st.list_sources(include_ids=True)
    from_data = st.list_sources()
    empty = st.list_sources()
    raw = st.list_sources(raw=True)
    assert from_list['sources'][0] == {
        'source_ref': 'source_1',
        'name': 'Postgres',
        'type': 'platform.postgres',
        'schedule': 30,
        'paused': False,
        'last_run_status': 'ok',
        'source_id': 11,
    }
    plain = from_list['sources'][1]
    assert plain['source_ref'] == 'source_3'
    assert plain['name'] == 'Plain'
    assert plain['schedule'] == 60
    assert plain['paused'] is True
    assert plain['last_run_status'] == ''
    assert 'source_id' not in from_data['sources'][0]
    assert len(from_data['sources']) == 2
    assert empty == {'sources': []}
    assert raw == sources


def test_source_requests() -> None:
    st, transport = _st()
    for _ in range(8):
        transport.enqueue(json_response({}))
    st.get_source('11')
    st.create_source(type='platform.postgres', display_name='PG')
    st.create_source(type='platform.postgres', display_name='PG', properties={'host': 'db'})
    st.update_source({'source_id': 11}, display_name='Renamed')
    st.update_source(11, properties={'port': 5432})
    st.delete_source([{'id': 11}])
    st.list_streams(11)
    st.trigger_extraction(11)
    requests = transport.requests
    assert requests[0].url == f'{NA}/sources/11'
    assert requests[1].json_body == {'type': 'platform.postgres', 'display_name': 'PG'}
    assert requests[2].json_body['properties'] == {'host': 'db'}
    assert (requests[3].method, requests[3].url, requests[3].json_body) == (
        'PUT',
        f'{NA}/sources/11',
        {'display_name': 'Renamed'},
    )
    assert requests[4].json_body == {'properties': {'port': 5432}}
    assert (requests[5].method, requests[5].url) == ('DELETE', f'{NA}/sources/11')
    assert requests[6].url == f'{NA}/sources/11/streams'
    assert (requests[7].method, requests[7].url) == ('POST', f'{NA}/sources/11/sync')


def test_source_id_and_argument_validation() -> None:
    st, transport = _st()
    for call in (
        st.get_source,
        st.delete_source,
        st.list_streams,
        st.trigger_extraction,
        st.get_replication_summary,
    ):
        with pytest.raises(ValueError, match='source_id is required'):
            call(0)
    with pytest.raises(ValueError, match='source_id is required'):
        st.update_source(0, display_name='x')
    with pytest.raises(ValueError, match='at least one update field is required'):
        st.update_source(11)
    with pytest.raises(ValueError, match='type and display_name are required'):
        st.create_source(type='', display_name='x')
    assert transport.requests == []


def test_streams_destination_and_replication() -> None:
    st, transport = _st()
    for _ in range(3):
        transport.enqueue(json_response({}))
    st.update_stream(
        source_id={'id': 11},
        tap_stream_id='public-users',
        metadata=[{'breadcrumb': [], 'metadata': {'selected': True}}],
    )
    st.get_destination()
    st.get_replication_summary(11)
    stream, destination, replication = transport.requests
    assert (stream.method, stream.url) == ('PUT', f'{NA}/sources/11/streams/metadata')
    assert stream.json_body == {
        'streams': [
            {
                'tap_stream_id': 'public-users',
                'metadata': [{'breadcrumb': [], 'metadata': {'selected': True}}],
            }
        ]
    }
    assert destination.url == f'{NA}/destinations'
    assert replication.url == f'{NA}/sources/11/last-connection-check'
    with pytest.raises(ValueError, match='source_id, tap_stream_id, and metadata are required'):
        st.update_stream(source_id=0, tap_stream_id='s', metadata=[{'a': 1}])
    with pytest.raises(ValueError, match='source_id, tap_stream_id, and metadata are required'):
        st.update_stream(source_id=11, tap_stream_id='', metadata=[{'a': 1}])
    with pytest.raises(ValueError, match='source_id, tap_stream_id, and metadata are required'):
        st.update_stream(source_id=11, tap_stream_id='s', metadata=[])

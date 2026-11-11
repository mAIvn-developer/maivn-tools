# pyright: strict
"""Characterization tests for the Amplitude connector (U06 child B)."""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs

import pytest

from maivn_tools.connectors.amplitude import AmplitudeToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

US = 'https://amplitude.com'
US_INGEST = 'https://api2.amplitude.com'


def _amp(*bodies: Any, **kwargs: Any) -> tuple[AmplitudeToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    options: dict[str, Any] = {'api_key': 'ak-fake', 'secret_key': 'sk-fake'}
    options.update(kwargs)
    return AmplitudeToolSet(transport=transport, **options), transport


# MARK: - Construction


def test_rest_calls_use_basic_auth_and_the_region_host() -> None:
    amp, transport = _amp({'cohorts': []})
    amp.list_cohorts()
    request = transport.requests[0]
    assert request.url == f'{US}/api/3/cohorts'
    expected = base64.b64encode(b'ak-fake:sk-fake').decode()
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert amp.client.auth is not None
    assert amp.ingest_client.auth is not None
    eu, eu_transport = _amp({'cohorts': []}, {'code': 200}, region='EU')
    eu.list_cohorts()
    eu.upload_events([{'event_type': 'x', 'user_id': 'u'}])
    assert eu_transport.requests[0].url == 'https://analytics.eu.amplitude.com/api/3/cohorts'
    assert eu_transport.requests[1].url == 'https://api.eu.amplitude.com/2/httpapi'


def test_constructor_validation() -> None:
    with pytest.raises(ValueError, match='api_key and secret_key are required'):
        AmplitudeToolSet(api_key='', secret_key='s')
    with pytest.raises(ValueError, match='api_key and secret_key are required'):
        AmplitudeToolSet(api_key='a', secret_key='')
    with pytest.raises(ValueError, match='region must be US or EU'):
        AmplitudeToolSet(api_key='a', secret_key='s', region='APAC')


# MARK: - Ingestion


def test_upload_events_authenticates_in_the_body_not_the_header() -> None:
    amp, transport = _amp({'code': 200}, {'code': 200})
    events = [{'event_type': 'signup', 'user_id': 'u1'}]
    amp.upload_events(events, options={'min_id_length': 1})
    amp.upload_events(events)
    with_options, bare = transport.requests
    assert (with_options.method, with_options.url) == ('POST', f'{US_INGEST}/2/httpapi')
    assert with_options.json_body == {
        'api_key': 'ak-fake',
        'events': events,
        'options': {'min_id_length': 1},
    }
    assert 'Authorization' not in with_options.headers
    assert 'options' not in bare.json_body
    with pytest.raises(ValueError, match='events must be non-empty'):
        amp.upload_events([])


def test_identify_posts_a_form_encoded_body() -> None:
    amp, transport = _amp({'ok': True})
    amp.identify([{'user_id': 'u1', 'user_properties': {'plan': 'pro & more'}}])
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{US_INGEST}/identify')
    assert request.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    assert 'Authorization' not in request.headers
    form = parse_qs((request.data or b'').decode())
    assert form['api_key'] == ['ak-fake']
    assert json.loads(form['identification'][0]) == [
        {'user_id': 'u1', 'user_properties': {'plan': 'pro & more'}}
    ]
    assert request.params == {}
    with pytest.raises(ValueError, match='identifications must be non-empty'):
        amp.identify([])


# MARK: - Analysis


def test_event_segmentation_params() -> None:
    amp, transport = _amp({'data': {}}, {'data': {}})
    amp.event_segmentation(
        event={'event_type': 'signup'},
        start='20260101',
        end='20260131',
        interval=7,
        segment_definitions=[{'prop': 'gp:plan', 'op': 'is', 'values': ['pro']}],
        group_by=[{'type': 'event', 'value': 'country'}],
    )
    amp.event_segmentation(event={'event_type': 'signup'}, start='20260101', end='20260131')
    full, bare = transport.requests
    assert full.url == f'{US}/api/2/events/segmentation'
    assert json.loads(full.params['e']) == {'event_type': 'signup'}
    assert (full.params['start'], full.params['end'], full.params['i']) == (
        '20260101',
        '20260131',
        7,
    )
    assert json.loads(full.params['s']) == [{'prop': 'gp:plan', 'op': 'is', 'values': ['pro']}]
    assert json.loads(full.params['g']) == [{'type': 'event', 'value': 'country'}]
    assert set(bare.params) == {'e', 'start', 'end', 'i'}
    assert bare.params['i'] == 1
    with pytest.raises(ValueError, match='event, start, and end are required'):
        amp.event_segmentation(event={}, start='a', end='b')


def test_funnel_analysis_params() -> None:
    amp, transport = _amp({'data': []}, {'data': []})
    events = [{'event_type': 'a'}, {'event_type': 'b'}]
    amp.funnel_analysis(
        events=events, start='20260101', end='20260131', conversion_window=3600, mode='unordered'
    )
    amp.funnel_analysis(events=events, start='20260101', end='20260131')
    full, bare = transport.requests
    assert full.url == f'{US}/api/2/funnels'
    assert [json.loads(e) for e in full.params['e']] == events
    assert full.params['mode'] == 'unordered'
    assert full.params['cs'] == 3600
    assert bare.params['mode'] == 'ordered'
    assert 'cs' not in bare.params
    with pytest.raises(ValueError, match='mode must be ordered/unordered/sequential'):
        amp.funnel_analysis(events=events, start='a', end='b', mode='random')
    with pytest.raises(ValueError, match='events, start, and end are required'):
        amp.funnel_analysis(events=[], start='a', end='b')


def test_retention_analysis_params() -> None:
    amp, transport = _amp({'data': {}}, {'data': {}})
    amp.retention_analysis(
        starting_event={'event_type': 'signup'},
        returning_event={'event_type': 'open'},
        start='20260101',
        end='20260131',
        retention_type='rolling',
        interval=7,
    )
    amp.retention_analysis(
        starting_event={'event_type': 'a'}, returning_event={'event_type': 'b'}, start='s', end='e'
    )
    full, bare = transport.requests
    assert full.url == f'{US}/api/2/retention'
    assert json.loads(full.params['se']) == {'event_type': 'signup'}
    assert json.loads(full.params['re']) == {'event_type': 'open'}
    assert (full.params['rm'], full.params['i']) == ('rolling', 7)
    assert (bare.params['rm'], bare.params['i']) == ('n-day', 1)
    with pytest.raises(ValueError, match='retention_type must be bracket/rolling/n-day'):
        amp.retention_analysis(
            starting_event={}, returning_event={}, start='s', end='e', retention_type='daily'
        )
    with pytest.raises(ValueError, match='start and end are required'):
        amp.retention_analysis(starting_event={}, returning_event={}, start='', end='e')


# MARK: - Users, cohorts, export


def test_user_activity_and_search() -> None:
    amp, transport = _amp(
        {'events': []},
        {
            'type': 'match_user_or_device_id',
            'matches': [
                {'user_id': 'u1', 'amplitude_id': 7, 'device_id': 'd1', 'last_seen': 't'},
                'junk',
                {'user_id': 'u3', 'last_used': 'lu'},
            ],
        },
        {'matches': 'bad', 'type': 'x'},
        {'matches': [{'user_id': 'u1', 'amplitude_id': 7}]},
    )
    amp.get_user_activity('7', offset=10, limit=5)
    result = amp.get_user_search('ann', include_ids=True)
    activity, search = transport.requests[:2]
    assert activity.url == f'{US}/api/2/useractivity'
    assert activity.params == {'user': '7', 'offset': 10, 'limit': 5}
    assert search.url == f'{US}/api/2/usersearch'
    assert search.params == {'user': 'ann'}
    assert result['type'] == 'match_user_or_device_id'
    assert result['users'][0] == {
        'user_ref': 'user_1',
        'user_id': 'u1',
        'last_seen': 't',
        'amplitude_id': 7,
        'device_id': 'd1',
    }
    assert result['users'][1]['user_ref'] == 'user_3'
    assert result['users'][1]['last_seen'] == 'lu'
    assert amp.get_user_search('ann') == {'matches': 'bad', 'type': 'x'}
    plain = amp.get_user_search('ann')
    assert 'amplitude_id' not in plain['users'][0]
    with pytest.raises(ValueError, match='user_id is required'):
        amp.get_user_activity('')
    with pytest.raises(ValueError, match='search is required'):
        amp.get_user_search('')


def test_cohorts() -> None:
    amp, transport = _amp(
        {
            'cohorts': [
                {
                    'id': 'c1',
                    'name': 'Power users',
                    'description': 'd',
                    'size': 10,
                    'owner': 'o',
                    'last_mod': 1,
                },
                'junk',
                {'id': 'c3', 'lastMod': 2},
            ]
        },
        {'cohorts': [{'id': 'c1'}, {'id': 'c2'}, {'id': 'c3'}]},
        {'cohorts': [{'id': 'c1'}]},
        {'cohorts': 'bad', 'x': 1},
        {'cohort': {}},
        {'cohort': {}},
    )
    result = amp.list_cohorts(limit=25, include_ids=True)
    assert transport.requests[0].url == f'{US}/api/3/cohorts'
    assert result['totalAvailable'] == 3
    assert result['cohorts'][0] == {
        'cohort_ref': 'cohort_1',
        'name': 'Power users',
        'description': 'd',
        'size': 10,
        'owner': 'o',
        'last_modified': 1,
        'cohort_id': 'c1',
    }
    assert result['cohorts'][1]['cohort_ref'] == 'cohort_3'
    assert result['cohorts'][1]['last_modified'] == 2
    limited = amp.list_cohorts(limit=2)
    assert [c['cohort_ref'] for c in limited['cohorts']] == ['cohort_1', 'cohort_2']
    assert limited['totalAvailable'] == 3
    assert 'cohort_id' not in limited['cohorts'][0]
    unlimited = amp.list_cohorts(limit=0)
    assert len(unlimited['cohorts']) == 1
    assert amp.list_cohorts() == {'cohorts': 'bad', 'x': 1}
    amp.get_cohort('c1', props=True)
    amp.get_cohort('c1')
    assert transport.requests[4].url == f'{US}/api/5/cohorts/request/c1'
    assert transport.requests[4].params == {'props': '1'}
    assert transport.requests[5].params == {'props': '0'}
    with pytest.raises(ValueError, match='cohort_id is required'):
        amp.get_cohort('')


def test_export_raw_events_reports_status_only() -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=200, headers={}, body=b'PK\x03\x04zip-bytes', url='u'))
    amp = AmplitudeToolSet(api_key='a', secret_key='s', transport=transport)
    assert amp.export_raw_events(start='20260101T00', end='20260101T23') == {'status': 200}
    request = transport.requests[0]
    assert request.url == f'{US}/api/2/export'
    assert request.params == {'start': '20260101T00', 'end': '20260101T23'}
    with pytest.raises(ValueError, match='start and end are required'):
        amp.export_raw_events(start='', end='e')

# pyright: strict
"""Characterization tests for the Mixpanel connector (ingestion, query and export hosts)."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from maivn_tools.connectors.mixpanel import MixpanelToolSet
from maivn_tools.testing import MockTransport, json_response, text_response


def _mx(*bodies: Any, region: str = 'US') -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = MixpanelToolSet(
        project_token='proj-token',
        service_account_user='sa-user',
        service_account_secret='sa-secret',
        project_id=1234,
        region=region,
        transport=transport,
    )
    return tool, transport


def _build(**overrides: Any) -> MixpanelToolSet:
    kwargs: dict[str, Any] = {
        'project_token': 't',
        'service_account_user': 'u',
        'service_account_secret': 's',
        'project_id': 1,
    }
    kwargs.update(overrides)
    return MixpanelToolSet(**kwargs)


def test_constructor_validation() -> None:
    bad: list[dict[str, Any]] = [
        {'project_token': ''},
        {'service_account_user': ''},
        {'service_account_secret': ''},
        {'project_id': 0},
    ]
    for overrides in bad:
        with pytest.raises(ValueError, match='are required'):
            _build(**overrides)
    with pytest.raises(ValueError, match='region must be US or EU'):
        _build(region='AP')


@pytest.mark.parametrize(
    ('region', 'ingest', 'query', 'export'),
    [
        ('US', 'api.mixpanel.com', 'mixpanel.com', 'data.mixpanel.com'),
        ('EU', 'api-eu.mixpanel.com', 'eu.mixpanel.com', 'data-eu.mixpanel.com'),
    ],
)
def test_regional_hosts_and_basic_auth(region: str, ingest: str, query: str, export: str) -> None:
    tool, transport = _mx({}, {}, {}, region=region)
    tool.engage([{'$distinct_id': 'u1'}])
    tool.segmentation(event='signup', from_date='2026-01-01', to_date='2026-01-31')
    transport.enqueue(text_response('{"event":"x"}\n'))
    tool.export_events(from_date='2026-01-01', to_date='2026-01-02')
    hosts = [r.url.split('/')[2] for r in transport.requests]
    assert hosts == [ingest, query, export]
    for request in transport.requests:
        token = request.headers['Authorization'].removeprefix('Basic ')
        assert base64.b64decode(token).decode() == 'sa-user:sa-secret'
    assert transport.requests[0].headers['Accept'] == 'text/plain'
    assert transport.requests[1].headers['Accept'] == 'application/json'
    assert transport.requests[2].headers['Accept'] == 'application/x-ndjson'
    assert tool.client is tool.client


def test_track_encodes_event_with_project_token() -> None:
    tool, transport = _mx({'status': 1}, {'status': 1})
    assert tool.track(event='signup', properties={'plan': 'pro'}) == {'status': 1}
    tool.track(event='signup', properties={'plan': 'pro'}, distinct_id='u1')
    first, second = transport.requests
    assert (first.method, first.url) == ('POST', 'https://api.mixpanel.com/track')
    assert first.params['verbose'] == '1'
    assert json.loads(base64.b64decode(first.params['data'])) == {
        'event': 'signup',
        'properties': {'plan': 'pro', 'token': 'proj-token'},
    }
    assert json.loads(base64.b64decode(second.params['data']))['properties'] == {
        'plan': 'pro',
        'token': 'proj-token',
        'distinct_id': 'u1',
    }


def test_caller_cannot_override_the_project_token() -> None:
    tool, transport = _mx({})
    tool.track(event='e', properties={'token': 'attacker-token', 'k': 'v'})
    properties = json.loads(base64.b64decode(transport.requests[0].params['data']))['properties']
    assert properties['token'] == 'proj-token'
    assert properties['k'] == 'v'


def test_ingestion_requests() -> None:
    tool, transport = _mx({}, {}, {}, {}, {})
    events = [{'event': 'e', 'properties': {'time': 1, 'distinct_id': 'u', '$insert_id': 'i'}}]
    tool.import_events(events)
    tool.import_events(events, strict=0)
    tool.engage([{'$distinct_id': 'u1', '$set': {'a': 1}}])
    tool.group_update([{'$group_key': 'company', '$group_id': 'c1', '$set': {}}])
    got = [
        (r.method, r.url.removeprefix('https://api.mixpanel.com'), r.params)
        for r in transport.requests[:4]
    ]
    assert got == [
        ('POST', '/import', {'project_id': 1234, 'strict': 1}),
        ('POST', '/import', {'project_id': 1234, 'strict': 0}),
        ('POST', '/engage', {'verbose': '1'}),
        ('POST', '/groups', {'verbose': '1'}),
    ]
    assert transport.requests[0].json_body == events
    assert transport.requests[2].json_body == [{'$distinct_id': 'u1', '$set': {'a': 1}}]


def test_query_requests() -> None:
    tool, transport = _mx(*[{'data': {}}] * 6)
    tool.events_query(event=['signup', 'login'])
    tool.events_query(event=['signup'], type='unique', unit='week', interval=4)
    tool.segmentation(event='signup', from_date='2026-01-01', to_date='2026-01-31')
    tool.segmentation(
        event='signup',
        from_date='2026-01-01',
        to_date='2026-01-31',
        on='properties["plan"]',
        unit='month',
        type='unique',
    )
    tool.funnels(funnel_id=9, from_date='2026-01-01', to_date='2026-01-31')
    tool.retention(from_date='2026-01-01', to_date='2026-01-31')
    base = 'https://mixpanel.com/api/2.0'
    got = [(r.url.removeprefix(base), r.params) for r in transport.requests]
    assert got == [
        (
            '/events',
            {
                'project_id': 1234,
                'event': '["signup", "login"]',
                'type': 'general',
                'unit': 'day',
                'interval': 7,
            },
        ),
        (
            '/events',
            {
                'project_id': 1234,
                'event': '["signup"]',
                'type': 'unique',
                'unit': 'week',
                'interval': 4,
            },
        ),
        (
            '/segmentation',
            {
                'project_id': 1234,
                'event': 'signup',
                'from_date': '2026-01-01',
                'to_date': '2026-01-31',
                'unit': 'day',
                'type': 'general',
            },
        ),
        (
            '/segmentation',
            {
                'project_id': 1234,
                'event': 'signup',
                'from_date': '2026-01-01',
                'to_date': '2026-01-31',
                'unit': 'month',
                'type': 'unique',
                'on': 'properties["plan"]',
            },
        ),
        (
            '/funnels',
            {
                'project_id': 1234,
                'funnel_id': 9,
                'from_date': '2026-01-01',
                'to_date': '2026-01-31',
                'unit': 'day',
            },
        ),
        (
            '/retention',
            {
                'project_id': 1234,
                'from_date': '2026-01-01',
                'to_date': '2026-01-31',
                'retention_type': 'birth',
                'unit': 'day',
            },
        ),
    ]


def test_retention_optional_events() -> None:
    tool, transport = _mx({})
    tool.retention(
        from_date='2026-01-01',
        to_date='2026-01-31',
        retention_type='compounded',
        born_event='signup',
        event='login',
        unit='week',
    )
    assert transport.requests[0].params == {
        'project_id': 1234,
        'from_date': '2026-01-01',
        'to_date': '2026-01-31',
        'retention_type': 'compounded',
        'unit': 'week',
        'born_event': 'signup',
        'event': 'login',
    }


def test_export_events_returns_raw_ndjson() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('{"event":"a"}\n{"event":"b"}\n'))
    transport.enqueue(text_response('', status=200))
    tool = MixpanelToolSet(
        project_token='t',
        service_account_user='u',
        service_account_secret='s',
        project_id=7,
        transport=transport,
    )
    result = tool.export_events(
        from_date='2026-01-01', to_date='2026-01-02', event=['a', 'b'], where='properties["x"]>1'
    )
    assert result == {'status': 200, 'ndjson': '{"event":"a"}\n{"event":"b"}\n'}
    request = transport.requests[0]
    assert request.url == 'https://data.mixpanel.com/api/2.0/export'
    assert request.params == {
        'project_id': 7,
        'from_date': '2026-01-01',
        'to_date': '2026-01-02',
        'event': '["a", "b"]',
        'where': 'properties["x"]>1',
    }
    tool.export_events(from_date='2026-01-01', to_date='2026-01-02')
    assert transport.requests[1].params == {
        'project_id': 7,
        'from_date': '2026-01-01',
        'to_date': '2026-01-02',
    }


def test_query_jql_posts_a_form_body_with_the_script_parameter() -> None:
    tool, transport = _mx({'result': []})
    tool.query_jql(script='function main() { return Events({}); }')
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', 'https://mixpanel.com/api/2.0/jql')
    assert request.params == {'project_id': 1234}
    assert request.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    assert request.data is not None
    assert request.data.startswith(b'script=')


def test_validation_errors() -> None:
    tool, transport = _mx()
    calls = [
        (lambda: tool.track(event='', properties={'a': 1}), 'event and properties are required'),
        (lambda: tool.track(event='e', properties={}), 'event and properties are required'),
        (lambda: tool.import_events([]), 'events must be non-empty'),
        (lambda: tool.engage([]), 'payload must be non-empty'),
        (lambda: tool.group_update([]), 'payload must be non-empty'),
        (lambda: tool.events_query(event=[]), 'event must be non-empty'),
        (lambda: tool.segmentation(event='', from_date='a', to_date='b'), 'are required'),
        (lambda: tool.segmentation(event='e', from_date='', to_date='b'), 'are required'),
        (lambda: tool.segmentation(event='e', from_date='a', to_date=''), 'are required'),
        (lambda: tool.funnels(funnel_id=0, from_date='a', to_date='b'), 'are required'),
        (lambda: tool.funnels(funnel_id=1, from_date='', to_date='b'), 'are required'),
        (lambda: tool.retention(from_date='', to_date='b'), 'from_date and to_date are required'),
        (lambda: tool.retention(from_date='a', to_date=''), 'from_date and to_date are required'),
        (
            lambda: tool.export_events(from_date='', to_date='b'),
            'from_date and to_date are required',
        ),
        (lambda: tool.query_jql(script=''), 'script is required'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []

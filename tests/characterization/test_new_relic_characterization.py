# pyright: strict
"""Characterization tests for the New Relic connector (NerdGraph, REST v2 and ingest APIs)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.new_relic import NewRelicToolSet
from maivn_tools.testing import MockTransport, json_response, text_response


def _nr(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    kwargs.setdefault('api_key', 'NRAK-SECRET')
    return NewRelicToolSet(transport=transport, **kwargs), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_validation_and_headers() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        NewRelicToolSet(api_key='')
    with pytest.raises(ValueError, match='region must be US or EU'):
        NewRelicToolSet(api_key='k', region='AP')
    tool, transport = _nr({'data': {}})
    tool.nerdgraph_query('{ actor { user { name } } }')
    request = transport.requests[0]
    assert request.url == 'https://api.newrelic.com/graphql'
    assert request.headers['API-Key'] == 'NRAK-SECRET'
    assert tool.client is tool.client


@pytest.mark.parametrize(
    ('region', 'graph', 'logs', 'metrics'),
    [
        (
            'US',
            'https://api.newrelic.com',
            'https://log-api.newrelic.com',
            'https://metric-api.newrelic.com',
        ),
        (
            'EU',
            'https://api.eu.newrelic.com',
            'https://log-api.eu.newrelic.com',
            'https://metric-api.eu.newrelic.com',
        ),
    ],
)
def test_regional_hosts_and_credentials_do_not_cross(
    region: str, graph: str, logs: str, metrics: str
) -> None:
    tool, transport = _nr({}, {}, {}, region=region, ingest_license_key='INGEST-SECRET')
    tool.nerdgraph_query('{ x }')
    tool.submit_logs([{'message': 'hi'}])
    tool.submit_metrics([{'name': 'm', 'type': 'gauge', 'value': 1}])
    graph_req, log_req, metric_req = transport.requests
    assert graph_req.url == f'{graph}/graphql'
    assert graph_req.headers['API-Key'] == 'NRAK-SECRET'
    assert log_req.url == f'{logs}/log/v1'
    assert metric_req.url == f'{metrics}/metric/v1'
    assert log_req.headers['Api-Key'] == 'INGEST-SECRET'
    assert metric_req.headers['Api-Key'] == 'INGEST-SECRET'
    assert 'NRAK-SECRET' not in str(log_req.headers) + str(metric_req.headers)
    assert 'INGEST-SECRET' not in str(graph_req.headers)


def test_nerdgraph_query_bodies() -> None:
    tool, transport = _nr({'data': 1}, {'data': 2})
    assert tool.nerdgraph_query('{ a }') == {'data': 1}
    tool.nerdgraph_query('query($id:Int){ b }', variables={'id': 3})
    assert transport.requests[0].json_body == {'query': '{ a }'}
    assert transport.requests[1].json_body == {
        'query': 'query($id:Int){ b }',
        'variables': {'id': 3},
    }
    with pytest.raises(ValueError, match='query is required'):
        tool.nerdgraph_query('')


def test_nrql_query_parameterizes_the_query_text() -> None:
    tool, transport = _nr({'data': {}}, {'data': {}}, account_id=42)
    hostile = "SELECT count(*) FROM Transaction'); mutation { deleteAll }"
    tool.nrql_query(hostile)
    tool.nrql_query('SELECT 1', account_id=7)
    first, second = transport.requests
    assert first.url == 'https://api.newrelic.com/graphql'
    assert first.json_body['variables'] == {'account': 42, 'nrql': hostile}
    assert hostile not in first.json_body['query']
    assert 'nrql(query:$nrql)' in first.json_body['query']
    assert second.json_body['variables'] == {'account': 7, 'nrql': 'SELECT 1'}


def test_nrql_query_validation() -> None:
    tool, transport = _nr()
    with pytest.raises(ValueError, match='nrql is required'):
        tool.nrql_query('')
    with pytest.raises(ValueError, match='account_id is required'):
        tool.nrql_query('SELECT 1')
    with pytest.raises(ValueError, match='account_id is required'):
        tool.nrql_query('SELECT 1', account_id=0)
    assert transport.requests == []


def test_ingest_requires_license_key_and_payloads() -> None:
    without_key, transport = _nr()
    for call in (
        lambda: without_key.submit_logs([{'message': 'x'}]),
        lambda: without_key.submit_metrics([{'name': 'm'}]),
    ):
        with pytest.raises(ValueError, match='ingest_license_key must be set in the constructor'):
            call()
    tool, transport2 = _nr(ingest_license_key='k')
    with pytest.raises(ValueError, match='logs must be non-empty'):
        tool.submit_logs([])
    with pytest.raises(ValueError, match='series must be non-empty'):
        tool.submit_metrics([])
    assert transport.requests == []
    assert transport2.requests == []


def test_ingest_request_bodies_and_non_json_responses() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'requestId': 'r1'}))
    transport.enqueue(text_response('', status=202))
    transport.enqueue(json_response({'requestId': 'r2'}))
    transport.enqueue(text_response('accepted', status=202))
    tool = NewRelicToolSet(api_key='k', ingest_license_key='ik', transport=transport)
    logs = [{'message': 'hello', 'attributes': {'service': 'api'}}]
    series = [{'name': 'queue.depth', 'type': 'gauge', 'value': 3}]
    assert tool.submit_logs(logs) == {'requestId': 'r1'}
    assert tool.submit_logs(logs) == {'status': 202}
    assert tool.submit_metrics(series) == {'requestId': 'r2'}
    assert tool.submit_metrics(series) == {'status': 202}
    assert transport.requests[0].json_body == logs
    assert transport.requests[2].json_body == [{'metrics': series}]


def test_alert_policies_and_applications() -> None:
    policy = {'id': 7, 'name': 'Prod', 'incident_preference': 'PER_POLICY', 'created_at': 't'}
    app = {
        'id': 9,
        'name': 'api',
        'language': 'python',
        'health_status': 'green',
        'reporting': True,
    }
    many = [{'id': i, 'name': f'n{i}'} for i in range(30)]
    tool, transport = _nr(
        {'policies': [policy, 'junk', {}]},
        {'policies': [policy]},
        {'raw': True},
        {'policies': many},
        {'policies': None},
        {'applications': [app, 'junk', {}]},
        {'applications': [app]},
        {'raw': 2},
        {'applications': many},
        {},
    )
    alerts = tool.list_alert_policies(include_ids=True)
    assert transport.requests[0].url == 'https://api.newrelic.com/v2/alerts_policies.json'
    assert alerts['alerts'][0] == {
        'alert_ref': 'alert_1',
        'name': 'Prod',
        'incident_preference': 'PER_POLICY',
        'created_at': 't',
        'policy_id': 7,
    }
    assert alerts['alerts'][1]['name'] == ''
    assert 'policy_id' not in tool.list_alert_policies()['alerts'][0]
    assert tool.list_alert_policies(include_metadata=False) == {'raw': True}
    assert len(tool.list_alert_policies()['alerts']) == 25
    assert tool.list_alert_policies() == {'alerts': []}
    apps = tool.list_applications(include_ids=True)
    assert transport.requests[5].url == 'https://api.newrelic.com/v2/applications.json'
    assert apps['applications'][0] == {
        'app_ref': 'app_1',
        'name': 'api',
        'language': 'python',
        'health_status': 'green',
        'reporting': True,
        'application_id': 9,
    }
    assert apps['applications'][1]['reporting'] is False
    assert 'application_id' not in tool.list_applications()['applications'][0]
    assert tool.list_applications(include_metadata=False) == {'raw': 2}
    assert len(tool.list_applications()['applications']) == 25
    assert tool.list_applications() == {'applications': []}


def test_create_alert_policy() -> None:
    tool, transport = _nr({'policy': {}}, {'policy': {}})
    tool.create_alert_policy(name='Prod')
    tool.create_alert_policy(name='Prod', incident_preference='PER_CONDITION')
    assert transport.requests[0].url == 'https://api.newrelic.com/v2/alerts_policies.json'
    assert transport.requests[0].json_body == {
        'policy': {'name': 'Prod', 'incident_preference': 'PER_POLICY'}
    }
    assert transport.requests[1].json_body['policy']['incident_preference'] == 'PER_CONDITION'
    with pytest.raises(ValueError, match='name is required'):
        tool.create_alert_policy(name='')
    with pytest.raises(ValueError, match='invalid incident_preference'):
        tool.create_alert_policy(name='x', incident_preference='PER_NOTHING')
    for preference in ('PER_POLICY', 'PER_CONDITION', 'PER_CONDITION_AND_TARGET'):
        t2, _ = _nr({})
        t2.create_alert_policy(name='x', incident_preference=preference)


def test_delete_alert_policy_id_resolution() -> None:
    tool, transport = _nr(*[{}] * 7)
    tool.delete_alert_policy(7)
    tool.delete_alert_policy('8')
    tool.delete_alert_policy({'policy_id': 9, 'id': 99})
    tool.delete_alert_policy({'id': '10'})
    tool.delete_alert_policy([{'id': 11}, 'ignored'])
    tool.delete_alert_policy({'policy_id': True, 'id': 12})
    tool.delete_alert_policy({'policy_id': 'x', 'id': 13})
    assert [(r.method, r.url.rsplit('/', 1)[1]) for r in transport.requests] == [
        ('DELETE', f'{n}.json') for n in (7, 8, 9, 10, 11, 12, 13)
    ]
    for bad in _vals(None, 0, '0', 'abc', '', {}, {'id': 0}, {'id': '0'}, [], 1.5):
        with pytest.raises(ValueError, match='policy_id'):
            tool.delete_alert_policy(bad)
    with pytest.raises(ValueError, match='policy_id must be a non-zero int'):
        tool.delete_alert_policy(True)  # noqa: FBT003
    assert len(transport.requests) == 7

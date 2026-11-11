# pyright: strict
"""Characterization of the CloudWatch Logs tools: X-Amz-Target routing, coercion, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.aws_cloudwatch_logs import AmazonCloudWatchLogsToolSet
from maivn_tools.testing import MockTransport, json_response

HOST = 'https://logs.us-east-1.amazonaws.com/'


def _logs(region: str | None = None, session_token: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    kwargs: dict[str, Any] = {} if region is None else {'region': region}
    return (
        AmazonCloudWatchLogsToolSet(
            access_key='AKIAFAKEFAKEFAKE0000',
            secret_key='secret-fake-key',
            session_token=session_token,
            transport=transport,
            **kwargs,
        ),
        transport,
    )


# MARK: - Construction and signing


def test_constructor_signing_and_regional_host() -> None:
    with pytest.raises(ValueError, match='access_key and secret_key are required'):
        AmazonCloudWatchLogsToolSet(access_key='', secret_key='s')
    logs, transport = _logs(session_token='session-fake')
    transport.enqueue(json_response({'logGroups': []}))
    logs.describe_log_groups()
    request = transport.requests[0]
    assert request.url == HOST
    assert request.method == 'POST'
    assert request.headers['X-Amz-Target'] == 'Logs_20140328.DescribeLogGroups'
    assert request.headers['Content-Type'] == 'application/x-amz-json-1.1'
    assert request.headers['Authorization'].startswith('AWS4-HMAC-SHA256 Credential=AKIAFAKE')
    assert '/us-east-1/logs/aws4_request' in request.headers['Authorization']
    assert request.headers['x-amz-security-token'] == 'session-fake'
    assert 'secret-fake-key' not in str(request.headers)
    eu, eu_transport = _logs(region='eu-west-2')
    eu_transport.enqueue(json_response({'logGroups': []}))
    eu.describe_log_groups()
    assert eu_transport.requests[0].url == 'https://logs.eu-west-2.amazonaws.com/'
    assert '/eu-west-2/logs/aws4_request' in eu_transport.requests[0].headers['Authorization']
    assert logs.client is logs.client


# MARK: - Group name coercion


def test_group_name_shapes() -> None:
    logs, transport = _logs()
    for _ in range(6):
        transport.enqueue(json_response({}))
    logs.delete_log_group(log_group_name='/aws/lambda/fn')
    logs.delete_log_group(log_group_name={'logGroupName': '/a', 'name': 'ignored'})
    logs.delete_log_group(log_group_name={'log_group_name': '/b'})
    logs.delete_log_group(log_group_name={'name': '/c'})
    logs.delete_log_group(log_group_name={'arn': 'arn:aws:logs:us-east-1:1:log-group:/d'})
    logs.delete_log_group(log_group_name=[{'name': '/e'}])
    assert [r.json_body['logGroupName'] for r in transport.requests] == [
        '/aws/lambda/fn',
        '/a',
        '/b',
        '/c',
        'arn:aws:logs:us-east-1:1:log-group:/d',
        '/e',
    ]
    assert transport.requests[0].headers['X-Amz-Target'] == 'Logs_20140328.DeleteLogGroup'
    bad_names: list[Any] = ['', {}, {'name': ''}, [], 5, None]
    for bad in bad_names:
        with pytest.raises(ValueError, match='log_group_name'):
            logs.delete_log_group(log_group_name=bad)
    assert len(transport.requests) == 6


# MARK: - Listing


def test_log_group_listing() -> None:
    logs, transport = _logs()
    body = {
        'logGroups': [
            {
                'logGroupName': '/aws/lambda/fn',
                'retentionInDays': 14,
                'storedBytes': 1024,
                'metricFilterCount': 2,
            },
            'junk',
            {},
        ],
        'nextToken': 'tok',
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({}))
    result = logs.describe_log_groups(log_group_name_prefix='/aws', limit=10, next_token='n0')
    raw = logs.describe_log_groups(include_metadata=False)
    empty = logs.describe_log_groups()
    first, second, _ = transport.requests
    assert first.json_body == {'limit': 10, 'logGroupNamePrefix': '/aws', 'nextToken': 'n0'}
    assert second.json_body == {'limit': 25}
    assert raw == body
    assert result['log_groups'][0] == {
        'log_group_ref': 'log_group_1',
        'name': '/aws/lambda/fn',
        'retention_in_days': 14,
        'stored_bytes': 1024,
        'creation_time': 0,
        'metric_filter_count': 2,
    }
    assert result['log_groups'][1]['log_group_ref'] == 'log_group_3'
    assert result['next_token'] == 'tok'
    assert empty == {'log_groups': [], 'next_token': ''}
    for bad in (0, 51):
        with pytest.raises(ValueError, match='limit must be between 1 and 50'):
            logs.describe_log_groups(limit=bad)


def test_log_stream_listing() -> None:
    logs, transport = _logs()
    body = {
        'logStreams': [
            {
                'logStreamName': 's1',
                'firstEventTimestamp': 1,
                'lastEventTimestamp': 2,
                'storedBytes': 3,
            },
            'junk',
            {},
        ],
        'nextToken': 'tok',
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    result = logs.describe_log_streams(
        log_group_name='/g',
        log_stream_name_prefix='s',
        order_by='LastEventTime',
        descending=False,
        limit=10,
        next_token='n0',
    )
    raw = logs.describe_log_streams(log_group_name={'name': '/g'}, include_metadata=False)
    first, second = transport.requests
    assert first.headers['X-Amz-Target'] == 'Logs_20140328.DescribeLogStreams'
    assert first.json_body == {
        'logGroupName': '/g',
        'orderBy': 'LastEventTime',
        'descending': False,
        'limit': 10,
        'logStreamNamePrefix': 's',
        'nextToken': 'n0',
    }
    assert second.json_body == {
        'logGroupName': '/g',
        'orderBy': 'LogStreamName',
        'descending': True,
        'limit': 25,
    }
    assert raw == body
    assert result['log_streams'][0] == {
        'log_stream_ref': 'log_stream_1',
        'name': 's1',
        'first_event_timestamp': 1,
        'last_event_timestamp': 2,
        'stored_bytes': 3,
    }
    assert result['log_streams'][1]['log_stream_ref'] == 'log_stream_3'
    with pytest.raises(ValueError, match='order_by must be LogStreamName or LastEventTime'):
        logs.describe_log_streams(log_group_name='/g', order_by='Name')
    for bad in (0, 51):
        with pytest.raises(ValueError, match='limit must be between 1 and 50'):
            logs.describe_log_streams(log_group_name='/g', limit=bad)


# MARK: - Events, retention, queries


def test_group_mutations_and_events() -> None:
    logs, transport = _logs()
    for _ in range(9):
        transport.enqueue(json_response({}))
    logs.create_log_group(log_group_name='/g')
    logs.create_log_group(log_group_name='/g2', tags={'env': 'prod'}, kms_key_id='key-1')
    logs.put_retention_policy(log_group_name='/g', retention_in_days=30)
    logs.get_log_events(log_group_name='/g', log_stream_name='s')
    logs.get_log_events(
        log_group_name='/g',
        log_stream_name='s',
        start_time=1,
        end_time=2,
        next_token='n',
        limit=5,
        start_from_head=False,
    )
    logs.filter_log_events(log_group_name='/g')
    logs.filter_log_events(
        log_group_name='/g',
        filter_pattern='ERROR',
        start_time=1,
        end_time=2,
        next_token='n',
        limit=7,
    )
    logs.put_log_events(
        log_group_name='/g', log_stream_name='s', log_events=[{'timestamp': 1, 'message': 'hi'}]
    )
    logs.put_log_events(
        log_group_name='/g',
        log_stream_name='s',
        log_events=[{'timestamp': 1, 'message': 'hi'}],
        sequence_token='seq',
    )
    bodies = [r.json_body for r in transport.requests]
    assert bodies[0] == {'logGroupName': '/g'}
    assert bodies[1] == {'logGroupName': '/g2', 'tags': {'env': 'prod'}, 'kmsKeyId': 'key-1'}
    assert bodies[2] == {'logGroupName': '/g', 'retentionInDays': 30}
    assert bodies[3] == {
        'logGroupName': '/g',
        'logStreamName': 's',
        'limit': 100,
        'startFromHead': True,
    }
    assert bodies[4] == {
        'logGroupName': '/g',
        'logStreamName': 's',
        'limit': 5,
        'startFromHead': False,
        'startTime': 1,
        'endTime': 2,
        'nextToken': 'n',
    }
    assert bodies[5] == {'logGroupName': '/g', 'limit': 100}
    assert bodies[6] == {
        'logGroupName': '/g',
        'limit': 7,
        'filterPattern': 'ERROR',
        'startTime': 1,
        'endTime': 2,
        'nextToken': 'n',
    }
    assert 'sequenceToken' not in bodies[7]
    assert bodies[8]['sequenceToken'] == 'seq'
    targets = [r.headers['X-Amz-Target'].split('.')[-1] for r in transport.requests]
    assert targets == [
        'CreateLogGroup',
        'CreateLogGroup',
        'PutRetentionPolicy',
        'GetLogEvents',
        'GetLogEvents',
        'FilterLogEvents',
        'FilterLogEvents',
        'PutLogEvents',
        'PutLogEvents',
    ]
    with pytest.raises(ValueError, match='log_group_name is required'):
        logs.create_log_group(log_group_name='')
    with pytest.raises(ValueError, match='retention_in_days is required'):
        logs.put_retention_policy(log_group_name='/g', retention_in_days=0)
    with pytest.raises(ValueError, match='log_stream_name is required'):
        logs.get_log_events(log_group_name='/g', log_stream_name='')
    with pytest.raises(ValueError, match='log_stream_name and log_events are required'):
        logs.put_log_events(log_group_name='/g', log_stream_name='s', log_events=[])


def test_queries() -> None:
    logs, transport = _logs()
    for _ in range(3):
        transport.enqueue(json_response({'queryId': 'q1'}))
    logs.start_query(query_string='fields @message', start_time=1, end_time=2, log_group_name='/g')
    logs.start_query(
        query_string='fields @message',
        start_time=1,
        end_time=2,
        log_group_names=['/g', '/h'],
        limit=50,
    )
    logs.get_query_results(query_id='q1')
    single, multiple, results = transport.requests
    assert single.json_body == {
        'queryString': 'fields @message',
        'startTime': 1,
        'endTime': 2,
        'logGroupName': '/g',
    }
    assert multiple.json_body['logGroupNames'] == ['/g', '/h']
    assert multiple.json_body['limit'] == 50
    assert results.headers['X-Amz-Target'] == 'Logs_20140328.GetQueryResults'
    assert results.json_body == {'queryId': 'q1'}
    with pytest.raises(ValueError, match='log_group_names or log_group_name is required'):
        logs.start_query(query_string='q', start_time=1, end_time=2)
    with pytest.raises(ValueError, match='query_string, start_time, and end_time are required'):
        logs.start_query(query_string='', start_time=1, end_time=2, log_group_name='/g')
    with pytest.raises(ValueError, match='query_id is required'):
        logs.get_query_results(query_id='')

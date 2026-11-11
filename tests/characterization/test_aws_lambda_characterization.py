# pyright: strict
"""Characterization tests for the AWS Lambda connector (U06 child B)."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from maivn_tools.connectors.aws_lambda import AmazonLambdaToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://lambda.eu-west-1.amazonaws.com'


def _lambda(*responses: Any) -> tuple[AmazonLambdaToolSet, MockTransport]:
    transport = MockTransport()
    for response in responses:
        transport.enqueue(
            response if isinstance(response, HttpResponse) else json_response(response)
        )
    return (
        AmazonLambdaToolSet(
            access_key='AKIAEXAMPLE',
            secret_key='secret-fake',
            region='eu-west-1',
            transport=transport,
        ),
        transport,
    )


def test_requests_are_sigv4_signed_for_the_lambda_service() -> None:
    fn, transport = _lambda({'Functions': []})
    fn.list_functions()
    request = transport.requests[0]
    assert request.url == f'{BASE}/2015-03-31/functions/'
    authorization = request.headers['Authorization']
    assert authorization.startswith('AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/')
    assert '/eu-west-1/lambda/aws4_request' in authorization
    assert 'secret-fake' not in authorization
    assert 'x-amz-security-token' not in request.headers
    assert fn.client.auth is not None


def test_session_token_and_default_region() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'Functions': []}))
    AmazonLambdaToolSet(
        access_key='a', secret_key='s', session_token='sess-fake', transport=transport
    ).list_functions()
    request = transport.requests[0]
    assert request.url == 'https://lambda.us-east-1.amazonaws.com/2015-03-31/functions/'
    assert request.headers['x-amz-security-token'] == 'sess-fake'


def test_constructor_validation() -> None:
    with pytest.raises(ValueError, match='access_key and secret_key are required'):
        AmazonLambdaToolSet(access_key='', secret_key='s')
    with pytest.raises(ValueError, match='access_key and secret_key are required'):
        AmazonLambdaToolSet(access_key='a', secret_key='')


# MARK: - Listing


def test_list_functions_summaries() -> None:
    fn, transport = _lambda(
        {
            'Functions': [
                {
                    'FunctionName': 'resize',
                    'FunctionArn': 'arn:aws:lambda:eu-west-1:1:function:resize',
                    'Runtime': 'python3.12',
                    'MemorySize': 256,
                    'Timeout': 30,
                    'LastModified': 't',
                    'Handler': 'app.handler',
                },
                'junk',
                {'FunctionName': 'bare'},
            ],
            'NextMarker': 'm2',
        },
        {'Functions': None},
        {'Functions': [], 'raw': True},
    )
    result = fn.list_functions(max_items=500, marker='m1', function_version='ALL', include_ids=True)
    request = transport.requests[0]
    assert request.params == {'MaxItems': 25, 'Marker': 'm1', 'FunctionVersion': 'ALL'}
    assert result['next_marker'] == 'm2'
    assert result['functions'][0] == {
        'function_ref': 'function_1',
        'name': 'resize',
        'runtime': 'python3.12',
        'memory_size': 256,
        'timeout': 30,
        'last_modified': 't',
        'handler': 'app.handler',
        'function_arn': 'arn:aws:lambda:eu-west-1:1:function:resize',
    }
    assert result['functions'][1]['function_ref'] == 'function_3'
    assert result['functions'][1]['memory_size'] == 0
    plain = fn.list_functions()
    assert transport.requests[1].params == {'MaxItems': 25}
    assert plain == {'functions': [], 'next_marker': ''}
    raw = fn.list_functions(max_items=500, include_metadata=False)
    assert raw == {'Functions': [], 'raw': True}
    assert transport.requests[2].params == {'MaxItems': 500}
    for bad in (0, 10001):
        with pytest.raises(ValueError, match='max_items must be between 1 and 10000'):
            fn.list_functions(max_items=bad)


def test_function_summaries_hide_arns_by_default() -> None:
    fn, _ = _lambda({'Functions': [{'FunctionName': 'x', 'FunctionArn': 'arn:secret'}]})
    assert 'function_arn' not in fn.list_functions()['functions'][0]


_NAMES: list[tuple[Any, str]] = [
    ('resize', 'resize'),
    ({'FunctionName': 'a'}, 'a'),
    ({'function_name': 'b'}, 'b'),
    ({'name': 'c'}, 'c'),
    (
        {'FunctionArn': 'arn:aws:lambda:eu-west-1:1:function:d'},
        # One encoded path segment, as the AWS SDKs send an ARN (U06-D2).
        'arn%3Aaws%3Alambda%3Aeu-west-1%3A1%3Afunction%3Ad',
    ),
    ({'FunctionName': '', 'name': 'e'}, 'e'),
    ([{'FunctionName': 'f'}, 'other'], 'f'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _NAMES)
def test_function_name_resolution(candidate: Any, expected: str) -> None:
    fn, transport = _lambda({})
    fn.get_function(candidate)
    assert transport.requests[0].url == f'{BASE}/2015-03-31/functions/{expected}'


_BAD_NAMES: list[tuple[Any, str]] = [
    ('', 'function_name is required'),
    ({}, 'function_name must be a non-empty string'),
    ({'FunctionName': 5}, 'function_name must be a non-empty string'),
    ([], 'function_name must be a non-empty string'),
    (None, 'function_name must be a non-empty string'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_NAMES)
def test_function_name_failures_make_no_request(candidate: Any, message: str) -> None:
    fn, transport = _lambda()
    with pytest.raises(ValueError, match=message):
        fn.get_function(candidate)
    assert transport.requests == []


def test_get_function_qualifier() -> None:
    fn, transport = _lambda({}, {})
    fn.get_function('resize', qualifier='prod')
    fn.get_function('resize')
    assert transport.requests[0].params == {'Qualifier': 'prod'}
    assert transport.requests[1].params == {}


# MARK: - Invocation


def test_invoke_function_encodes_payload_and_decodes_logs() -> None:
    log = base64.b64encode(b'START RequestId: 1\nEND').decode()
    fn, transport = _lambda(
        HttpResponse(
            status=200,
            headers={'X-Amz-Log-Result': log, 'X-Amz-Function-Error': 'Unhandled'},
            body=b'{"ok": false}',
            url='u',
        ),
        HttpResponse(status=202, headers={}, body=b'', url='u'),
        HttpResponse(
            status=200, headers={'X-Amz-Log-Result': '%%%not-base64%%%'}, body=b'x', url='u'
        ),
    )
    result = fn.invoke_function(
        {'FunctionName': 'resize'},
        payload={'key': 'value'},
        invocation_type='RequestResponse',
        log_type='Tail',
        qualifier='prod',
    )
    assert result == {
        'status': 200,
        'function_error': 'Unhandled',
        'log_result': 'START RequestId: 1\nEND',
        'body': '{"ok": false}',
    }
    request = transport.requests[0]
    assert (request.method, request.url, request.params) == (
        'POST',
        f'{BASE}/2015-03-31/functions/resize/invocations',
        {'Qualifier': 'prod'},
    )
    assert json.loads(request.data or b'') == {'key': 'value'}
    assert request.headers['X-Amz-Invocation-Type'] == 'RequestResponse'
    assert request.headers['X-Amz-Log-Type'] == 'Tail'
    async_result = fn.invoke_function('resize', invocation_type='Event')
    assert async_result == {'status': 202, 'function_error': None, 'log_result': None, 'body': ''}
    event = transport.requests[1]
    assert event.data == b''
    assert event.params == {}
    assert event.headers['X-Amz-Invocation-Type'] == 'Event'
    assert event.headers['X-Amz-Log-Type'] == 'None'
    odd = fn.invoke_function('resize', invocation_type='DryRun')
    assert odd['log_result'] == '%%%not-base64%%%'
    with pytest.raises(ValueError, match='invocation_type must be Event/RequestResponse/DryRun'):
        fn.invoke_function('resize', invocation_type='Sync')


# MARK: - Configuration and code


def test_update_function_configuration() -> None:
    fn, transport = _lambda({}, {})
    fn.update_function_configuration(
        {'name': 'resize'},
        environment={'Variables': {'A': '1'}},
        timeout=60,
        memory_size=512,
        handler='app.run',
        role='arn:aws:iam::1:role/r',
    )
    fn.update_function_configuration('resize', timeout=5)
    full, minimal = transport.requests
    assert (full.method, full.url) == (
        'PUT',
        f'{BASE}/2015-03-31/functions/resize/configuration',
    )
    assert full.json_body == {
        'Environment': {'Variables': {'A': '1'}},
        'Timeout': 60,
        'MemorySize': 512,
        'Handler': 'app.run',
        'Role': 'arn:aws:iam::1:role/r',
    }
    assert minimal.json_body == {'Timeout': 5}
    with pytest.raises(ValueError, match='at least one update field is required'):
        fn.update_function_configuration('resize')


def test_update_function_code_sources() -> None:
    fn, transport = _lambda({}, {}, {}, {})
    fn.update_function_code('resize', zip_file=b'PK\x03\x04', publish=True)
    fn.update_function_code('resize', s3_bucket='deploy', s3_key='f.zip', s3_object_version='v1')
    fn.update_function_code('resize', s3_bucket='deploy', s3_key='f.zip')
    fn.update_function_code('resize', image_uri='123.dkr.ecr.eu-west-1.amazonaws.com/f:1')
    zipped, s3_versioned, s3_plain, image = transport.requests
    assert (zipped.method, zipped.url) == ('PUT', f'{BASE}/2015-03-31/functions/resize/code')
    assert zipped.json_body == {
        'Publish': True,
        'ZipFile': base64.b64encode(b'PK\x03\x04').decode(),
    }
    assert s3_versioned.json_body == {
        'Publish': False,
        'S3Bucket': 'deploy',
        'S3Key': 'f.zip',
        'S3ObjectVersion': 'v1',
    }
    assert 'S3ObjectVersion' not in s3_plain.json_body
    assert image.json_body == {
        'Publish': False,
        'ImageUri': '123.dkr.ecr.eu-west-1.amazonaws.com/f:1',
    }
    with pytest.raises(ValueError, match='Provide zip_file, s3_bucket/s3_key, or image_uri'):
        fn.update_function_code('resize')


# MARK: - Lifecycle


def test_delete_versions_aliases_and_concurrency() -> None:
    fn, transport = _lambda(
        HttpResponse(status=204, headers={}, body=b'', url='u'),
        HttpResponse(status=204, headers={}, body=b'', url='u'),
        {'Versions': []},
        {'Versions': []},
        {'Version': '2'},
        {'Version': '3'},
        {'Aliases': []},
        {'Aliases': []},
        {'ReservedConcurrentExecutions': 5},
    )
    assert fn.delete_function('resize', qualifier='1') == {'status': 204, 'deleted': True}
    fn.delete_function('resize')
    fn.list_versions('resize', max_items=5, marker='m')
    fn.list_versions('resize')
    fn.publish_version('resize', description='release', code_sha256='abc')
    fn.publish_version('resize')
    fn.list_aliases('resize', max_items=5, marker='m')
    fn.list_aliases('resize')
    fn.put_function_concurrency('resize', reserved_concurrent_executions=5)
    (
        delete,
        delete_bare,
        versions,
        versions_bare,
        publish,
        publish_bare,
        aliases,
        aliases_bare,
        concurrency,
    ) = transport.requests
    assert (delete.method, delete.url, delete.params) == (
        'DELETE',
        f'{BASE}/2015-03-31/functions/resize',
        {'Qualifier': '1'},
    )
    assert delete_bare.params == {}
    assert versions.url == f'{BASE}/2015-03-31/functions/resize/versions'
    assert versions.params == {'MaxItems': 5, 'Marker': 'm'}
    assert versions_bare.params == {'MaxItems': 25}
    assert (publish.method, publish.json_body) == (
        'POST',
        {'Description': 'release', 'CodeSha256': 'abc'},
    )
    assert publish_bare.json_body is None
    assert aliases.url == f'{BASE}/2015-03-31/functions/resize/aliases'
    assert aliases.params == {'MaxItems': 5, 'Marker': 'm'}
    assert aliases_bare.params == {'MaxItems': 25}
    assert (concurrency.method, concurrency.url, concurrency.json_body) == (
        'PUT',
        f'{BASE}/2017-10-31/functions/resize/concurrency',
        {'ReservedConcurrentExecutions': 5},
    )
    for bad in (0, 10001):
        with pytest.raises(ValueError, match='max_items must be between 1 and 10000'):
            fn.list_versions('resize', max_items=bad)
        with pytest.raises(ValueError, match='max_items must be between 1 and 10000'):
            fn.list_aliases('resize', max_items=bad)

from __future__ import annotations

import json
from importlib import import_module
from pathlib import Path
from unittest.mock import Mock

import pytest
from maivn.connection_events import TriggerPublisher

from maivn_tools.trigger_sources import _sqs as sqs
from maivn_tools.trigger_sources._state import SourceError

URL = 'https://sqs.us-east-1.amazonaws.com/123456789012/orders'
ARN = 'arn:aws:sqs:us-east-1:123456789012:orders'
OPTIONS = {'queue_url': URL, 'fields': 'order_id,ready'}


def queue(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock()
    client.get_queue_attributes.return_value = {
        'Attributes': {
            'QueueArn': ARN,
            'RedrivePolicy': json.dumps(
                {'deadLetterTargetArn': ARN + '-review', 'maxReceiveCount': '3'}
            ),
        }
    }
    client.receive_message.return_value = {
        'Messages': [
            {
                'Body': json.dumps({'order_id': '42', 'ready': True, 'sensitive': 'private'}),
                'MessageId': 'one',
                'ReceiptHandle': 'lease',
            }
        ]
    }
    monkeypatch.setattr(sqs, 'sqs_client', Mock(return_value=client))
    return client


def publisher() -> TriggerPublisher:
    return TriggerPublisher(
        receiver_url='https://example.invalid/v1/connections/c/events',
        connection_id='c',
        secret='test',
    )


@pytest.mark.parametrize(
    'url',
    [
        URL.replace('https', 'http'),
        URL + '/bad',
        URL + '?token=x',
        URL.replace('amazonaws.com', 'amazonaws.com.invalid'),
        URL.replace('123456789012', 'short'),
    ],
)
def test_check_queue_url_before_signing_requests(url: str) -> None:
    with pytest.raises(SourceError):
        sqs.validate_queue(dict(OPTIONS, queue_url=url))


@pytest.mark.parametrize(
    ('arn', 'dlq', 'count'),
    [
        (ARN + '-wrong', ARN + '-review', '3'),
        (ARN, ARN, '3'),
        (ARN, ARN + '-review', '11'),
        (ARN, ARN.replace('123456789012', '123456789011'), '3'),
        (ARN, ARN + '-review', '0'),
    ],
)
def test_fail_before_taking_a_lease(
    monkeypatch: pytest.MonkeyPatch, arn: str, dlq: str, count: str
) -> None:
    client = queue(monkeypatch)
    client.get_queue_attributes.return_value = {
        'Attributes': {
            'QueueArn': arn,
            'RedrivePolicy': json.dumps({'deadLetterTargetArn': dlq, 'maxReceiveCount': count}),
        }
    }
    with pytest.raises(SourceError):
        sqs.consume(OPTIONS, publisher())
    client.receive_message.assert_not_called()
    client.close.assert_called_once()


@pytest.mark.parametrize(
    'body',
    [
        '{',
        '{}',
        '[]',
        '{"order_id":"a","ready":[]}',
        '{"order_id":"a","ready":NaN}',
        '{"order_id":"a","ready":null}',
        pytest.param('z' * 131073, id='oversize'),
    ],
)
def test_invalid_messages_not_deleted(monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    client = queue(monkeypatch)
    client.receive_message.return_value['Messages'][0]['Body'] = body
    send = Mock()
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    with pytest.raises(SourceError):
        sqs.consume(OPTIONS, publisher())
    send.assert_not_called()
    client.delete_message.assert_not_called()


def test_replayed_message_needs_durable_ack_then_deletes_only_fresh_lease(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = queue(monkeypatch)
    send = Mock(side_effect=[403, RuntimeError('unsupported acknowledgement'), 202, 202])
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    for _ in range(2):
        with pytest.raises(SourceError, match='unconfirmed'):
            sqs.consume(OPTIONS, publisher())
        client.delete_message.assert_not_called()
    client.delete_message.side_effect = [TimeoutError, None]
    with pytest.raises(SourceError, match='unconfirmed'):
        sqs.consume(OPTIONS, publisher())
    client.receive_message.return_value['Messages'][0]['ReceiptHandle'] = 'new-lease'
    assert sqs.consume(OPTIONS, publisher()) == 1
    client.receive_message.assert_called_with(
        QueueUrl=URL, MaxNumberOfMessages=1, VisibilityTimeout=120, WaitTimeSeconds=2
    )
    client.delete_message.assert_called_with(QueueUrl=URL, ReceiptHandle='new-lease')
    assert len({c.args[0] for c in send.call_args_list}) == 1
    assert all(c.kwargs == {'require_dispatch': True} for c in send.call_args_list)
    assert json.loads(send.call_args.args[0])['data'] == {
        'queue': ARN,
        'message_id': 'one',
        'fields': {'order_id': '42', 'ready': True},
    }


def test_sqs_no_message(monkeypatch: pytest.MonkeyPatch) -> None:
    client = queue(monkeypatch)
    client.receive_message.return_value = {}
    assert sqs.consume(OPTIONS, publisher()) == 0
    client.delete_message.assert_not_called()


def test_amazon_client_accepts_requests_without_contacting_aws(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv('AWS_EC2_METADATA_DISABLED', 'true')
    for key in ('AWS_CONFIG_FILE', 'AWS_SHARED_CREDENTIALS_FILE'):
        monkeypatch.setenv(key, str(tmp_path / 'no-credentials'))
    for name in ('AWS_PROFILE', 'AWS_DEFAULT_PROFILE', 'AWS_SESSION_TOKEN', 'AWS_SECURITY_TOKEN'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('AWS_ACCESS_KEY_ID', 'synthetic-access')
    monkeypatch.setenv('AWS_SECRET_ACCESS_KEY', 'synthetic-secret')
    monkeypatch.setattr(import_module('boto3'), 'DEFAULT_SESSION', None)
    client = sqs.sqs_client('us-east-1')
    stub = import_module('botocore.stub').Stubber(client)
    attrs = {
        'QueueArn': ARN,
        'RedrivePolicy': json.dumps({'deadLetterTargetArn': ARN + '-dlq', 'maxReceiveCount': '3'}),
    }
    stub.add_response(
        'get_queue_attributes',
        {'Attributes': attrs},
        {'QueueUrl': URL, 'AttributeNames': ['QueueArn', 'RedrivePolicy']},
    )
    stub.add_response(
        'receive_message',
        {
            'Messages': [
                {
                    'MessageId': 'one',
                    'ReceiptHandle': 'receipt',
                    'Body': json.dumps({'order_id': '42', 'ready': True}),
                }
            ]
        },
        {'QueueUrl': URL, 'MaxNumberOfMessages': 1, 'VisibilityTimeout': 120, 'WaitTimeSeconds': 2},
    )
    stub.add_response('delete_message', {}, {'QueueUrl': URL, 'ReceiptHandle': 'receipt'})
    monkeypatch.setattr(sqs, 'sqs_client', Mock(return_value=client))
    monkeypatch.setattr(TriggerPublisher, '_send', Mock(return_value=202))
    with stub:
        assert sqs.consume(OPTIONS, publisher()) == 1
        stub.assert_no_pending_responses()

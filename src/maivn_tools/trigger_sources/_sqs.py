"""One leased Amazon SQS message per invocation. No queue management or sends."""

from __future__ import annotations

import json
import math
import re
from importlib import import_module
from typing import Any, Protocol, cast

from maivn.connection_events import TriggerPublisher

from ._state import SourceError

_NAME = r'[A-Za-z0-9_-]{1,80}(?:\.fifo)?'
_URL = re.compile(r'https://sqs\.([a-z]{2}-[a-z]+-\d+)\.amazonaws\.com/(\d{12})/(' + _NAME + r')')
_FIELD = re.compile(r'[a-zA-Z][a-zA-Z0-9_]{0,63}')


class SQS(Protocol):
    """Only the three operations required by the consumer."""

    def get_queue_attributes(self, **kwargs: object) -> dict[str, Any]: ...
    def receive_message(self, **kwargs: object) -> dict[str, Any]: ...
    def delete_message(self, **kwargs: object) -> object: ...
    def close(self) -> None: ...


def validate_queue(options: dict[str, str]) -> tuple[str, str, list[str]]:
    match = _URL.fullmatch(options['queue_url'])
    fields = options['fields'].split(',')
    if not match or len(match[3]) > 80:
        raise SourceError('Use the standard HTTPS SQS URL with region, account and queue name.')
    if (
        len(fields) > 16
        or len(set(fields)) != len(fields)
        or any(not _FIELD.fullmatch(f) for f in fields)
    ):
        raise SourceError('Use --fields with 1 to 16 distinct comma-separated field names.')
    region, account, name = match.groups()
    return region, f'arn:aws:sqs:{region}:{account}:{name}', fields


def sqs_client(region: str) -> SQS:
    try:
        boto3 = import_module('boto3')
        config = import_module('botocore.config').Config(
            connect_timeout=5, read_timeout=10, retries={'total_max_attempts': 1}
        )
    except ImportError:
        raise SourceError('Install boto3 in this worker environment before polling SQS.') from None
    return cast(
        'SQS',
        boto3.client(
            'sqs',
            region_name=region,
            config=config,
            endpoint_url=f'https://sqs.{region}.amazonaws.com',
        ),
    )


def _object(body: object) -> dict[str, Any]:
    if isinstance(body, str) and len(body.encode()) <= 128 * 1024:
        try:
            value: object = json.loads(body)
        except (ValueError, RecursionError):
            value = None
        if isinstance(value, dict):
            return cast('dict[str, Any]', value)
    raise SourceError('Expected one bounded JSON object. No acknowledgement was sent.')


def _fields(body: object, allowed: list[str]) -> dict[str, object]:
    message = _object(body)
    selected: dict[str, object] = {}
    for key in allowed:
        if key not in message:
            raise SourceError('A required queue field was missing. Message retained.')
        value: object = message[key]
        if (
            not isinstance(value, (str, int, float, bool))
            or (isinstance(value, float) and not math.isfinite(value))
            or len(str(value)) > 2048
        ):
            raise SourceError('Queue fields must be finite scalar values up to 2,048 characters.')
        selected[key] = value
    return selected


def _verify(client: SQS, url: str, arn: str) -> None:
    response = client.get_queue_attributes(
        QueueUrl=url, AttributeNames=['QueueArn', 'RedrivePolicy']
    )
    attrs = response.get('Attributes', {})
    if attrs.get('QueueArn') != arn:
        raise SourceError('SQS queue identity did not match the saved resource.')
    if not attrs.get('RedrivePolicy'):
        raise SourceError('Set a dead-letter queue before polling SQS.')
    policy = _object(attrs['RedrivePolicy'])
    target = policy.get('deadLetterTargetArn')
    if (
        not isinstance(target, str)
        or target == arn
        or not re.fullmatch(re.escape(arn.rsplit(':', 1)[0]) + ':' + _NAME, target)
        or not re.fullmatch(r'(?:[1-9]|10)', str(policy.get('maxReceiveCount')))
    ):
        raise SourceError(
            'Use a different dead-letter queue in this account and region with 1-10 receives.'
        )


def _dispatch(
    client: SQS,
    url: str,
    arn: str,
    fields: list[str],
    publisher: TriggerPublisher,
    response: dict[str, Any],
) -> int:
    messages = response.get('Messages', [])
    if messages == []:
        return 0
    if not isinstance(messages, list) or len(cast('list[object]', messages)) != 1:
        raise SourceError('Unexpected SQS response. Message retained.')
    message = cast('dict[str,Any]', messages[0])
    identity = message.get('MessageId')
    handle = message.get('ReceiptHandle')
    if (
        not isinstance(identity, str)
        or not identity.strip()
        or not isinstance(handle, str)
        or not handle
    ):
        raise SourceError('Missing SQS identity or lease. Message retained.')
    payload = _fields(message.get('Body'), fields)
    try:
        _ = publisher.queue_message(
            arn,
            identity,
            payload,
            acknowledge=lambda: client.delete_message(QueueUrl=url, ReceiptHandle=handle),
        )
    except Exception:
        raise SourceError(
            'SQS dispatch or deletion unconfirmed. Check redelivery before retrying.'
        ) from None
    return 1


def consume(options: dict[str, str], publisher: TriggerPublisher) -> int:
    """Release only the current receipt after a confirmed durable dispatch."""
    region, arn, fields = validate_queue(options)
    url = options['queue_url']
    client: SQS | None = None
    try:
        client = sqs_client(region)
        _verify(client, url, arn)
        response = client.receive_message(
            QueueUrl=url, MaxNumberOfMessages=1, VisibilityTimeout=120, WaitTimeSeconds=2
        )
        return _dispatch(client, url, arn, fields, publisher, response)
    except SourceError:
        raise
    except Exception:
        raise SourceError(
            'SQS request failed. Check queue access, region and worker credentials.'
        ) from None
    finally:
        if client is not None:
            client.close()

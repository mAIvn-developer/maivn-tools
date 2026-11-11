# pyright: strict
"""S3 XML values are decoded and encoded correctly (U06-D6)."""

from __future__ import annotations

from maivn_tools.connectors.aws_s3 import AmazonS3ToolSet
from maivn_tools.testing import MockTransport, text_response

LISTING = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
    '<Contents><Key>reports/a&amp;b &lt;q1&gt;.txt</Key><Size>3</Size>'
    '<ETag>&quot;9b2cf535f27731c974343645a3985328&quot;</ETag></Contents>'
    '</ListBucketResult>'
)


def _s3(transport: MockTransport) -> AmazonS3ToolSet:
    return AmazonS3ToolSet(
        access_key='AKIDEXAMPLE', secret_key='secret', region='us-west-2', transport=transport
    )


def test_listed_keys_and_etags_are_xml_decoded() -> None:
    transport = MockTransport()
    transport.enqueue(text_response(LISTING, headers={'Content-Type': 'application/xml'}))

    result = _s3(transport).list_objects_v2(bucket='bucket-1')

    objects = result['objects']
    assert objects[0]['key'] == 'reports/a&b <q1>.txt'
    assert objects[0]['etag'] == '9b2cf535f27731c974343645a3985328'


def test_location_constraint_is_xml_escaped() -> None:
    transport = MockTransport()
    transport.enqueue(text_response(''))

    _s3(transport).create_bucket(
        'bucket-1', location_constraint='eu-west-1</LocationConstraint><X>1</X><LocationConstraint>'
    )

    body = transport.requests[0].data
    assert isinstance(body, bytes)
    assert b'<X>' not in body
    assert b'&lt;/LocationConstraint&gt;&lt;X&gt;1' in body

# pyright: strict
"""Characterization tests for the Amazon S3 connector (U06 child B)."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from maivn_tools.connectors.aws_s3 import AmazonS3ToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, text_response

BASE = 'https://s3.us-west-2.amazonaws.com'

LIST_BUCKETS_XML = (
    '<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Buckets>'
    '<Bucket><Name>alpha</Name><CreationDate>2026-01-01T00:00:00.000Z</CreationDate></Bucket>'
    '<s3:Bucket xmlns:s3="x"><s3:Name>beta</s3:Name></s3:Bucket>'
    '<Bucket></Bucket>'
    '</Buckets></ListAllMyBucketsResult>'
)

LIST_OBJECTS_XML = (
    '<ListBucketResult>'
    '<IsTruncated>true</IsTruncated><NextContinuationToken>tok-2</NextContinuationToken>'
    '<Contents><Key>a/one.txt</Key><LastModified>2026-02-01T00:00:00.000Z</LastModified>'
    '<ETag>"abc"</ETag><Size>12</Size><StorageClass>STANDARD</StorageClass></Contents>'
    '<Contents><Key>b.txt</Key><ETag>"def"</ETag><Size>oops</Size></Contents>'
    '<Contents></Contents>'
    '</ListBucketResult>'
)


def _s3(*responses: HttpResponse) -> tuple[AmazonS3ToolSet, MockTransport]:
    transport = MockTransport()
    for response in responses:
        transport.enqueue(response)
    return (
        AmazonS3ToolSet(
            access_key='AKIAEXAMPLE',
            secret_key='secret-fake',
            region='us-west-2',
            transport=transport,
        ),
        transport,
    )


def _ok(body: str = '', **headers: str) -> HttpResponse:
    return text_response(body, headers=headers or None)


def test_requests_are_sigv4_signed_for_the_regional_endpoint() -> None:
    s3, transport = _s3(_ok())
    s3.put_object(bucket='b', key='k.txt', body=b'hello')
    request = transport.requests[0]
    assert request.url == f'{BASE}/b/k.txt'
    assert request.headers['Authorization'].startswith('AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/')
    assert '/us-west-2/s3/aws4_request' in request.headers['Authorization']
    assert request.headers['x-amz-content-sha256'] == hashlib.sha256(b'hello').hexdigest()
    assert request.headers['host'] == 's3.us-west-2.amazonaws.com'
    assert 'x-amz-security-token' not in request.headers
    assert 'secret-fake' not in request.headers['Authorization']
    assert s3.client.auth is not None


def test_session_token_is_signed_and_sent() -> None:
    transport = MockTransport()
    transport.enqueue(_ok())
    s3 = AmazonS3ToolSet(
        access_key='AKIAEXAMPLE', secret_key='s', session_token='sess-fake', transport=transport
    )
    s3.get_bucket_location('b')
    request = transport.requests[0]
    assert request.url == 'https://s3.us-east-1.amazonaws.com/b'
    assert request.headers['x-amz-security-token'] == 'sess-fake'
    assert 'x-amz-security-token' in request.headers['Authorization']


def test_constructor_validation() -> None:
    with pytest.raises(ValueError, match='access_key and secret_key are required'):
        AmazonS3ToolSet(access_key='', secret_key='s')
    with pytest.raises(ValueError, match='access_key and secret_key are required'):
        AmazonS3ToolSet(access_key='a', secret_key='')


# MARK: - Buckets


def test_list_buckets_parses_xml() -> None:
    s3, transport = _s3(_ok(LIST_BUCKETS_XML), _ok('<x/>'), _ok(LIST_BUCKETS_XML))
    result = s3.list_buckets()
    assert (transport.requests[0].method, transport.requests[0].url) == ('GET', f'{BASE}/')
    assert result == {
        'status': 200,
        'buckets': [
            {
                'bucket_ref': 'bucket_1',
                'name': 'alpha',
                'creation_date': '2026-01-01T00:00:00.000Z',
            },
            {'bucket_ref': 'bucket_2', 'name': 'beta', 'creation_date': ''},
            {'bucket_ref': 'bucket_3', 'name': '', 'creation_date': ''},
        ],
    }
    assert s3.list_buckets() == {'status': 200, 'buckets': []}
    assert s3.list_buckets(include_metadata=False) == {'status': 200, 'body': LIST_BUCKETS_XML}


def test_list_buckets_caps_summaries() -> None:
    xml = ''.join(f'<Bucket><Name>b{i}</Name></Bucket>' for i in range(30))
    s3, _ = _s3(_ok(xml))
    assert len(s3.list_buckets()['buckets']) == 25


def test_create_and_delete_bucket() -> None:
    s3, transport = _s3(_ok(), _ok(), HttpResponse(status=204, headers={}, body=b'', url='u'))
    assert s3.create_bucket('plain') == {'status': 200, 'bucket': 'plain'}
    s3.create_bucket('eu-bucket', location_constraint='eu-west-1')
    assert s3.delete_bucket('plain') == {'status': 204, 'bucket': 'plain', 'deleted': True}
    plain, located, delete = transport.requests
    assert (plain.method, plain.url, plain.data) == ('PUT', f'{BASE}/plain', b'')
    assert located.url == f'{BASE}/eu-bucket'
    assert located.data == (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<CreateBucketConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        b'<LocationConstraint>eu-west-1</LocationConstraint></CreateBucketConfiguration>'
    )
    assert located.headers['Content-Type'] == 'application/xml'
    assert 'Content-Type' not in plain.headers
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/plain')
    with pytest.raises(ValueError, match='bucket is required'):
        s3.create_bucket('')
    with pytest.raises(ValueError, match='bucket is required'):
        s3.delete_bucket('')


# MARK: - Listing


def test_list_objects_v2_parses_contents_and_paging() -> None:
    s3, transport = _s3(_ok(LIST_OBJECTS_XML), _ok('<ListBucketResult/>'), _ok(LIST_OBJECTS_XML))
    result = s3.list_objects_v2(
        'b',
        prefix='a/',
        delimiter='/',
        max_keys=500,
        continuation_token='tok-1',
        start_after='a/0',
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/b'
    assert request.params == {
        'list-type': '2',
        'max-keys': 25,
        'prefix': 'a/',
        'delimiter': '/',
        'continuation-token': 'tok-1',
        'start-after': 'a/0',
    }
    assert result['status'] == 200
    assert result['bucket'] == 'b'
    assert result['is_truncated'] is True
    assert result['next_continuation_token'] == 'tok-2'
    assert result['objects'] == [
        {
            'object_ref': 'object_1',
            'key': 'a/one.txt',
            'size': 12,
            'last_modified': '2026-02-01T00:00:00.000Z',
            'etag': 'abc',
            'storage_class': 'STANDARD',
        },
        {
            'object_ref': 'object_2',
            'key': 'b.txt',
            'size': 'oops',
            'last_modified': '',
            'etag': 'def',
            'storage_class': '',
        },
        {
            'object_ref': 'object_3',
            'key': '',
            'size': 0,
            'last_modified': '',
            'etag': '',
            'storage_class': '',
        },
    ]
    empty = s3.list_objects_v2('b')
    assert empty == {'status': 200, 'bucket': 'b', 'objects': []}
    raw = s3.list_objects_v2('b', max_keys=500, include_metadata=False)
    assert raw == {'status': 200, 'body': LIST_OBJECTS_XML}
    assert transport.requests[2].params['max-keys'] == 500


def test_list_objects_v2_not_truncated_flag() -> None:
    s3, _ = _s3(_ok('<ListBucketResult><IsTruncated>false</IsTruncated></ListBucketResult>'))
    assert s3.list_objects_v2('b')['is_truncated'] is False


def test_list_objects_v2_validation() -> None:
    s3, transport = _s3()
    with pytest.raises(ValueError, match='bucket is required'):
        s3.list_objects_v2('')
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='max_keys must be between 1 and 1000'):
            s3.list_objects_v2('b', max_keys=bad)
    assert transport.requests == []


# MARK: - Objects


def test_head_and_get_object_encode_keys() -> None:
    s3, transport = _s3(
        _ok(**{'ETag': '"e1"', 'Content-Length': '5'}),
        _ok('body text'),
        _ok('partial'),
        _ok(),
    )
    head = s3.head_object(bucket='b', key='dir/my file+1.txt', version_id='v1')
    got = s3.get_object(bucket='b', key='dir/ünï.txt', version_id='v2', range_header='bytes=0-3')
    s3.get_object(bucket='b', key='plain.txt')
    s3.head_object(bucket='b', key='plain.txt')
    assert head['status'] == 200
    assert head['headers']['ETag'] == '"e1"'
    assert got == {'status': 200, 'body': 'body text'}
    head_request, get_request, bare_get, bare_head = transport.requests
    assert (head_request.method, head_request.url, head_request.params) == (
        'HEAD',
        f'{BASE}/b/dir/my%20file%2B1.txt',
        {'versionId': 'v1'},
    )
    assert get_request.url == f'{BASE}/b/dir/%C3%BCn%C3%AF.txt'
    assert get_request.params == {'versionId': 'v2'}
    assert get_request.headers['Range'] == 'bytes=0-3'
    assert bare_get.params == {}
    assert 'Range' not in bare_get.headers
    assert bare_head.params == {}


def test_put_object_headers_and_body() -> None:
    s3, transport = _s3(_ok(ETag='"etag-1"'), _ok())
    result = s3.put_object(
        bucket='b',
        key='k.bin',
        body=b'\x00\x01',
        content_type='application/octet-stream',
        metadata={'owner': 'ann', 'tier': 'gold'},
        acl='private',
        cache_control='max-age=60',
    )
    assert result == {'status': 200, 'etag': '"etag-1"'}
    s3.put_object(bucket='b', key='k.bin', body=b'')
    full, bare = transport.requests
    assert (full.method, full.data) == ('PUT', b'\x00\x01')
    assert full.headers['Content-Type'] == 'application/octet-stream'
    assert full.headers['Cache-Control'] == 'max-age=60'
    assert full.headers['x-amz-acl'] == 'private'
    assert full.headers['x-amz-meta-owner'] == 'ann'
    assert full.headers['x-amz-meta-tier'] == 'gold'
    assert 'x-amz-acl' not in bare.headers
    assert not any(name.startswith('x-amz-meta-') for name in bare.headers)


def test_delete_and_copy_object() -> None:
    s3, transport = _s3(
        HttpResponse(status=204, headers={}, body=b'', url='u'), _ok(), _ok('<CopyObjectResult/>')
    )
    assert s3.delete_object(bucket='b', key='old file.txt', version_id='v9') == {
        'status': 204,
        'deleted': True,
    }
    s3.delete_object(bucket='b', key='k')
    copied = s3.copy_object(
        source_bucket='src', source_key='a b.txt', dest_bucket='dst', dest_key='c d.txt'
    )
    assert copied == {'status': 200, 'body': '<CopyObjectResult/>'}
    delete, bare_delete, copy = transport.requests
    assert (delete.method, delete.url, delete.params) == (
        'DELETE',
        f'{BASE}/b/old%20file.txt',
        {'versionId': 'v9'},
    )
    assert bare_delete.params == {}
    assert (copy.method, copy.url) == ('PUT', f'{BASE}/dst/c%20d.txt')
    assert copy.headers['x-amz-copy-source'] == '/src/a%20b.txt'
    assert copy.headers['x-amz-metadata-directive'] == 'COPY'


def test_copy_object_metadata_directive_override() -> None:
    s3, transport = _s3(_ok())
    s3.copy_object(
        source_bucket='s',
        source_key='k',
        dest_bucket='d',
        dest_key='k',
        metadata_directive='REPLACE',
    )
    assert transport.requests[0].headers['x-amz-metadata-directive'] == 'REPLACE'


def test_bucket_location_and_policy() -> None:
    s3, transport = _s3(_ok('<LocationConstraint/>'), _ok('{"Version":"2012-10-17"}'))
    assert s3.get_bucket_location('b') == {'status': 200, 'body': '<LocationConstraint/>'}
    assert s3.get_bucket_policy('b') == {'status': 200, 'body': '{"Version":"2012-10-17"}'}
    assert transport.requests[0].params == {'location': ''}
    assert transport.requests[1].params == {'policy': ''}
    assert transport.requests[1].url == f'{BASE}/b'


_REQUIRED_CALLS: list[tuple[str, dict[str, Any]]] = [
    ('head_object', {'bucket': '', 'key': 'k'}),
    ('head_object', {'bucket': 'b', 'key': ''}),
    ('get_object', {'bucket': '', 'key': 'k'}),
    ('get_object', {'bucket': 'b', 'key': ''}),
    ('put_object', {'bucket': 'b', 'key': '', 'body': b''}),
    ('delete_object', {'bucket': 'b', 'key': ''}),
    ('copy_object', {'source_bucket': '', 'source_key': 'k', 'dest_bucket': 'd', 'dest_key': 'k'}),
    ('copy_object', {'source_bucket': 's', 'source_key': 'k', 'dest_bucket': 'd', 'dest_key': ''}),
]


@pytest.mark.parametrize(('method', 'kwargs'), _REQUIRED_CALLS)
def test_required_arguments_make_no_request(method: str, kwargs: dict[str, Any]) -> None:
    s3, transport = _s3()
    with pytest.raises(ValueError, match=r'is required|are required'):
        getattr(s3, method)(**kwargs)
    assert transport.requests == []
    with pytest.raises(ValueError, match='bucket is required'):
        s3.get_bucket_location('')
    with pytest.raises(ValueError, match='bucket is required'):
        s3.get_bucket_policy('')

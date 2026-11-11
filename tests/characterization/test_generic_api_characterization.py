# pyright: strict
"""Characterization of the generic HTTP, GraphQL, OpenAPI and webhook adapters."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, cast

import pytest

from maivn_tools.auth.bearer import BearerTokenAuth
from maivn_tools.connectors.generic_api import (
    GenericHttpConnector,
    GraphQLConnector,
    GraphQLOperation,
    HttpEndpoint,
    OpenAPIConnector,
    WebhookListener,
)
from maivn_tools.core import AuthMode, PermissionFlag, PermissionSet, ProviderMetadata
from maivn_tools.events import SignatureMismatchError, WebhookVerifier
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response, text_response

# MARK: - Helpers


def _metadata() -> ProviderMetadata:
    return ProviderMetadata(
        name='example', display_name='Example API', version='0.1.0', auth_modes=(AuthMode.NONE,)
    )


def _http(
    *endpoints: HttpEndpoint,
    auth: BearerTokenAuth | None = None,
    default_headers: dict[str, str] | None = None,
) -> tuple[GenericHttpConnector, MockTransport]:
    transport = MockTransport()
    connector = GenericHttpConnector(
        metadata=_metadata(),
        base_url='https://api.example.test/v1/',
        endpoints=endpoints,
        auth=auth,
        transport=transport,
        default_headers=default_headers,
    )
    return connector, transport


# MARK: - GenericHttpConnector


def test_tools_carry_name_docs_permissions_and_flags() -> None:
    connector, _ = _http(
        HttpEndpoint(name='described', method='GET', path='/a', description='Fetch a.'),
        HttpEndpoint(name='plain', method='GET', path='/b'),
        HttpEndpoint(
            name='remove',
            method='DELETE',
            path='/c',
            permissions=PermissionSet(PermissionFlag.DELETE),
            destructive=True,
        ),
    )
    described, plain, remove = connector.tools()
    assert described.__name__ == 'described'
    assert described.__qualname__ == 'described'
    assert described.__doc__ == 'Fetch a.'
    assert plain.__doc__ == 'GET /b on Example API'
    assert cast('Any', described).destructive is False
    assert cast('Any', remove).destructive is True
    assert cast('Any', described).permissions == PermissionSet(PermissionFlag.READ)
    assert cast('Any', remove).permissions == PermissionSet(PermissionFlag.DELETE)
    assert connector.endpoints[0].name == 'described'
    assert connector.client is connector.client


def test_request_merges_static_values_auth_and_default_headers() -> None:
    connector, transport = _http(
        HttpEndpoint(
            name='search',
            method='POST',
            path='/items/{item_id}',
            query_params=('page', 'limit'),
            body_params=('title', 'tags'),
            static_query={'format': 'json', 'page': 'static'},
            static_headers={'X-Static': 'yes'},
        ),
        auth=BearerTokenAuth('tok-fake'),
        default_headers={'X-Default': 'd'},
    )
    transport.enqueue(json_response({'ok': True}))
    search = connector.tools()[0]
    assert search(item_id='i-9', page=2, title='hello') == {'ok': True}
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', 'https://api.example.test/v1/items/i-9')
    assert request.params == {'format': 'json', 'page': 2}
    assert request.json_body == {'title': 'hello'}
    assert request.headers['Authorization'] == 'Bearer tok-fake'
    assert request.headers['X-Static'] == 'yes'
    assert request.headers['X-Default'] == 'd'


def test_bodyless_endpoint_sends_no_json() -> None:
    connector, transport = _http(HttpEndpoint(name='ping', method='GET', path='/ping'))
    transport.enqueue(json_response([1, 2]))
    assert connector.tools()[0]() == [1, 2]
    assert transport.requests[0].json_body is None
    assert transport.requests[0].params == {}


def test_missing_path_argument_and_unknown_arguments_are_refused() -> None:
    connector, transport = _http(
        HttpEndpoint(name='get', method='GET', path='/users/{user_id}', query_params=('q',))
    )
    tool = connector.tools()[0]
    with pytest.raises(TypeError, match=r"missing required path argument: 'user_id'"):
        tool(q='x')
    with pytest.raises(TypeError, match='unexpected arguments'):
        tool(user_id='u', extra=1)
    assert transport.requests == []


def test_non_json_response_is_returned_as_text() -> None:
    connector, transport = _http(HttpEndpoint(name='raw', method='GET', path='/raw'))
    transport.enqueue(text_response('plain body'))
    assert connector.tools()[0]() == 'plain body'
    transport.enqueue(HttpResponse(status=200, headers={}, body=b'', url='https://example.test/'))
    assert connector.tools()[0]() == ''


def test_error_status_raises_a_provider_error() -> None:
    connector, transport = _http(HttpEndpoint(name='get', method='GET', path='/x'))
    transport.enqueue(json_response({'error': 'nope'}, status=404))
    with pytest.raises(Exception, match='404'):
        connector.tools()[0]()


def test_connector_requires_at_least_one_endpoint() -> None:
    with pytest.raises(ValueError, match='at least one endpoint'):
        GenericHttpConnector(metadata=_metadata(), base_url='https://x.test', endpoints=[])


# MARK: - GraphQLConnector


def _graphql(
    *operations: GraphQLOperation,
) -> tuple[GraphQLConnector, MockTransport]:
    transport = MockTransport()
    connector = GraphQLConnector(
        metadata=_metadata(),
        endpoint='https://api.example.test/graphql',
        operations=operations,
        auth=BearerTokenAuth('tok-fake'),
        transport=transport,
        default_headers={'X-Default': 'd'},
    )
    return connector, transport


def test_graphql_requires_operations_and_exposes_its_client() -> None:
    with pytest.raises(ValueError, match='at least one operation'):
        GraphQLConnector(metadata=_metadata(), endpoint='https://x.test/graphql', operations=[])
    connector, _ = _graphql(GraphQLOperation(name='viewer', query='{ viewer { id } }'))
    assert connector.client is connector.client


def test_graphql_payload_and_data_unwrapping() -> None:
    connector, transport = _graphql(
        GraphQLOperation(name='viewer', query='query V { viewer { id } }', operation_name='V'),
        GraphQLOperation(name='bare', query='{ x }', description='Bare op.'),
        GraphQLOperation(name='guarded', query='{ y }', variables_allowlist=('id',)),
    )
    viewer, bare, guarded = connector.tools()
    transport.enqueue(json_response({'data': {'viewer': {'id': '1'}}}))
    transport.enqueue(json_response({'unexpected': True}))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    transport.enqueue(json_response({'data': None}))
    assert viewer({'id': 7}) == {'viewer': {'id': '1'}}
    assert bare() == {'unexpected': True}
    assert bare() == ['not', 'a', 'dict']
    assert guarded({'id': 1}) is None
    first, second, _, fourth = transport.requests
    assert first.url == 'https://api.example.test/graphql'
    assert first.json_body == {
        'query': 'query V { viewer { id } }',
        'variables': {'id': 7},
        'operationName': 'V',
    }
    assert second.json_body == {'query': '{ x }', 'variables': {}}
    assert first.headers['Authorization'] == 'Bearer tok-fake'
    assert first.headers['X-Default'] == 'd'
    assert fourth.json_body['variables'] == {'id': 1}
    assert bare.__doc__ == 'Bare op.'
    assert guarded.__doc__ == "Execute GraphQL operation 'guarded'."


def test_graphql_rejects_variables_outside_the_allowlist() -> None:
    connector, transport = _graphql(
        GraphQLOperation(name='guarded', query='{ y }', variables_allowlist=('id',))
    )
    with pytest.raises(TypeError, match='unexpected variables'):
        connector.tools()[0]({'id': 1, 'admin': True})
    assert transport.requests == []


# MARK: - OpenAPIConnector

_DOCUMENT: dict[str, Any] = {
    'openapi': '3.0.3',
    'paths': {
        '/pets/{pet_id}': {
            'get': {
                'operationId': 'getPet',
                'summary': 'Get a pet',
                'parameters': [
                    {'name': 'pet_id', 'in': 'path'},
                    {'name': 'verbose', 'in': 'query'},
                    {'name': 'X-Trace', 'in': 'header'},
                    {'in': 'query'},
                    'junk',
                ],
            },
            'delete': {'operationId': 'deletePet', 'description': 'Remove a pet'},
            'put': {'operationId': 'putPet', 'requestBody': {'content': {}}},
            'parameters': ['ignored-non-mapping-op'],
            'summary': 'also ignored',
        },
        '/pets': {
            'post': {'operationId': 'addPet', 'requestBody': {'content': {}}},
            'get': {'summary': 'no operation id'},
            'options': {'operationId': 'petOptions', 'parameters': 5},
        },
        '/broken': 'not-a-mapping',
    },
}


def test_openapi_endpoint_translation() -> None:
    endpoints = {e.name: e for e in OpenAPIConnector(_DOCUMENT).endpoints()}
    assert set(endpoints) == {'getPet', 'deletePet', 'putPet', 'addPet', 'petOptions'}
    get_pet = endpoints['getPet']
    assert (get_pet.method, get_pet.path, get_pet.description) == (
        'GET',
        '/pets/{pet_id}',
        'Get a pet',
    )
    assert get_pet.query_params == ('verbose',)
    assert get_pet.permissions == PermissionSet(PermissionFlag.READ)
    assert get_pet.destructive is False
    delete = endpoints['deletePet']
    assert delete.destructive is True
    assert delete.description == 'Remove a pet'
    assert delete.permissions == PermissionSet(PermissionFlag.DELETE)
    # U06-D34: the requestBody is sent as the body itself.
    assert endpoints['putPet'].body_param == 'body'
    assert endpoints['putPet'].body_params == ()
    assert endpoints['putPet'].permissions == PermissionSet(PermissionFlag.WRITE)
    assert endpoints['addPet'].body_param == 'body'
    assert endpoints['petOptions'].permissions == PermissionSet(PermissionFlag.READ)
    assert endpoints['petOptions'].query_params == ()


def test_openapi_allow_and_deny_lists() -> None:
    allowed = OpenAPIConnector(_DOCUMENT, operation_allowlist=['getPet', 'addPet'])
    assert [e.name for e in allowed.endpoints()] == ['getPet', 'addPet']
    denied = OpenAPIConnector(_DOCUMENT, operation_denylist=['deletePet', 'putPet'])
    assert 'deletePet' not in {e.name for e in denied.endpoints()}
    both = OpenAPIConnector(
        _DOCUMENT, operation_allowlist=['getPet', 'addPet'], operation_denylist=['getPet']
    )
    assert [e.name for e in both.endpoints()] == ['addPet']
    assert OpenAPIConnector(_DOCUMENT, operation_allowlist=[]).endpoints() == []


def test_openapi_permission_and_destructive_overrides() -> None:
    connector = OpenAPIConnector(
        _DOCUMENT,
        permission_overrides={'addPet': PermissionSet(PermissionFlag.READ)},
        destructive_overrides=['putPet'],
    )
    endpoints = {e.name: e for e in connector.endpoints()}
    assert endpoints['addPet'].permissions == PermissionSet(PermissionFlag.READ)
    assert endpoints['putPet'].destructive is True
    assert endpoints['addPet'].destructive is False


def test_openapi_operations_without_a_paths_mapping_are_empty() -> None:
    assert OpenAPIConnector({'openapi': '3.1.0'}).operations() == []
    assert OpenAPIConnector({'openapi': '3.1.0', 'paths': ['x']}).operations() == []
    assert OpenAPIConnector({'openapi': '3.1.0', 'paths': {}}).endpoints() == []


@pytest.mark.parametrize('document', [{}, {'openapi': '2.0'}, {'openapi': 3}, {'swagger': '2.0'}])
def test_openapi_requires_a_3x_document(document: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r'OpenAPI 3\.x'):
        OpenAPIConnector(document)


def test_openapi_endpoints_drive_the_generic_connector_end_to_end() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'id': 'p1'}))
    connector = GenericHttpConnector(
        metadata=_metadata(),
        base_url='https://pets.example.test',
        endpoints=OpenAPIConnector(_DOCUMENT, operation_allowlist=['getPet']).endpoints(),
        transport=transport,
    )
    assert connector.tools()[0](pet_id='p1', verbose=True) == {'id': 'p1'}
    request = transport.requests[0]
    assert request.url == 'https://pets.example.test/pets/p1'
    assert request.params == {'verbose': True}


# MARK: - Webhooks


def _signed(secret: str, body: bytes, **headers: str) -> dict[str, str]:
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {'X-Maivn-Signature': signature, **headers}


def test_webhook_listener_requires_a_provider() -> None:
    with pytest.raises(ValueError, match='provider is required'):
        WebhookListener(provider='', verifier=WebhookVerifier(secret='s'))


def test_webhook_listener_normalizes_payloads_and_finds_event_type_case_insensitively() -> None:
    body = json.dumps({'amount': 5}).encode()
    listener = WebhookListener(
        provider='example',
        verifier=WebhookVerifier(secret='s3cret'),
        event_type_header='X-Event-Type',
        normalize=lambda payload: {'wrapped': payload},
    )
    event = listener.handle(_signed('s3cret', body, **{'X-EVENT-Type': 'invoice.paid'}), body)
    assert event.provider == 'example'
    assert event.event_type == 'invoice.paid'
    assert event.payload == {'wrapped': {'amount': 5}}
    assert event.raw == body
    assert event.headers['X-EVENT-Type'] == 'invoice.paid'


def test_webhook_event_type_is_none_when_header_is_absent_or_unconfigured() -> None:
    body = b'{}'
    with_header = WebhookListener(
        provider='p', verifier=WebhookVerifier(secret='s'), event_type_header='X-Event-Type'
    )
    without = WebhookListener(provider='p', verifier=WebhookVerifier(secret='s'))
    assert with_header.handle(_signed('s', body), body).event_type is None
    assert without.handle(_signed('s', body, **{'X-Event-Type': 'x'}), body).event_type is None


def test_webhook_payload_decoding_fallbacks() -> None:
    listener = WebhookListener(provider='p', verifier=WebhookVerifier(secret='s'))
    empty = listener.handle(_signed('s', b''), b'')
    assert empty.payload is None
    text = listener.handle(_signed('s', b'not json'), b'not json')
    assert text.payload == 'not json'
    binary = b'\xff\xfe-binary'
    assert listener.handle(_signed('s', binary), binary).payload == binary.decode('latin-1')


def test_webhook_try_handle_swallows_signature_failures_only() -> None:
    body = b'{"ok": true}'
    listener = WebhookListener(provider='p', verifier=WebhookVerifier(secret='s'))
    assert listener.try_handle(_signed('s', body), body) is not None
    assert listener.try_handle(_signed('wrong', body), body) is None
    assert listener.try_handle({}, body) is None
    assert listener.try_handle(_signed('s', b'tampered'), body) is None
    with pytest.raises(SignatureMismatchError):
        listener.handle(_signed('wrong', body), body)


def test_webhook_timestamp_tolerance_is_enforced() -> None:
    body = b'{}'
    verifier = WebhookVerifier(secret='s', timestamp_header='X-TS', tolerance_seconds=60)
    headers = _signed('s', body, **{'X-TS': '1000'})
    verifier.verify(headers, body, now=1060)
    verifier.verify(headers, body, now=940)
    with pytest.raises(SignatureMismatchError, match='possible replay'):
        verifier.verify(headers, body, now=1061)
    with pytest.raises(SignatureMismatchError, match='Missing timestamp header'):
        verifier.verify(_signed('s', body), body, now=1000)
    with pytest.raises(SignatureMismatchError, match='not numeric'):
        verifier.verify(_signed('s', body, **{'X-TS': 'soon'}), body, now=1000)


# MARK: - Endpoint validation


@pytest.mark.parametrize('method', ['GET', 'DELETE', 'HEAD', 'get', 'delete', 'head'])
def test_body_params_are_refused_on_bodyless_verbs(method: str) -> None:
    with pytest.raises(ValueError, match='body_params not allowed'):
        HttpEndpoint(name='e', method=method, path='/e', body_params=('payload',))


@pytest.mark.parametrize('method', ['POST', 'PUT', 'PATCH', 'post'])
def test_body_params_are_accepted_on_bodied_verbs(method: str) -> None:
    endpoint = HttpEndpoint(name='e', method=method, path='/e', body_params=('payload',))
    assert endpoint.body_params == ('payload',)

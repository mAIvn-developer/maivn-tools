"""Characterization tests for ``maivn_tools.auth``.

Credential handling is pinned through public behavior: the exact headers and
form bodies sent to a token endpoint, PKCE derivation, provider-error
shaping, cache expiry with leeway, descriptor validation and registry rules,
and the absence of secrets in ``describe()`` output and exception messages.
"""

# pyright: strict
from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest

import maivn_tools.auth.oauth_descriptor as descriptor_module
from maivn_tools.auth import (
    ApiKeyAuth,
    BasicAuth,
    BearerTokenAuth,
    ChainedSecretResolver,
    EnvironmentSecretResolver,
    MissingSecretError,
    NoAuth,
    OAuth2BearerAuth,
    OAuth2ConnectorDescriptor,
    OAuth2EndpointConfig,
    OAuth2Flow,
    OAuth2ProviderError,
    OAuth2Token,
    PKCEChallenge,
    SecretRef,
    SecretResolver,
    StaticSecretResolver,
    TokenCache,
    generate_pkce_challenge,
    get_oauth_connector_descriptor,
    register_oauth_connector_descriptor,
)
from maivn_tools.testing import MockTransport, json_response

CLIENT_ID = 'client-abc'
CLIENT_SECRET = 'secret-characterization-91d2'
TOKEN_URL = 'https://idp.example.test/oauth/token'
AUTHORIZE_URL = 'https://idp.example.test/oauth/authorize'
DEVICE_URL = 'https://idp.example.test/oauth/device'


def _flow(
    transport: MockTransport,
    *,
    client_secret: str | None = CLIENT_SECRET,
    style: str = 'basic',
    authorize_url: str = AUTHORIZE_URL,
) -> OAuth2Flow:
    return OAuth2Flow(
        client_id=CLIENT_ID,
        client_secret=client_secret,
        endpoints=OAuth2EndpointConfig(
            authorize_url=authorize_url,
            token_url=TOKEN_URL,
            device_authorization_url=DEVICE_URL,
        ),
        transport=transport,
        token_auth_style=style,
    )


def _form(data: bytes | None) -> dict[str, str]:
    assert data is not None
    return dict(parse_qsl(data.decode('utf-8'), keep_blank_values=True))


def _basic(user: str, password: str) -> str:
    return 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode('ascii')


# MARK: Simple strategies


def test_base_describe_reports_mode_only() -> None:
    assert NoAuth().describe() == {'mode': 'none'}
    request: dict[str, Any] = {'headers': {'A': '1'}}
    assert NoAuth().apply(request) is request


def test_basic_auth_encodes_credentials_and_describe_omits_password() -> None:
    auth = BasicAuth('svc-user', 'p@ss:wörd')
    applied = auth.apply({'headers': {'Accept': 'x'}})
    assert applied['headers'] == {
        'Accept': 'x',
        'Authorization': _basic('svc-user', 'p@ss:wörd'),
    }
    assert auth.describe() == {'mode': 'basic', 'username': 'svc-user'}
    assert 'p@ss' not in repr(auth)


def test_basic_auth_allows_empty_password_but_not_none() -> None:
    applied = BasicAuth('api-key-as-user', '').apply({})
    assert applied['headers'] == {'Authorization': _basic('api-key-as-user', '')}
    with pytest.raises(ValueError, match='password must be a string'):
        BasicAuth('user', None)
    with pytest.raises(ValueError, match='username must be a non-empty string'):
        BasicAuth('', 'pw')


def test_strategy_describe_never_contains_secret_values() -> None:
    secret = 'sk-describe-sentinel'
    strategies = [
        ApiKeyAuth(secret, header='X-Key', prefix='Token'),
        ApiKeyAuth(secret, query_param='key'),
        BearerTokenAuth(secret),
        BasicAuth('user', secret),
        OAuth2BearerAuth(lambda: OAuth2Token(access_token=secret)),
    ]
    for strategy in strategies:
        assert secret not in repr(strategy.describe())
        assert secret not in repr(strategy)


def test_oauth2_bearer_describe_and_custom_header() -> None:
    auth = OAuth2BearerAuth(
        lambda: OAuth2Token(access_token='at-1'), header='X-Auth', scheme='Token'
    )
    assert auth.describe() == {'mode': 'oauth2_auth_code', 'header': 'X-Auth', 'scheme': 'Token'}
    assert auth.apply({'headers': None}) == {'headers': {'X-Auth': 'Token at-1'}}


def test_oauth2_token_expiry_honors_leeway() -> None:
    now = datetime.now(tz=timezone.utc)
    assert OAuth2Token(access_token='a').is_expired() is False
    soon = OAuth2Token(access_token='a', expires_at=now + timedelta(seconds=20))
    assert soon.is_expired() is True
    assert soon.is_expired(leeway=timedelta(0)) is False
    later = OAuth2Token(access_token='a', expires_at=now + timedelta(seconds=120))
    assert later.is_expired() is False
    assert later.is_expired(leeway=timedelta(seconds=300)) is True


# MARK: Secret resolvers


def test_secret_resolvers_scheme_routing_and_messages() -> None:
    env = EnvironmentSecretResolver({'APP_TOKEN': 'env-value'}, prefix='APP_')
    assert env.resolve(SecretRef('TOKEN')) == 'env-value'
    assert env.resolve(SecretRef('TOKEN', scheme='env')) == 'env-value'
    with pytest.raises(MissingSecretError, match="'APP_OTHER' is not set"):
        env.resolve(SecretRef('OTHER'))
    with pytest.raises(MissingSecretError, match="scheme 'static'"):
        env.resolve(SecretRef('TOKEN', scheme='static'))

    static = StaticSecretResolver({'db': 'static-value'})
    assert static.resolve(SecretRef('db', scheme='static')) == 'static-value'
    with pytest.raises(MissingSecretError, match="scheme 'env'"):
        static.resolve(SecretRef('db', scheme='env'))
    with pytest.raises(MissingSecretError, match="'missing' is not registered"):
        static.resolve(SecretRef('missing'))
    assert static.try_resolve(SecretRef('missing')) is None


def test_secret_resolver_errors_never_echo_secret_values() -> None:
    static = StaticSecretResolver({'db': 'static-value-sentinel'})
    with pytest.raises(MissingSecretError) as caught:
        static.resolve(SecretRef('db', scheme='vault'))
    assert 'static-value-sentinel' not in str(caught.value)


def test_environment_resolver_defaults_to_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('MAIVN_CHARACTERIZATION_SECRET', 'from-os-environ')
    resolver = EnvironmentSecretResolver()
    assert resolver.resolve(SecretRef('MAIVN_CHARACTERIZATION_SECRET')) == 'from-os-environ'
    monkeypatch.delenv('MAIVN_CHARACTERIZATION_SECRET')
    assert resolver.try_resolve(SecretRef('MAIVN_CHARACTERIZATION_SECRET')) is None


def test_chained_resolver_order_and_failure_message() -> None:
    class Exploding(SecretResolver):
        def resolve(self, ref: SecretRef) -> str:
            raise MissingSecretError(ref.name)

    chain = ChainedSecretResolver(
        [Exploding(), StaticSecretResolver({'a': 'first'}), StaticSecretResolver({'a': 'second'})]
    )
    assert chain.resolve(SecretRef('a')) == 'first'
    with pytest.raises(MissingSecretError, match="could resolve secret 'zzz'"):
        chain.resolve(SecretRef('zzz'))
    empty_value = ChainedSecretResolver([StaticSecretResolver({'blank': ''})])
    assert empty_value.resolve(SecretRef('blank')) == ''


# MARK: OAuth descriptors


def _descriptor(**overrides: Any) -> OAuth2ConnectorDescriptor:
    values: dict[str, Any] = {
        'connector_id': 'example',
        'provider': 'example-idp',
        'client_id_env': 'EXAMPLE_CLIENT_ID',
        'client_secret_env': 'EXAMPLE_CLIENT_SECRET',
        'endpoints': OAuth2EndpointConfig(authorize_url=AUTHORIZE_URL, token_url=TOKEN_URL),
        'default_scopes': ('read',),
    }
    values.update(overrides)
    return OAuth2ConnectorDescriptor(**values)


@pytest.mark.parametrize(
    ('overrides', 'message'),
    [
        ({'connector_id': '  '}, 'connector_id must be a non-empty string'),
        ({'provider': ''}, 'provider must be a non-empty string'),
        ({'client_id_env': '\t'}, 'client_id_env must be a non-empty string'),
        ({'client_secret_env': ' '}, 'client_secret_env must be None or a non-empty string'),
        ({'default_scopes': ()}, 'default_scopes must contain at least one scope'),
    ],
)
def test_descriptor_validation(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _descriptor(**overrides)


def test_descriptor_defaults_and_public_client() -> None:
    descriptor = _descriptor(client_secret_env=None)
    assert descriptor.client_secret_env is None
    assert descriptor.authorization_params == ()
    assert descriptor.requires_refresh_token is False


def test_descriptor_registry_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(descriptor_module, '_DESCRIPTORS', {})
    assert get_oauth_connector_descriptor('example') is None
    first = _descriptor()
    assert register_oauth_connector_descriptor(first) is first
    assert get_oauth_connector_descriptor('example') is first
    # Re-registering an equal descriptor is idempotent and replaces the entry.
    equal = _descriptor()
    assert register_oauth_connector_descriptor(equal) is equal
    assert get_oauth_connector_descriptor('example') is equal
    with pytest.raises(ValueError, match='OAuth descriptor already registered: example'):
        register_oauth_connector_descriptor(_descriptor(default_scopes=('write',)))
    assert get_oauth_connector_descriptor('example') is equal
    other = _descriptor(connector_id='other')
    register_oauth_connector_descriptor(other)
    assert get_oauth_connector_descriptor('other') is other


# MARK: PKCE


@pytest.mark.parametrize('length', [43, 64, 128])
def test_pkce_challenge_is_s256_of_verifier(length: int) -> None:
    pkce = generate_pkce_challenge(length)
    assert len(pkce.verifier) == length
    assert re.fullmatch(r'[A-Za-z0-9_-]+', pkce.verifier)
    digest = hashlib.sha256(pkce.verifier.encode('ascii')).digest()
    assert pkce.challenge == base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
    assert '=' not in pkce.challenge
    assert len(pkce.challenge) == 43
    assert pkce.method == 'S256'


def test_pkce_default_length_and_freshness() -> None:
    first = generate_pkce_challenge()
    second = generate_pkce_challenge()
    assert len(first.verifier) == 64
    assert first.verifier != second.verifier


@pytest.mark.parametrize('length', [42, 129, 0])
def test_pkce_rejects_out_of_range_lengths(length: int) -> None:
    with pytest.raises(ValueError, match='between 43 and 128'):
        generate_pkce_challenge(length)


# MARK: Authorization URL


def test_authorization_url_minimal_params_in_order() -> None:
    url = _flow(MockTransport()).authorization_url(redirect_uri='https://app.example.test/cb')
    assert url == (
        f'{AUTHORIZE_URL}?response_type=code&client_id={CLIENT_ID}'
        '&redirect_uri=https%3A%2F%2Fapp.example.test%2Fcb'
    )
    assert CLIENT_SECRET not in url


def test_authorization_url_full_params_and_extra_override() -> None:
    pkce = PKCEChallenge(verifier='v' * 43, challenge='chal-123', method='S256')
    url = _flow(MockTransport()).authorization_url(
        redirect_uri='https://app.example.test/cb',
        scope='read write',
        state='st-1',
        pkce=pkce,
        extra={'prompt': 'consent', 'response_type': 'token'},
    )
    query = parse_qs(urlsplit(url).query)
    assert query == {
        'response_type': ['token'],
        'client_id': [CLIENT_ID],
        'redirect_uri': ['https://app.example.test/cb'],
        'scope': ['read write'],
        'state': ['st-1'],
        'code_challenge': ['chal-123'],
        'code_challenge_method': ['S256'],
        'prompt': ['consent'],
    }
    assert 'v' * 43 not in url


def test_authorization_url_appends_to_existing_query() -> None:
    flow = _flow(MockTransport(), authorize_url=f'{AUTHORIZE_URL}?tenant=acme')
    url = flow.authorization_url(redirect_uri='urn:ietf:wg:oauth:2.0:oob', extra={})
    assert url.startswith(f'{AUTHORIZE_URL}?tenant=acme&response_type=code&')


def test_endpoints_property_returns_config() -> None:
    flow = _flow(MockTransport())
    assert flow.endpoints == OAuth2EndpointConfig(
        authorize_url=AUTHORIZE_URL, token_url=TOKEN_URL, device_authorization_url=DEVICE_URL
    )


# MARK: Token requests


def test_exchange_code_with_pkce_verifier_uses_basic_client_auth() -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response(
            {
                'access_token': 'at-1',
                'refresh_token': 'rt-1',
                'expires_in': '3600',
                'scope': 'read  write',
                'token_type': 'Bearer',
            }
        )
    )
    before = datetime.now(tz=timezone.utc)
    token = _flow(transport).exchange_code(
        'code-1', redirect_uri='https://app.example.test/cb', pkce_verifier='verifier-1'
    )
    after = datetime.now(tz=timezone.utc)
    sent = transport.requests[0]
    assert sent.method == 'POST'
    assert sent.url == TOKEN_URL
    assert sent.headers['Authorization'] == _basic(CLIENT_ID, CLIENT_SECRET)
    assert sent.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    assert sent.headers['Accept'] == 'application/json'
    assert sent.params == {}
    assert _form(sent.data) == {
        'grant_type': 'authorization_code',
        'code': 'code-1',
        'redirect_uri': 'https://app.example.test/cb',
        'code_verifier': 'verifier-1',
    }
    assert sent.json_body is None
    assert token.access_token == 'at-1'
    assert token.refresh_token == 'rt-1'
    assert token.scopes == ('read', 'write')
    assert token.expires_at is not None
    assert before + timedelta(seconds=3600) <= token.expires_at <= after + timedelta(seconds=3600)


def test_basic_style_public_client_sends_empty_password() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'access_token': 'at'}))
    token = _flow(transport, client_secret=None).client_credentials()
    sent = transport.requests[0]
    assert sent.headers['Authorization'] == _basic(CLIENT_ID, '')
    assert _form(sent.data) == {'grant_type': 'client_credentials'}
    assert token.expires_at is None
    assert token.scopes == ()
    assert token.refresh_token is None


def test_body_style_sends_credentials_in_form_not_header() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'access_token': 'at'}))
    transport.enqueue(json_response({'access_token': 'at'}))
    _flow(transport, style='body').refresh('rt-9', scope='read')
    _flow(transport, style='body', client_secret=None).refresh('rt-9')
    with_secret, public = transport.requests
    assert 'Authorization' not in with_secret.headers
    assert _form(with_secret.data) == {
        'grant_type': 'refresh_token',
        'refresh_token': 'rt-9',
        'scope': 'read',
        'client_id': CLIENT_ID,
        'client_secret': CLIENT_SECRET,
    }
    assert _form(public.data) == {
        'grant_type': 'refresh_token',
        'refresh_token': 'rt-9',
        'client_id': CLIENT_ID,
    }


def test_basic_style_keeps_client_secret_out_of_form_body() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'access_token': 'at'}))
    _flow(transport).client_credentials(scope='api')
    sent = transport.requests[0]
    assert sent.data is not None
    assert CLIENT_SECRET.encode() not in sent.data
    assert _form(sent.data) == {'grant_type': 'client_credentials', 'scope': 'api'}


@pytest.mark.parametrize(
    ('payload', 'code'),
    [
        (['access_token'], None),
        ('access_token', None),
        ({'error': '  invalid_client  '}, 'invalid_client'),
        ({'error': '   '}, None),
        ({'error': 42}, None),
        ({}, None),
    ],
)
def test_token_rejections_carry_only_a_trimmed_code(payload: object, code: str | None) -> None:
    transport = MockTransport()
    transport.enqueue(json_response(payload))
    with pytest.raises(OAuth2ProviderError) as caught:
        _flow(transport).exchange_code('code-x', redirect_uri='https://app.example.test/cb')
    assert caught.value.code == code
    assert str(caught.value) == 'OAuth token endpoint rejected the grant'
    assert isinstance(caught.value, ValueError)
    assert CLIENT_SECRET not in str(caught.value)
    assert 'code-x' not in str(caught.value)


@pytest.mark.parametrize('refresh_value', ['', None, 123])
def test_token_ignores_empty_or_non_string_refresh_token(refresh_value: object) -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response({'access_token': 'at', 'refresh_token': refresh_value, 'scope': ['a']})
    )
    token = _flow(transport).client_credentials()
    assert token.refresh_token is None
    assert token.scopes == ()


def test_refresh_and_exchange_reject_empty_inputs_without_a_request() -> None:
    transport = MockTransport()
    flow = _flow(transport)
    with pytest.raises(ValueError, match='refresh_token must be a non-empty string'):
        flow.refresh('')
    with pytest.raises(ValueError, match='code must be a non-empty string'):
        flow.exchange_code('', redirect_uri='https://app.example.test/cb')
    assert transport.requests == []


def test_flow_constructor_validation_messages() -> None:
    endpoints = OAuth2EndpointConfig(token_url=TOKEN_URL)
    with pytest.raises(ValueError, match='client_id is required'):
        OAuth2Flow(client_id='', endpoints=endpoints)
    with pytest.raises(ValueError, match='token_url is required'):
        OAuth2Flow(client_id=CLIENT_ID, endpoints=OAuth2EndpointConfig(authorize_url='x'))
    with pytest.raises(ValueError, match="'basic' or 'body'"):
        OAuth2Flow(client_id=CLIENT_ID, endpoints=endpoints, token_auth_style='header')
    with pytest.raises(ValueError, match='authorize_url is required'):
        OAuth2Flow(client_id=CLIENT_ID, endpoints=endpoints).authorization_url(redirect_uri='x')
    with pytest.raises(ValueError, match='device_authorization_url is required'):
        OAuth2Flow(client_id=CLIENT_ID, endpoints=endpoints).request_device_code()


# MARK: Device code


def test_device_code_request_defaults_and_wire_shape() -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response(
            {
                'device_code': 'dc-1',
                'user_code': 'WXYZ-0001',
                'verification_uri': 'https://idp.example.test/device',
            }
        )
    )
    grant = _flow(transport).request_device_code()
    sent = transport.requests[0]
    assert sent.url == DEVICE_URL
    assert sent.headers['Authorization'] == _basic(CLIENT_ID, CLIENT_SECRET)
    assert _form(sent.data) == {'client_id': CLIENT_ID}
    assert grant.device_code == 'dc-1'
    assert grant.verification_uri_complete is None
    assert grant.expires_in == 600
    assert grant.interval == 5


def test_device_code_request_with_scope_and_poll_body() -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response(
            {
                'device_code': 'dc-2',
                'user_code': 'U',
                'verification_uri': 'https://idp.example.test/device',
                'expires_in': '300',
                'interval': '2',
            }
        )
    )
    transport.enqueue(json_response({'access_token': 'device-at'}))
    flow = _flow(transport, style='body')
    grant = flow.request_device_code(scope='offline')
    assert (grant.expires_in, grant.interval) == (300, 2)
    flow.poll_device_code(grant.device_code)
    request_form = _form(transport.requests[0].data)
    poll_form = _form(transport.requests[1].data)
    assert request_form == {
        'client_id': CLIENT_ID,
        'scope': 'offline',
        'client_secret': CLIENT_SECRET,
    }
    assert transport.requests[1].url == TOKEN_URL
    assert poll_form == {
        'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
        'device_code': 'dc-2',
        'client_id': CLIENT_ID,
        'client_secret': CLIENT_SECRET,
    }


# MARK: Token caches


def test_refresh_token_cache_sends_refresh_grant_and_caches() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'access_token': 'at-1', 'expires_in': 3600}))
    cache = _flow(transport).refresh_token_cache('rt-held', scope='read')
    assert cache().access_token == 'at-1'
    assert cache().access_token == 'at-1'
    assert len(transport.requests) == 1
    assert _form(transport.requests[0].data) == {
        'grant_type': 'refresh_token',
        'refresh_token': 'rt-held',
        'scope': 'read',
    }


def test_client_credentials_cache_sends_scope() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'access_token': 'cc'}))
    cache = _flow(transport).client_credentials_cache(scope='api')
    assert cache().access_token == 'cc'
    # No expiry: the token is reused indefinitely.
    assert cache().access_token == 'cc'
    assert _form(transport.requests[0].data) == {'grant_type': 'client_credentials', 'scope': 'api'}


def test_token_cache_refreshes_inside_default_leeway() -> None:
    issued: list[OAuth2Token] = []

    def refresh() -> OAuth2Token:
        token = OAuth2Token(
            access_token=f'at-{len(issued)}',
            expires_at=datetime.now(tz=timezone.utc) + timedelta(seconds=20),
        )
        issued.append(token)
        return token

    cache = TokenCache(refresh)
    first = cache()
    second = cache()
    # Each token expires within the default 30 second leeway, so every call refreshes.
    assert (first.access_token, second.access_token) == ('at-0', 'at-1')


def test_token_cache_custom_leeway_keeps_token() -> None:
    calls: list[int] = []

    def refresh() -> OAuth2Token:
        calls.append(1)
        return OAuth2Token(
            access_token='at',
            expires_at=datetime.now(tz=timezone.utc) + timedelta(seconds=20),
        )

    cache = TokenCache(refresh, leeway=timedelta(seconds=5))
    cache()
    cache()
    assert len(calls) == 1


def test_token_cache_set_replaces_and_expired_preload_refreshes() -> None:
    cache = TokenCache(lambda: OAuth2Token(access_token='refreshed'))
    cache.set(
        OAuth2Token(
            access_token='stale',
            expires_at=datetime.now(tz=timezone.utc) - timedelta(seconds=1),
        )
    )
    assert cache().access_token == 'refreshed'
    cache.set(OAuth2Token(access_token='pinned'))
    assert cache().access_token == 'pinned'

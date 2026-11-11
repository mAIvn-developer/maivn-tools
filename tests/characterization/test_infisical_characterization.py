# pyright: strict
"""Characterization tests for the Infisical connector.

Pins bearer auth, every route and query/body shape, the summary shapes, and
that listings strip ``secretValue`` unless ``include_values`` opts in.
"""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.infisical import InfisicalToolSet
from maivn_tools.runtime import PermissionDeniedError
from maivn_tools.testing import MockTransport, json_response, text_response

_TOKEN = 'st.fake-infisical-token-for-tests'
_BASE = 'https://app.infisical.com'
_WS = 'ws-5f2a'


def _inf(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return InfisicalToolSet(access_token=_TOKEN, transport=transport, **kwargs), transport


# MARK: Construction and auth


def test_constructor_requires_token() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        InfisicalToolSet(access_token='')


def test_bearer_auth_headers_and_custom_base_url() -> None:
    tool, transport = _inf({'id': _WS}, base_url='https://infisical.internal.test/')
    tool.get_project(_WS)
    sent = transport.requests[0]
    assert (sent.method, sent.url) == (
        'GET',
        f'https://infisical.internal.test/api/v1/workspace/{_WS}',
    )
    assert sent.headers['Authorization'] == f'Bearer {_TOKEN}'
    assert sent.headers['Accept'] == 'application/json'
    assert sent.headers['Content-Type'] == 'application/json'
    assert tool.client is not None


def test_errors_do_not_echo_the_token() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('forbidden', status=403))
    tool = InfisicalToolSet(access_token=_TOKEN, transport=transport)
    with pytest.raises(PermissionDeniedError) as caught:
        tool.get_project(_WS)
    assert _TOKEN not in str(caught.value)
    assert _TOKEN not in repr(caught.value.detail)


# MARK: Projects


def test_list_projects_from_workspaces_object() -> None:
    payload = {
        'workspaces': [
            {
                'id': _WS,
                'name': 'Backend',
                'slug': 'backend',
                'environments': [{'slug': 'dev', 'name': 'Development'}, 'odd', None, {}],
            },
            {'name': 'Bare'},
            7,
        ]
    }
    tool, transport = _inf(payload)
    result = tool.list_projects(organization_id='org-1')
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/api/v2/organizations/org-1/workspaces')
    assert sent.params == {}
    assert result == {
        'projects': [
            {
                'project_ref': 'project_1',
                'name': 'Backend',
                'slug': 'backend',
                'environments': ['dev', ''],
            },
            {'project_ref': 'project_2', 'name': 'Bare', 'slug': '', 'environments': []},
        ]
    }


def test_list_projects_from_bare_list_with_ids() -> None:
    tool, _ = _inf([{'id': 'w1', 'name': 'A'}, 'skip'])
    assert tool.list_projects(organization_id='org-1', include_ids=True) == {
        'projects': [
            {
                'project_ref': 'project_1',
                'name': 'A',
                'slug': '',
                'environments': [],
                'workspace_id': 'w1',
            }
        ]
    }


@pytest.mark.parametrize('payload', [{'workspaces': {}}, {}, 'x'])
def test_list_projects_tolerates_unexpected_shapes(payload: Any) -> None:
    tool, _ = _inf(payload)
    assert tool.list_projects(organization_id='org-1') == {'projects': []}


def test_project_reads_validate_before_request() -> None:
    tool, transport = _inf()
    with pytest.raises(ValueError, match='organization_id is required'):
        tool.list_projects(organization_id='')
    with pytest.raises(ValueError, match='workspace_id is required'):
        tool.get_project('')
    assert transport.requests == []


# MARK: Secrets listing


_SECRETS: dict[str, Any] = {
    'secrets': [
        {
            'id': 'sec-1',
            'secretKey': 'DB_URL',
            'secretValue': 'postgres://u:hunter2@db/app',
            'type': 'shared',
            'secretComment': 'primary db',
            'updatedAt': '2026-09-01T00:00:00Z',
            'secretPath': '/backend',
        },
        {'key': 'LEGACY', 'secretValue': 'legacy-value'},
        'junk',
    ],
    'imports': [],
}


def test_list_secrets_strips_values_and_sends_params() -> None:
    tool, transport = _inf(_SECRETS)
    result = tool.list_secrets(workspace_id=_WS, environment='prod')
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/api/v3/secrets/raw')
    assert sent.params == {
        'workspaceId': _WS,
        'environment': 'prod',
        'secretPath': '/',
        'recursive': 'false',
    }
    assert result == {
        'secrets': [
            {
                'secret_ref': 'secret_1',
                'key': 'DB_URL',
                'type': 'shared',
                'comment': 'primary db',
                'updated_at': '2026-09-01T00:00:00Z',
            },
            {
                'secret_ref': 'secret_2',
                'key': 'LEGACY',
                'type': '',
                'comment': '',
                'updated_at': '',
            },
        ],
        'workspace_id': _WS,
        'environment': 'prod',
        'secret_path': '/',
    }
    assert 'hunter2' not in repr(result)
    assert 'legacy-value' not in repr(result)


def test_list_secrets_include_ids_and_recursive_path() -> None:
    tool, transport = _inf(_SECRETS)
    result = tool.list_secrets(
        workspace_id=_WS,
        environment='dev',
        secret_path='/backend',
        recursive=True,
        include_ids=True,
    )
    params = transport.requests[0].params
    assert params['recursive'] == 'true'
    assert params['secretPath'] == '/backend'
    first, second = result['secrets']
    assert (first['secret_id'], first['secret_path']) == ('sec-1', '/backend')
    assert (second['secret_id'], second['secret_path']) == ('', '')
    assert result['secret_path'] == '/backend'


def test_list_secrets_include_values_returns_raw_payload() -> None:
    tool, _ = _inf(_SECRETS)
    assert tool.list_secrets(workspace_id=_WS, environment='dev', include_values=True) == _SECRETS


@pytest.mark.parametrize('payload', [[], {'secrets': {}}, {}])
def test_list_secrets_tolerates_unexpected_shapes(payload: Any) -> None:
    tool, _ = _inf(payload)
    assert tool.list_secrets(workspace_id=_WS, environment='dev')['secrets'] == []


# MARK: Single-secret routes


def test_get_secret_route_and_params() -> None:
    body = {'secret': {'secretKey': 'DB_URL', 'secretValue': 'v'}}
    tool, transport = _inf(body, body)
    assert tool.get_secret('DB_URL', workspace_id=_WS, environment='prod') == body
    tool.get_secret(
        'DB_URL', workspace_id=_WS, environment='prod', secret_path='/b', include_imports=True
    )
    plain, imports = transport.requests
    assert (plain.method, plain.url) == ('GET', f'{_BASE}/api/v3/secrets/raw/DB_URL')
    assert plain.params == {
        'workspaceId': _WS,
        'environment': 'prod',
        'secretPath': '/',
        'include_imports': 'false',
    }
    assert imports.params == {
        'workspaceId': _WS,
        'environment': 'prod',
        'secretPath': '/b',
        'include_imports': 'true',
    }


def test_create_secret_body_with_and_without_comment() -> None:
    tool, transport = _inf({'secret': {}}, {'secret': {}})
    tool.create_secret('API_KEY', workspace_id=_WS, environment='dev', secret_value='v1')
    tool.create_secret(
        'API_KEY',
        workspace_id=_WS,
        environment='dev',
        secret_value='v1',
        secret_path='/x',
        secret_comment='',
    )
    bare, commented = transport.requests
    assert (bare.method, bare.url) == ('POST', f'{_BASE}/api/v3/secrets/raw/API_KEY')
    assert bare.json_body == {
        'workspaceId': _WS,
        'environment': 'dev',
        'secretPath': '/',
        'secretValue': 'v1',
    }
    assert commented.json_body == {
        'workspaceId': _WS,
        'environment': 'dev',
        'secretPath': '/x',
        'secretValue': 'v1',
        'secretComment': '',
    }


def test_update_and_delete_secret_bodies() -> None:
    tool, transport = _inf({'secret': {}}, {'secret': {}})
    tool.update_secret(
        'API_KEY', workspace_id=_WS, environment='dev', secret_value='v2', secret_path='/x'
    )
    tool.delete_secret('API_KEY', workspace_id=_WS, environment='dev')
    update, delete = transport.requests
    assert (update.method, update.url) == ('PATCH', f'{_BASE}/api/v3/secrets/raw/API_KEY')
    assert update.json_body == {
        'workspaceId': _WS,
        'environment': 'dev',
        'secretPath': '/x',
        'secretValue': 'v2',
    }
    assert (delete.method, delete.url) == ('DELETE', f'{_BASE}/api/v3/secrets/raw/API_KEY')
    assert delete.json_body == {'workspaceId': _WS, 'environment': 'dev', 'secretPath': '/'}


@pytest.mark.parametrize(
    ('tool_name', 'kwargs', 'message'),
    [
        ('list_secrets', {'workspace_id': _WS, 'environment': ''}, 'workspace_id and environment'),
        ('get_secret', {'secret_name': '', 'workspace_id': _WS, 'environment': 'e'}, 'secret_name'),
        (
            'get_secret',
            {'secret_name': 'S', 'workspace_id': '', 'environment': 'e'},
            'workspace_id',
        ),
        (
            'create_secret',
            {'secret_name': 'S', 'workspace_id': _WS, 'environment': '', 'secret_value': 'v'},
            'secret_name, workspace_id, environment',
        ),
        (
            'create_secret',
            {'secret_name': '', 'workspace_id': _WS, 'environment': 'e', 'secret_value': 'v'},
            'secret_name, workspace_id, environment',
        ),
        (
            'create_secret',
            {'secret_name': 'S', 'workspace_id': '', 'environment': 'e', 'secret_value': 'v'},
            'secret_name, workspace_id, environment',
        ),
        (
            'update_secret',
            {'secret_name': 'S', 'workspace_id': _WS, 'environment': '', 'secret_value': 'v'},
            'secret_name, workspace_id, and environment are required',
        ),
        (
            'delete_secret',
            {'secret_name': '', 'workspace_id': _WS, 'environment': 'e'},
            'secret_name, workspace_id, and environment are required',
        ),
    ],
)
def test_secret_tools_validate_before_request(
    tool_name: str, kwargs: dict[str, Any], message: str
) -> None:
    tool, transport = _inf()
    with pytest.raises(ValueError, match=message):
        getattr(tool, tool_name)(**kwargs)
    assert transport.requests == []

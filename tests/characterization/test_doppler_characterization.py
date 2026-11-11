# pyright: strict
"""Characterization tests for the Doppler connector.

Pins bearer auth, routes and query parameters, the summary shapes, and that
the list views strip secret values unless ``include_values`` opts in.
"""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.doppler import DopplerToolSet
from maivn_tools.runtime import AuthError
from maivn_tools.testing import MockTransport, json_response, text_response

_TOKEN = 'dp.st.fake-service-token-for-tests'
_BASE = 'https://api.doppler.com'


def _doppler(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return DopplerToolSet(token=_TOKEN, transport=transport, **kwargs), transport


# MARK: Construction and auth


def test_constructor_requires_token() -> None:
    with pytest.raises(ValueError, match='token is required'):
        DopplerToolSet(token='')


def test_bearer_auth_and_default_headers() -> None:
    tool, transport = _doppler({'projects': []}, base_url='https://doppler.internal.test/')
    tool.list_projects()
    sent = transport.requests[0]
    assert sent.url == 'https://doppler.internal.test/v3/projects'
    assert sent.headers['Authorization'] == f'Bearer {_TOKEN}'
    assert sent.headers['Accept'] == 'application/json'
    assert sent.headers['Content-Type'] == 'application/json'
    assert tool.client is not None


def test_auth_errors_do_not_echo_the_token() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('{"messages":["Invalid Auth token"]}', status=401))
    tool = DopplerToolSet(token=_TOKEN, transport=transport)
    with pytest.raises(AuthError) as caught:
        tool.list_projects()
    assert _TOKEN not in str(caught.value)
    assert _TOKEN not in repr(caught.value.detail)


# MARK: Projects


def test_list_projects_summaries_and_paging() -> None:
    payload = {
        'page': 2,
        'projects': [
            {
                'id': 'p-id',
                'slug': 'backend',
                'name': 'Backend',
                'description': 'API',
                'created_at': '2026-01-01T00:00:00Z',
            },
            {'slug': 'only-slug'},
            {'id': 'only-id'},
            'junk',
        ],
    }
    tool, transport = _doppler(payload)
    result = tool.list_projects(page=2, per_page=3)
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v3/projects')
    assert sent.params == {'page': 2, 'per_page': 3}
    assert result == {
        'projects': [
            {
                'project_ref': 'project_1',
                'name': 'Backend',
                'description': 'API',
                'created_at': '2026-01-01T00:00:00Z',
            },
            {'project_ref': 'project_2', 'name': 'only-slug', 'description': '', 'created_at': ''},
            {'project_ref': 'project_3', 'name': '', 'description': '', 'created_at': ''},
        ],
        'page': 2,
    }


def test_list_projects_include_ids_prefers_slug_then_id() -> None:
    tool, transport = _doppler({'projects': [{'slug': 's', 'id': 'i'}, {'id': 'i2'}]})
    result = tool.list_projects(include_ids=True)
    assert transport.requests[0].params == {'page': 1, 'per_page': 20}
    assert [p['project_slug'] for p in result['projects']] == ['s', 'i2']
    assert 'page' not in result


@pytest.mark.parametrize('payload', [[], {'projects': 'x'}, {}])
def test_list_projects_tolerates_unexpected_shapes(payload: Any) -> None:
    tool, _ = _doppler(payload)
    assert tool.list_projects() == {'projects': []}


def test_create_and_delete_project() -> None:
    tool, transport = _doppler({'project': {'slug': 'new'}}, {'project': {}}, {'success': True})
    assert tool.create_project(name='new') == {'project': {'slug': 'new'}}
    tool.create_project(name='new2', description='')
    assert tool.delete_project('old') == {'success': True}
    create, create_desc, delete = transport.requests
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{_BASE}/v3/projects',
        {'name': 'new'},
    )
    assert create_desc.json_body == {'name': 'new2', 'description': ''}
    assert (delete.method, delete.url, delete.json_body) == (
        'DELETE',
        f'{_BASE}/v3/projects/project',
        {'project': 'old'},
    )


def test_project_writes_validate_before_request() -> None:
    tool, transport = _doppler()
    with pytest.raises(ValueError, match='name is required'):
        tool.create_project(name='')
    with pytest.raises(ValueError, match='project is required'):
        tool.delete_project('')
    assert transport.requests == []


# MARK: Configs


def test_list_configs_summaries_and_params() -> None:
    payload = {
        'configs': [
            {'name': 'dev', 'environment': 'dev', 'root': True, 'locked': 0},
            {'name': 'prd_hotfix', 'environment': 'prd', 'locked': 'yes'},
            None,
        ]
    }
    tool, transport = _doppler(payload)
    result = tool.list_configs(project='backend', environment='dev', page=3, per_page=5)
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v3/configs')
    assert sent.params == {'project': 'backend', 'page': 3, 'per_page': 5, 'environment': 'dev'}
    assert result == {
        'configs': [
            {
                'config_ref': 'config_1',
                'name': 'dev',
                'environment': 'dev',
                'root': True,
                'locked': False,
            },
            {
                'config_ref': 'config_2',
                'name': 'prd_hotfix',
                'environment': 'prd',
                'root': False,
                'locked': True,
            },
        ],
        'project': 'backend',
    }


def test_list_configs_defaults_and_include_ids() -> None:
    tool, transport = _doppler({'configs': [{'name': 'stg'}]})
    result = tool.list_configs(project='backend', include_ids=True)
    assert transport.requests[0].params == {'project': 'backend', 'page': 1, 'per_page': 20}
    assert result['configs'][0]['config_slug'] == 'stg'


@pytest.mark.parametrize('payload', [[], {'configs': {}}, {}])
def test_list_configs_tolerates_unexpected_shapes(payload: Any) -> None:
    tool, _ = _doppler(payload)
    assert tool.list_configs(project='p') == {'configs': [], 'project': 'p'}


def test_list_configs_requires_project() -> None:
    tool, transport = _doppler()
    with pytest.raises(ValueError, match='project is required'):
        tool.list_configs(project='')
    assert transport.requests == []


# MARK: Secrets


_SECRETS_PAYLOAD: dict[str, Any] = {
    'secrets': {
        'DB_URL': {
            'raw': 'postgres://user:hunter2@db/app',
            'computed': 'postgres://user:hunter2@db/app',
            'note': 'primary',
            'computedValueType': {'type': 'string'},
        },
        'PORT': {'raw': '5432', 'computed': '5432', 'type': 'integer', 'note': ''},
        'FLAG': {'raw': 'true', 'computedValueType': 'boolean', 'note': None},
        'WEIRD': 'not-a-dict',
        'BARE': {'raw': 'x'},
    }
}


def test_list_secrets_strips_values() -> None:
    tool, transport = _doppler(_SECRETS_PAYLOAD)
    result = tool.list_secrets(project='backend', config='prd')
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v3/configs/config/secrets')
    assert sent.params == {
        'project': 'backend',
        'config': 'prd',
        'include_managed_secrets': 'true',
        'include_dynamic_secrets': 'true',
    }
    assert result == {
        'secrets': [
            {'secret_ref': 'secret_1', 'key': 'DB_URL', 'value_type': 'string', 'note': 'primary'},
            {'secret_ref': 'secret_2', 'key': 'PORT', 'value_type': 'integer'},
            {'secret_ref': 'secret_3', 'key': 'FLAG', 'value_type': 'boolean'},
            {'secret_ref': 'secret_4', 'key': 'WEIRD'},
            {'secret_ref': 'secret_5', 'key': 'BARE'},
        ],
        'project': 'backend',
        'config': 'prd',
    }
    assert 'hunter2' not in repr(result)
    assert '5432' not in repr(result)


def test_list_secrets_flags_and_include_values_passthrough() -> None:
    tool, transport = _doppler(_SECRETS_PAYLOAD)
    result = tool.list_secrets(
        project='backend',
        config='prd',
        include_managed_secrets=False,
        include_dynamic_secrets=False,
        include_values=True,
    )
    params = transport.requests[0].params
    assert params['include_managed_secrets'] == 'false'
    assert params['include_dynamic_secrets'] == 'false'
    assert result == _SECRETS_PAYLOAD


@pytest.mark.parametrize('payload', [[], {'secrets': ['A']}, {}])
def test_list_secrets_tolerates_unexpected_shapes(payload: Any) -> None:
    tool, _ = _doppler(payload)
    assert tool.list_secrets(project='p', config='c')['secrets'] == []


def test_get_secret_route_and_params() -> None:
    body = {'name': 'DB_URL', 'value': {'raw': 'r', 'computed': 'c'}}
    tool, transport = _doppler(body)
    assert tool.get_secret(project='p', config='c', name='DB_URL') == body
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v3/configs/config/secret')
    assert sent.params == {'project': 'p', 'config': 'c', 'name': 'DB_URL'}


def test_update_secrets_body_including_deletions() -> None:
    tool, transport = _doppler({'secrets': {}})
    tool.update_secrets(project='p', config='c', secrets={'NEW': 'v', 'OLD': None})
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('POST', f'{_BASE}/v3/configs/config/secrets')
    assert sent.json_body == {'project': 'p', 'config': 'c', 'secrets': {'NEW': 'v', 'OLD': None}}


@pytest.mark.parametrize('fmt', ['json', 'env', 'docker', 'yaml', 'env-no-quotes'])
def test_download_secrets_accepts_documented_formats(fmt: str) -> None:
    # Only the request is pinned: non-JSON formats are a recorded defect (see U06 A report).
    tool, transport = _doppler({'A': '1'})
    tool.download_secrets(project='p', config='c', format=fmt)
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v3/configs/config/secrets/download')
    assert sent.params == {'project': 'p', 'config': 'c', 'format': fmt}


def test_download_secrets_defaults_to_json_and_rejects_unknown_format() -> None:
    tool, transport = _doppler({'A': '1'})
    tool.download_secrets(project='p', config='c')
    assert transport.requests[0].params['format'] == 'json'
    with pytest.raises(ValueError, match='format must be json/env/docker/yaml/env-no-quotes'):
        tool.download_secrets(project='p', config='c', format='toml')
    assert len(transport.requests) == 1


@pytest.mark.parametrize(
    ('tool_name', 'kwargs', 'message'),
    [
        ('list_secrets', {'project': '', 'config': 'c'}, 'project and config are required'),
        ('get_secret', {'project': 'p', 'config': 'c', 'name': ''}, 'project, config, and name'),
        (
            'update_secrets',
            {'project': 'p', 'config': 'c', 'secrets': {}},
            'project, config, and secrets are required',
        ),
        ('download_secrets', {'project': 'p', 'config': ''}, 'project and config are required'),
    ],
)
def test_secret_tools_validate_before_request(
    tool_name: str, kwargs: dict[str, Any], message: str
) -> None:
    tool, transport = _doppler()
    with pytest.raises(ValueError, match=message):
        getattr(tool, tool_name)(**kwargs)
    assert transport.requests == []

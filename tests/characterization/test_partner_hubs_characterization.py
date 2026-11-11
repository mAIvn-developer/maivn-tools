# pyright: strict
"""Characterization tests for the partner-hub connectors.

Covers Composio, Make, n8n, Pipedream, Workato and Zapier.

Security focus: the webhook / trigger tools forward a caller-supplied URL, so
these tests pin that no connector credential is attached to that request, and
that the credentialed API client keeps its auth on the provider API only.
"""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.partner_hubs import (
    ComposioToolSet,
    MakeToolSet,
    N8nToolSet,
    PipedreamToolSet,
    WorkatoToolSet,
    ZapierConnector,
)
from maivn_tools.runtime.errors import NotFoundError
from maivn_tools.testing import MockTransport, json_response

_SECRET = 'sk-partner-secret-value'


def _vals(*values: Any) -> list[Any]:
    return list(values)


def _auth_material(headers: dict[str, str], params: dict[str, Any]) -> list[str]:
    return [*headers.values(), *[str(v) for v in params.values()]]


def _assert_no_secret(transport: MockTransport, index: int) -> None:
    request = transport.requests[index]
    assert not any(_SECRET in value for value in _auth_material(request.headers, request.params))
    assert 'Authorization' not in request.headers


# MARK: Zapier


def test_zapier_builds_one_named_write_tool_per_webhook() -> None:
    transport = MockTransport()
    connector = ZapierConnector(
        webhook_urls={
            'new_lead': 'https://hooks.zapier.test/a',
            'refund': 'https://hooks.zapier.test/b',
        },
        transport=transport,
    )
    tools = connector.tools()
    assert [t.__name__ for t in tools] == ['trigger_new_lead', 'trigger_refund']
    assert [t.__qualname__ for t in tools] == ['trigger_new_lead', 'trigger_refund']
    assert "'new_lead'" in tools[0].__doc__
    assert tools[0].permissions.flags == tools[1].permissions.flags
    assert tools[0].destructive is False


def test_zapier_trigger_posts_payload_or_empty_object_without_credentials() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'status': 'success'}))
    transport.enqueue(json_response({'status': 'success'}, status=202))
    transport.enqueue(json_response({'status': 'success'}))
    connector = ZapierConnector(
        webhook_urls={'hook': 'https://hooks.zapier.test/a'}, transport=transport
    )
    (trigger,) = connector.tools()
    first = trigger({'email': 'a@example.test'})
    second = trigger()
    third = trigger({})
    # U06-D20: the result names the webhook; the catch-hook URL is a secret.
    assert first == {'status': 200, 'webhook': 'hook', 'delivered': True}
    assert second['status'] == 202
    assert third['delivered'] is True
    assert [r.method for r in transport.requests] == ['POST', 'POST', 'POST']
    assert [r.url for r in transport.requests] == ['https://hooks.zapier.test/a'] * 3
    assert [r.json_body for r in transport.requests] == [{'email': 'a@example.test'}, {}, {}]
    assert 'Authorization' not in transport.requests[0].headers


def test_zapier_without_webhooks_has_no_tools_and_copies_the_mapping() -> None:
    assert ZapierConnector().tools() == []
    urls = {'h': 'https://hooks.zapier.test/a'}
    connector = ZapierConnector(webhook_urls=urls, transport=MockTransport())
    urls['later'] = 'https://hooks.zapier.test/b'
    assert [t.__name__ for t in connector.tools()] == ['trigger_h']


# MARK: Composio


def _composio() -> tuple[ComposioToolSet, MockTransport]:
    transport = MockTransport()
    return ComposioToolSet(api_key=_SECRET, transport=transport), transport


def test_composio_requires_api_key_and_sends_it_in_header() -> None:
    with pytest.raises(ValueError, match='api_key'):
        ComposioToolSet(api_key='')
    tool, transport = _composio()
    transport.enqueue(json_response({'items': []}))
    tool.list_apps()
    request = transport.requests[0]
    assert request.url == 'https://backend.composio.dev/api/v1/apps'
    assert request.headers['x-api-key'] == _SECRET


def test_composio_custom_base_url_is_normalized() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'items': []}))
    ComposioToolSet(
        api_key='k', base_url='https://proxy.example.test/api/', transport=transport
    ).list_apps()
    assert transport.requests[0].url == 'https://proxy.example.test/api/v1/apps'


def test_composio_list_apps_summaries_ids_and_raw() -> None:
    tool, transport = _composio()
    apps = [
        {
            'name': 'GitHub',
            'key': 'github',
            'appId': 'app-1',
            'categories': ['dev'],
            'no_auth': False,
        },
        {'key': 'slack', 'id': 'app-2'},
        'junk',
    ]
    transport.enqueue(json_response({'items': apps}))
    transport.enqueue(json_response({'apps': apps[:1]}))
    transport.enqueue(json_response({'data': apps[1:2]}))
    transport.enqueue(json_response({'items': apps}))
    transport.enqueue(json_response({'unexpected': 1}))
    plain = tool.list_apps()
    assert plain['apps'][0] == {
        'app_ref': 'app_1',
        'name': 'GitHub',
        'description': '',
        'categories': ['dev'],
        'no_auth': False,
    }
    assert plain['apps'][1]['name'] == 'slack'
    assert len(plain['apps']) == 2
    assert tool.list_apps(include_ids=True)['apps'][0]['app_id'] == 'app-1'
    with_ids = tool.list_apps(include_ids=True)
    assert with_ids['apps'][0]['app_id'] == 'app-2'
    assert with_ids['apps'][0]['key'] == 'slack'
    assert tool.list_apps(raw=True) == {'items': apps}
    assert tool.list_apps() == {'apps': []}


def test_composio_list_actions_params_summary_and_validation() -> None:
    tool, transport = _composio()
    action = {
        'displayName': 'Create Issue',
        'name': 'GITHUB_CREATE_ISSUE',
        'appName': 'github',
        'id': 'act-1',
        'description': 'd',
    }
    transport.enqueue(json_response({'items': [action, 'junk']}))
    transport.enqueue(json_response({'actions': [{'name': 'X', 'app': 'a'}]}))
    transport.enqueue(json_response({'data': [action]}))
    transport.enqueue(json_response({'raw': True}))
    transport.enqueue(json_response({}))
    result = tool.list_actions(app='github', use_case='file a bug', limit=5, include_ids=True)
    assert transport.requests[0].url == 'https://backend.composio.dev/api/v1/actions'
    assert transport.requests[0].params == {'limit': 5, 'app': 'github', 'useCase': 'file a bug'}
    assert result['actions'] == [
        {
            'action_ref': 'action_1',
            'name': 'Create Issue',
            'app': 'github',
            'description': 'd',
            'action_name': 'GITHUB_CREATE_ISSUE',
            'action_id': 'act-1',
        }
    ]
    fallback = tool.list_actions()
    assert transport.requests[1].params == {'limit': 25}
    assert fallback['actions'] == [
        {'action_ref': 'action_1', 'name': 'X', 'app': 'a', 'description': ''}
    ]
    assert tool.list_actions()['actions'][0]['name'] == 'Create Issue'
    assert tool.list_actions(raw=True) == {'raw': True}
    assert tool.list_actions() == {'actions': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            tool.list_actions(limit=bad)
    assert len(transport.requests) == 5


def test_composio_list_connections_filters_and_summaries() -> None:
    tool, transport = _composio()
    conns = [
        {'appName': 'github', 'status': 'ACTIVE', 'createdAt': 't', 'connectedAccountId': 'ca-1'},
        {'appUniqueId': 'slack', 'id': 'ca-2'},
        {'connectionId': 'ca-3'},
        'junk',
    ]
    transport.enqueue(json_response({'items': conns}))
    transport.enqueue(json_response({'data': conns[:1]}))
    transport.enqueue(json_response({'raw': 1}))
    transport.enqueue(json_response({}))
    result = tool.list_connections(app='github', include_ids=True)
    assert transport.requests[0].url == 'https://backend.composio.dev/api/v1/connectedAccounts'
    assert transport.requests[0].params == {'app': 'github'}
    assert [c.get('connection_id') for c in result['connections']] == ['ca-1', 'ca-2', 'ca-3']
    assert result['connections'][0]['app'] == 'github'
    assert result['connections'][1]['app'] == 'slack'
    assert result['connections'][0]['status'] == 'ACTIVE'
    plain = tool.list_connections()
    assert transport.requests[1].params == {}
    assert 'connection_id' not in plain['connections'][0]
    assert tool.list_connections(raw=True) == {'raw': 1}
    assert tool.list_connections() == {'connections': []}


def test_composio_execute_action_payload_and_id_coercion() -> None:
    tool, transport = _composio()
    for _ in range(5):
        transport.enqueue(json_response({'successful': True}))
    assert tool.execute_action('GITHUB_CREATE_ISSUE', 'ca-1', input={'title': 'x'}) == {
        'successful': True
    }
    tool.execute_action({'action_name': 'A'}, {'connection_id': 'ca-2'})
    tool.execute_action({'meta': {'name': 'nested'}}, [{'junk': 1}, {'id': 'ca-3'}])
    tool.execute_action({'id': 'by-id'}, ({'connectedAccountId': 'ca-4'},))
    tool.execute_action('A', 'ca-5')
    got = [
        (r.method, r.url.removeprefix('https://backend.composio.dev/api'), r.json_body)
        for r in transport.requests
    ]
    assert got == [
        (
            'POST',
            '/v1/actions/GITHUB_CREATE_ISSUE/execute',
            {'connectedAccountId': 'ca-1', 'input': {'title': 'x'}},
        ),
        ('POST', '/v1/actions/A/execute', {'connectedAccountId': 'ca-2', 'input': {}}),
        ('POST', '/v1/actions/nested/execute', {'connectedAccountId': 'ca-3', 'input': {}}),
        ('POST', '/v1/actions/by-id/execute', {'connectedAccountId': 'ca-4', 'input': {}}),
        ('POST', '/v1/actions/A/execute', {'connectedAccountId': 'ca-5', 'input': {}}),
    ]


def test_composio_execute_action_rejects_unresolvable_or_blank_ids() -> None:
    tool, transport = _composio()
    for action, conn in _vals(
        (123, 'ca'),
        ({'x': 1}, 'ca'),
        ({'a': {'b': 1}}, 'ca'),
        ('A', {'x': 1}),
        ('A', None),
        ([], 'ca'),
    ):
        with pytest.raises(ValueError):
            tool.execute_action(action, conn)
    with pytest.raises(ValueError, match='action_name must be a non-empty string'):
        tool.execute_action('', 'ca')
    with pytest.raises(ValueError, match='connected_account_id must be a non-empty string'):
        tool.execute_action('A', '')
    assert transport.requests == []


def test_composio_provider_errors_surface_as_typed_errors() -> None:
    tool, transport = _composio()
    transport.enqueue(json_response({'error': 'nope'}, status=404))
    with pytest.raises(NotFoundError):
        tool.execute_action('MISSING', 'ca-1')


# MARK: Make


def _make() -> tuple[MakeToolSet, MockTransport]:
    transport = MockTransport()
    return MakeToolSet(
        api_token=_SECRET, base_url='https://eu1.make.test/api/v2/', transport=transport
    ), transport


def test_make_constructor_validation_and_auth_scheme() -> None:
    with pytest.raises(ValueError, match='api_token'):
        MakeToolSet(api_token='', base_url='https://x')
    with pytest.raises(ValueError, match='base_url'):
        MakeToolSet(api_token='t', base_url='')
    tool, transport = _make()
    transport.enqueue(json_response({'scenarios': []}))
    tool.list_scenarios(team_id=1)
    assert transport.requests[0].headers['Authorization'] == f'Token {_SECRET}'
    assert transport.requests[0].url == 'https://eu1.make.test/api/v2/scenarios'


def test_make_list_scenarios_scoping_params_and_summary() -> None:
    tool, transport = _make()
    scenario = {
        'id': 11,
        'teamId': 3,
        'name': 'Sync',
        'isActive': True,
        'scheduling': {'type': 'indefinitely'},
        'lastEdit': 't',
    }
    transport.enqueue(json_response({'scenarios': [scenario, 'junk'], 'pg': {'last': 1}}))
    transport.enqueue(json_response({'data': [{'name': 'x', 'scheduling': 'oops'}]}))
    transport.enqueue(json_response({'raw': True}))
    result = tool.list_scenarios(team_id=3, limit=10, offset=20, include_ids=True)
    assert transport.requests[0].params == {'pg[limit]': 10, 'pg[offset]': 20, 'teamId': 3}
    assert result == {
        'scenarios': [
            {
                'scenario_ref': 'scenario_1',
                'name': 'Sync',
                'is_active': True,
                'scheduling': 'indefinitely',
                'last_edit': 't',
                'scenario_id': 11,
                'team_id': 3,
            }
        ],
        'pg': {'last': 1},
    }
    org = tool.list_scenarios(organization_id=9)
    assert transport.requests[1].params == {'pg[limit]': 25, 'pg[offset]': 0, 'organizationId': 9}
    assert org['scenarios'][0]['scheduling'] == ''
    assert org['pg'] is None
    assert tool.list_scenarios(team_id=1, organization_id=2, raw=True) == {'raw': True}
    assert transport.requests[2].params['teamId'] == 1
    assert transport.requests[2].params['organizationId'] == 2


def test_make_list_scenarios_validation() -> None:
    tool, transport = _make()
    with pytest.raises(ValueError, match='either team_id or organization_id'):
        tool.list_scenarios()
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            tool.list_scenarios(team_id=1, limit=bad)
    assert transport.requests == []


def test_make_get_scenario_unwraps_resource_and_coerces_ids() -> None:
    tool, transport = _make()
    transport.enqueue(json_response({'scenario': {'id': 5, 'name': 'S'}}))
    transport.enqueue(json_response({'id': 6, 'name': 'bare'}))
    transport.enqueue(json_response({'scenario': 'odd'}))
    transport.enqueue(json_response({'id': 8}))
    assert tool.get_scenario(5) == {'id': 5, 'name': 'S'}
    assert tool.get_scenario('6') == {'id': 6, 'name': 'bare'}
    assert tool.get_scenario({'scenario_id': '7'}) == {'scenario': 'odd'}
    tool.get_scenario([{'junk': 'x'}, {'id': 8}])
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['5', '6', '7', '8']


def test_make_get_scenario_rejects_bad_ids() -> None:
    tool, transport = _make()
    for bad in _vals('abc', {'id': 'abc'}, {'nested': {'id': 'zzz'}}, [], 1.5, None):
        with pytest.raises(ValueError):
            tool.get_scenario(bad)
    assert transport.requests == []


def test_make_get_scenario_finds_nested_ids() -> None:
    tool, transport = _make()
    transport.enqueue(json_response({'id': 1}))
    tool.get_scenario({'wrapper': {'id': 42}})
    assert transport.requests[0].url.endswith('/scenarios/42')


def test_make_list_executions_logs_endpoint_and_summary() -> None:
    tool, transport = _make()
    log = {'id': 'x1', 'teamId': 2, 'status': 1, 'timestamp': 't', 'operations': 3, 'transfer': 10}
    transport.enqueue(json_response({'scenarioLogs': [log, 'junk'], 'pg': {'p': 1}}))
    transport.enqueue(json_response({'scenarioLogs': [log]}))
    transport.enqueue(json_response({'raw': 1}))
    transport.enqueue(json_response({}))
    result = tool.list_executions({'scenario_id': 77}, limit=5, offset=10, include_ids=True)
    assert transport.requests[0].url == 'https://eu1.make.test/api/v2/scenarios/77/logs'
    assert transport.requests[0].params == {'pg[limit]': 5, 'pg[offset]': 10}
    assert result['executions'] == [
        {
            'execution_ref': 'execution_1',
            'status': 1,
            'started_at': 't',
            'operations': 3,
            'data_transfer': 10,
            'execution_id': 'x1',
            'team_id': 2,
        }
    ]
    assert result['pg'] == {'p': 1}
    assert 'execution_id' not in tool.list_executions(77)['executions'][0]
    assert tool.list_executions(77, raw=True) == {'raw': 1}
    assert tool.list_executions(77)['executions'] == []
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            tool.list_executions(77, limit=bad)


def test_make_trigger_webhook_posts_payload_without_make_credentials() -> None:
    tool, transport = _make()
    transport.enqueue(json_response({'ok': 1}, status=202))
    transport.enqueue(json_response({'ok': 1}))
    result = tool.trigger_webhook('https://hook.eu1.make.com/abc', {'order': 1})
    assert result == {'status': 202, 'delivered': True}
    tool.trigger_webhook('https://hook.eu1.make.com/abc')
    assert transport.requests[0].method == 'POST'
    assert transport.requests[0].url == 'https://hook.eu1.make.com/abc'
    assert transport.requests[0].json_body == {'order': 1}
    assert transport.requests[1].json_body == {}
    _assert_no_secret(transport, 0)
    with pytest.raises(ValueError, match='webhook_url'):
        tool.trigger_webhook('')


# MARK: n8n


def _n8n() -> tuple[N8nToolSet, MockTransport]:
    transport = MockTransport()
    return N8nToolSet(
        base_url='https://n8n.example.test/', api_key=_SECRET, transport=transport
    ), transport


def test_n8n_constructor_and_auth_header() -> None:
    with pytest.raises(ValueError, match='base_url'):
        N8nToolSet(base_url='', api_key='k')
    with pytest.raises(ValueError, match='api_key'):
        N8nToolSet(base_url='https://x', api_key='')
    tool, transport = _n8n()
    transport.enqueue(json_response({'data': []}))
    tool.list_workflows()
    assert transport.requests[0].url == 'https://n8n.example.test/api/v1/workflows'
    assert transport.requests[0].headers['X-N8N-API-KEY'] == _SECRET


def test_n8n_list_workflows_params_summary_and_validation() -> None:
    tool, transport = _n8n()
    workflow = {
        'id': 'wf1',
        'name': 'Daily',
        'active': True,
        'tags': [{'name': 'ops'}, 'junk', {'id': 1}],
        'updatedAt': 't',
    }
    transport.enqueue(json_response({'data': [workflow, 'junk'], 'nextCursor': 'c2'}))
    transport.enqueue(json_response({'data': [{'name': 'x', 'tags': 'bad'}]}))
    transport.enqueue(json_response({'data': 'not-a-list'}))
    transport.enqueue(json_response({'raw': 1}))
    result = tool.list_workflows(active=False, limit=10, cursor='c1', include_ids=True)
    assert transport.requests[0].params == {'limit': 10, 'active': 'false', 'cursor': 'c1'}
    assert result == {
        'workflows': [
            {
                'workflow_ref': 'workflow_1',
                'name': 'Daily',
                'active': True,
                'tags': ['ops', ''],
                'updated_at': 't',
                'workflow_id': 'wf1',
            }
        ],
        'next_cursor': 'c2',
    }
    plain = tool.list_workflows(active=True)
    assert transport.requests[1].params == {'limit': 25, 'active': 'true'}
    assert plain['workflows'][0]['tags'] == []
    assert plain['next_cursor'] is None
    assert tool.list_workflows()['workflows'] == []
    assert tool.list_workflows(raw=True) == {'raw': 1}
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            tool.list_workflows(limit=bad)


def test_n8n_get_and_activate_workflow_resolve_ids() -> None:
    tool, transport = _n8n()
    for _ in range(5):
        transport.enqueue(json_response({'id': 'wf'}))
    tool.get_workflow('wf1')
    tool.get_workflow(7)
    tool.get_workflow({'workflow_id': 'wf3'})
    tool.activate_workflow({'id': 9})
    tool.activate_workflow([{'x': 1}, {'workflow_id': 'wf5'}], active=False)
    got = [
        (r.method, r.url.removeprefix('https://n8n.example.test/api/v1'))
        for r in transport.requests
    ]
    assert got == [
        ('GET', '/workflows/wf1'),
        ('GET', '/workflows/7'),
        ('GET', '/workflows/wf3'),
        ('POST', '/workflows/9/activate'),
        ('POST', '/workflows/wf5/deactivate'),
    ]


def test_n8n_workflow_id_validation() -> None:
    tool, transport = _n8n()
    for bad in _vals('', {'x': 1}, None, 1.5, {'nested': {'k': 1}}, [], [{'x': 1}]):
        with pytest.raises(ValueError):
            tool.get_workflow(bad)
    with pytest.raises(ValueError, match='workflow_id must be a non-empty string'):
        tool.activate_workflow('')
    assert transport.requests == []


def test_n8n_nested_workflow_id_is_found() -> None:
    tool, transport = _n8n()
    transport.enqueue(json_response({}))
    tool.get_workflow({'wrapper': {'id': 'deep'}})
    assert transport.requests[0].url.endswith('/workflows/deep')


def test_n8n_list_executions_filters_summary_and_validation() -> None:
    tool, transport = _n8n()
    execution = {
        'id': 31,
        'workflowId': 'wf1',
        'status': 'success',
        'mode': 'trigger',
        'startedAt': 's',
        'stoppedAt': 'e',
        'finished': True,
    }
    stopped_no_status = {'stoppedAt': 'e'}
    transport.enqueue(
        json_response({'data': [execution, stopped_no_status, {}, 'junk'], 'nextCursor': 'n'})
    )
    transport.enqueue(json_response({'data': None}))
    transport.enqueue(json_response({'data': [execution]}))
    transport.enqueue(json_response({'raw': 1}))
    result = tool.list_executions(
        workflow_id='wf1', status='error', limit=5, cursor='c', include_ids=True
    )
    assert transport.requests[0].url == 'https://n8n.example.test/api/v1/executions'
    assert transport.requests[0].params == {
        'limit': 5,
        'workflowId': 'wf1',
        'status': 'error',
        'cursor': 'c',
    }
    assert [e['status'] for e in result['executions']] == ['success', 'error', '']
    assert result['executions'][0]['execution_id'] == 31
    assert result['executions'][0]['workflow_id'] == 'wf1'
    assert result['next_cursor'] == 'n'
    assert tool.list_executions()['executions'] == []
    assert transport.requests[1].params == {'limit': 25}
    plain = tool.list_executions()
    assert 'execution_id' not in plain['executions'][0]
    assert 'workflow_id' not in plain['executions'][0]
    assert tool.list_executions(raw=True) == {'raw': 1}


def test_n8n_list_executions_validation() -> None:
    tool, transport = _n8n()
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            tool.list_executions(limit=bad)
    with pytest.raises(ValueError, match='canceled, error, success, waiting'):
        tool.list_executions(status='running')
    assert transport.requests == []


def test_n8n_trigger_webhook_posts_without_api_key() -> None:
    tool, transport = _n8n()
    transport.enqueue(json_response({}, status=201))
    transport.enqueue(json_response({}))
    assert tool.trigger_webhook('https://n8n.example.test/webhook/abc', {'a': 1}) == {
        'status': 201,
        'delivered': True,
    }
    tool.trigger_webhook('https://n8n.example.test/webhook/abc')
    assert transport.requests[0].json_body == {'a': 1}
    assert transport.requests[1].json_body == {}
    assert 'X-N8N-API-KEY' not in transport.requests[0].headers
    _assert_no_secret(transport, 0)
    with pytest.raises(ValueError, match='webhook_url'):
        tool.trigger_webhook('')


# MARK: Pipedream


def _pipedream() -> tuple[PipedreamToolSet, MockTransport]:
    transport = MockTransport()
    return PipedreamToolSet(api_token=_SECRET, transport=transport), transport


def test_pipedream_constructor_and_get_workflow() -> None:
    with pytest.raises(ValueError, match='api_token'):
        PipedreamToolSet(api_token='')
    tool, transport = _pipedream()
    transport.enqueue(json_response({'id': 'p_1'}))
    transport.enqueue(json_response({'id': 'p_2'}))
    transport.enqueue(json_response({'id': 'p_3'}))
    assert tool.get_workflow('p_1') == {'id': 'p_1'}
    tool.get_workflow({'workflow_id': 'p_2'}, org_id='o_9')
    tool.get_workflow([{'junk': 1}, {'id': 'p_3'}])
    assert transport.requests[0].url == 'https://api.pipedream.com/v1/workflows/p_1'
    assert transport.requests[0].headers['Authorization'] == f'Bearer {_SECRET}'
    assert transport.requests[0].params == {}
    assert transport.requests[1].params == {'org_id': 'o_9'}
    assert transport.requests[2].url.endswith('/workflows/p_3')


def test_pipedream_custom_base_url() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    PipedreamToolSet(
        api_token='t', base_url='https://pd.example.test/v1', transport=transport
    ).get_workflow('w')
    assert transport.requests[0].url == 'https://pd.example.test/v1/workflows/w'


def test_pipedream_workflow_id_validation() -> None:
    tool, transport = _pipedream()
    for bad in _vals('', 42, {'x': 1}, None, [], {'nested': {'k': 1}}):
        with pytest.raises(ValueError):
            tool.get_workflow(bad)
    assert transport.requests == []


def test_pipedream_nested_id_resolution() -> None:
    tool, transport = _pipedream()
    transport.enqueue(json_response({}))
    tool.get_workflow({'wrap': {'workflow_id': 'deep'}})
    assert transport.requests[0].url.endswith('/workflows/deep')


def test_pipedream_invoke_http_trigger_without_credentials() -> None:
    tool, transport = _pipedream()
    transport.enqueue(json_response({}, status=202))
    transport.enqueue(json_response({}))
    assert tool.invoke_http_trigger('https://eo123.m.pipedream.net/', {'k': 'v'}) == {
        'status': 202,
        'delivered': True,
    }
    tool.invoke_http_trigger('https://eo123.m.pipedream.net/')
    assert transport.requests[0].method == 'POST'
    assert transport.requests[0].json_body == {'k': 'v'}
    assert transport.requests[1].json_body == {}
    _assert_no_secret(transport, 0)
    with pytest.raises(ValueError, match='trigger_url'):
        tool.invoke_http_trigger('')


# MARK: Workato


def _workato() -> tuple[WorkatoToolSet, MockTransport]:
    transport = MockTransport()
    return WorkatoToolSet(api_token=_SECRET, transport=transport), transport


def test_workato_constructor_and_list_recipes_summary() -> None:
    with pytest.raises(ValueError, match='api_token'):
        WorkatoToolSet(api_token='')
    tool, transport = _workato()
    recipe = {
        'id': 5,
        'name': 'Lead sync',
        'running': True,
        'stopped_cause': None,
        'last_run_at': 'r',
        'created_at': 'c',
    }
    transport.enqueue(json_response([recipe, 'junk']))
    transport.enqueue(json_response({'items': [recipe]}))
    transport.enqueue(json_response({'data': [recipe]}))
    transport.enqueue(json_response({'other': 1}))
    transport.enqueue(json_response({'raw': 1}))
    result = tool.list_recipes(page=2, per_page=10, include_ids=True)
    assert transport.requests[0].url == 'https://www.workato.com/api/recipes'
    assert transport.requests[0].params == {'page': 2, 'per_page': 10}
    assert transport.requests[0].headers['Authorization'] == f'Bearer {_SECRET}'
    assert result == {
        'recipes': [
            {
                'recipe_ref': 'recipe_1',
                'name': 'Lead sync',
                'running': True,
                'stopped_cause': None,
                'last_run_at': 'r',
                'created_at': 'c',
                'recipe_id': 5,
            }
        ]
    }
    assert 'recipe_id' not in tool.list_recipes()['recipes'][0]
    assert tool.list_recipes()['recipes'][0]['name'] == 'Lead sync'
    assert tool.list_recipes() == {'recipes': []}
    assert tool.list_recipes(raw=True) == {'raw': 1}


def test_workato_list_recipes_validation_and_base_url() -> None:
    tool, transport = _workato()
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            tool.list_recipes(per_page=bad)
    assert transport.requests == []
    custom = MockTransport()
    custom.enqueue(json_response([]))
    WorkatoToolSet(
        api_token='t', base_url='https://app.eu.workato.test/api/', transport=custom
    ).list_recipes()
    assert custom.requests[0].url == 'https://app.eu.workato.test/api/recipes'


def test_workato_list_jobs_cursor_status_and_summary() -> None:
    tool, transport = _workato()
    job = {
        'id': 'j1',
        'job_handle': 'h',
        'status': 'failed',
        'created_at': 'c',
        'completed_at': 'e',
        'error': 'boom',
    }
    transport.enqueue(json_response({'items': [job, 'junk']}))
    transport.enqueue(json_response([{'status': 'pending', 'started_at': 's'}]))
    transport.enqueue(json_response({'data': [job]}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({'raw': 1}))
    result = tool.list_jobs(
        {'recipe_id': '12'}, offset_job_id='j0', prev=True, status='failed', include_ids=True
    )
    assert transport.requests[0].url == 'https://www.workato.com/api/recipes/12/jobs'
    assert transport.requests[0].params == {'offset_job_id': 'j0', 'prev': True, 'status': 'failed'}
    assert result['jobs'] == [
        {
            'job_ref': 'job_1',
            'status': 'failed',
            'started_at': 'c',
            'completed_at': 'e',
            'error': 'boom',
            'job_id': 'j1',
            'job_handle': 'h',
        }
    ]
    plain = tool.list_jobs(12)
    assert transport.requests[1].params == {}
    assert plain['jobs'][0]['started_at'] == 's'
    assert 'job_id' not in plain['jobs'][0]
    assert tool.list_jobs(12)['jobs'][0]['job_ref'] == 'job_1'
    assert tool.list_jobs(12) == {'jobs': []}
    assert tool.list_jobs(12, raw=True) == {'raw': 1}


def test_workato_list_jobs_validation_and_id_coercion() -> None:
    tool, transport = _workato()
    for status in ('done', 'running'):
        with pytest.raises(ValueError, match='status must be one of succeeded, failed, pending'):
            tool.list_jobs(1, status=status)
    for bad in _vals('abc', {'recipe_id': 'abc'}, [], 2.5, None, {'k': {'id': 'x'}}):
        with pytest.raises(ValueError):
            tool.list_jobs(bad)
    assert transport.requests == []
    transport.enqueue(json_response([]))
    transport.enqueue(json_response([]))
    tool.list_jobs({'wrap': {'id': 77}})
    tool.list_jobs([{'x': 'y'}, {'id': 78}])
    assert [r.url.rsplit('/', 2)[1] for r in transport.requests] == ['77', '78']


def test_workato_run_recipe_trigger_without_credentials() -> None:
    tool, transport = _workato()
    transport.enqueue(json_response({}, status=200))
    transport.enqueue(json_response({}))
    assert tool.run_recipe_trigger('https://apim.workato.com/trigger', {'x': 1}) == {
        'status': 200,
        'delivered': True,
    }
    tool.run_recipe_trigger('https://apim.workato.com/trigger')
    assert transport.requests[0].url == 'https://apim.workato.com/trigger'
    assert transport.requests[0].json_body == {'x': 1}
    assert transport.requests[1].json_body == {}
    _assert_no_secret(transport, 0)
    with pytest.raises(ValueError, match='trigger_url'):
        tool.run_recipe_trigger('')

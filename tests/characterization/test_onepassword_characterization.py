# pyright: strict
"""Characterization tests for the 1Password Connect connector.

Pins bearer auth, every route, id resolution from strings and dicts, and that
the list views return metadata only (never field values).
"""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.onepassword import OnePasswordToolSet
from maivn_tools.runtime import AuthError
from maivn_tools.testing import MockTransport, json_response, text_response

_TOKEN = 'eyJ-fake-connect-token-for-tests'
_BASE = 'https://op-connect.example.test:8443'
_VAULT = 'vlt-ytrewq'
_ITEM = 'itm-qwerty'


def _op(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = OnePasswordToolSet(base_url=f'{_BASE}/', access_token=_TOKEN, transport=transport)
    return tool, transport


# MARK: Construction and auth


@pytest.mark.parametrize(
    'kwargs',
    [{'base_url': '', 'access_token': _TOKEN}, {'base_url': _BASE, 'access_token': ''}],
)
def test_constructor_requires_base_url_and_token(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match='base_url and access_token are required'):
        OnePasswordToolSet(**kwargs)


def test_bearer_auth_and_headers() -> None:
    tool, transport = _op([])
    tool.list_vaults()
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v1/vaults')
    assert sent.headers['Authorization'] == f'Bearer {_TOKEN}'
    assert sent.headers['Accept'] == 'application/json'
    assert sent.headers['Content-Type'] == 'application/json'
    assert tool.client is not None


def test_errors_do_not_echo_the_token() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('{"status":401,"message":"Invalid token"}', status=401))
    tool = OnePasswordToolSet(base_url=_BASE, access_token=_TOKEN, transport=transport)
    with pytest.raises(AuthError) as caught:
        tool.get_vault(_VAULT)
    assert _TOKEN not in str(caught.value)
    assert _TOKEN not in repr(caught.value.detail)


# MARK: Vaults


def test_list_vaults_summaries() -> None:
    payload = [
        {
            'id': _VAULT,
            'name': 'Engineering',
            'description': 'Shared creds',
            'type': 'USER_CREATED',
            'items': 12,
        },
        {'id': 'v2'},
        'junk',
    ]
    tool, _ = _op(payload, payload)
    assert tool.list_vaults() == {
        'vaults': [
            {
                'vault_ref': 'vault_1',
                'name': 'Engineering',
                'description': 'Shared creds',
                'type': 'USER_CREATED',
                'item_count': 12,
            },
            {'vault_ref': 'vault_2', 'name': '', 'description': '', 'type': '', 'item_count': 0},
        ]
    }
    with_ids = tool.list_vaults(include_ids=True)
    assert [v['vault_id'] for v in with_ids['vaults']] == [_VAULT, 'v2']


@pytest.mark.parametrize('payload', [{'vaults': []}, 'x', None])
def test_list_vaults_non_list_payload(payload: Any) -> None:
    tool, _ = _op(payload)
    assert tool.list_vaults() == {'vaults': []}


def test_get_vault_route_and_validation() -> None:
    tool, transport = _op({'id': _VAULT})
    assert tool.get_vault(_VAULT) == {'id': _VAULT}
    assert transport.requests[0].url == f'{_BASE}/v1/vaults/{_VAULT}'
    with pytest.raises(ValueError, match='vault_id is required'):
        tool.get_vault('')
    assert len(transport.requests) == 1


# MARK: Items


_ITEMS: list[Any] = [
    {
        'id': _ITEM,
        'title': 'Prod DB',
        'category': 'DATABASE',
        'tags': ['prod'],
        'updatedAt': '2026-09-30T10:00:00Z',
        'urls': [{'href': 'https://db.example.test', 'primary': True}, {'href': 'x'}],
        'vault': {'id': _VAULT},
        'fields': [{'id': 'password', 'value': 'hunter2'}],
    },
    {'id': 'i2', 'title': 'Note', 'tags': None, 'urls': ['bad'], 'vault': 'bad'},
    {'id': 'i3', 'urls': [{'href': 'https://only.example.test'}]},
    {'id': 'i4', 'urls': []},
    3,
]


def test_list_items_metadata_only() -> None:
    tool, transport = _op(_ITEMS)
    result = tool.list_items(_VAULT)
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v1/vaults/{_VAULT}/items')
    assert sent.params == {}
    assert result == {
        'items': [
            {
                'item_ref': 'item_1',
                'title': 'Prod DB',
                'category': 'DATABASE',
                'tags': ['prod'],
                'updated_at': '2026-09-30T10:00:00Z',
                'primary_url': 'https://db.example.test',
            },
            {'item_ref': 'item_2', 'title': 'Note', 'category': '', 'tags': [], 'updated_at': ''},
            {
                'item_ref': 'item_3',
                'title': '',
                'category': '',
                'tags': [],
                'updated_at': '',
                'primary_url': 'https://only.example.test',
            },
            {'item_ref': 'item_4', 'title': '', 'category': '', 'tags': [], 'updated_at': ''},
        ],
        'vault_id': _VAULT,
    }
    assert 'hunter2' not in repr(result)


def test_list_items_filter_ids_and_vault_dict() -> None:
    tool, transport = _op(_ITEMS)
    result = tool.list_items(
        {'vault_id': _VAULT, 'id': 'ignored'}, filter='title eq "Prod DB"', include_ids=True
    )
    assert transport.requests[0].url == f'{_BASE}/v1/vaults/{_VAULT}/items'
    assert transport.requests[0].params == {'filter': 'title eq "Prod DB"'}
    assert result['vault_id'] == _VAULT
    first, second, third, _fourth = result['items']
    assert (first['item_id'], first['vault_id']) == (_ITEM, _VAULT)
    assert second['item_id'] == 'i2'
    assert 'vault_id' not in second
    assert third['item_id'] == 'i3'


def test_get_item_and_files_routes_with_dict_ids() -> None:
    tool, transport = _op({'id': _ITEM}, [{'id': 'f1'}])
    assert tool.get_item(vault_id={'id': _VAULT}, item_id={'item_id': _ITEM}) == {'id': _ITEM}
    assert tool.get_item_files(vault_id=_VAULT, item_id={'id': _ITEM}) == [{'id': 'f1'}]
    get, files = transport.requests
    assert (get.method, get.url) == ('GET', f'{_BASE}/v1/vaults/{_VAULT}/items/{_ITEM}')
    assert files.url == f'{_BASE}/v1/vaults/{_VAULT}/items/{_ITEM}/files'


def test_item_writes() -> None:
    item: dict[str, Any] = {'title': 'API key', 'category': 'API_CREDENTIAL', 'fields': []}
    ops = [{'op': 'replace', 'path': '/title', 'value': 'Renamed'}]
    tool, transport = _op({'id': 'new'}, {'id': _ITEM}, {'id': _ITEM})
    assert tool.create_item(_VAULT, item=item) == {'id': 'new'}
    tool.update_item(vault_id=_VAULT, item_id=_ITEM, item=item)
    tool.patch_item(vault_id=_VAULT, item_id=_ITEM, ops=ops)
    create, update, patch = transport.requests
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{_BASE}/v1/vaults/{_VAULT}/items',
        item,
    )
    assert (update.method, update.url, update.json_body) == (
        'PUT',
        f'{_BASE}/v1/vaults/{_VAULT}/items/{_ITEM}',
        item,
    )
    assert (patch.method, patch.url, patch.json_body) == (
        'PATCH',
        f'{_BASE}/v1/vaults/{_VAULT}/items/{_ITEM}',
        ops,
    )


def test_delete_item_reports_status() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('', status=204))
    tool = OnePasswordToolSet(base_url=_BASE, access_token=_TOKEN, transport=transport)
    assert tool.delete_item(vault_id=_VAULT, item_id={'id': _ITEM}) == {
        'item_id': _ITEM,
        'deleted': True,
        'status': 204,
    }
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('DELETE', f'{_BASE}/v1/vaults/{_VAULT}/items/{_ITEM}')


def test_heartbeat() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('.', status=200))
    tool = OnePasswordToolSet(base_url=_BASE, access_token=_TOKEN, transport=transport)
    assert tool.get_heartbeat() == {'status': 200, 'alive': True}
    assert transport.requests[0].url == f'{_BASE}/heartbeat'


@pytest.mark.parametrize('bad', ['', {}, {'id': ''}, {'vault_id': 5}, None, ['v']])
def test_unresolvable_vault_ids_raise_before_request(bad: Any) -> None:
    tool, transport = _op()
    with pytest.raises(ValueError, match='expected a vault id string'):
        tool.list_items(bad)
    with pytest.raises(ValueError, match='expected a vault id string'):
        tool.create_item(bad, item={'title': 't'})
    assert transport.requests == []


@pytest.mark.parametrize('bad', ['', {}, {'item_id': ''}, 0])
def test_unresolvable_item_ids_raise_before_request(bad: Any) -> None:
    tool, transport = _op()
    with pytest.raises(ValueError, match='expected an item id string'):
        tool.get_item(vault_id=_VAULT, item_id=bad)
    with pytest.raises(ValueError, match='expected an item id string'):
        tool.delete_item(vault_id=_VAULT, item_id=bad)
    assert transport.requests == []


def test_empty_item_and_ops_are_rejected() -> None:
    tool, transport = _op()
    with pytest.raises(ValueError, match='item is required'):
        tool.create_item(_VAULT, item={})
    with pytest.raises(ValueError, match='item is required'):
        tool.update_item(vault_id=_VAULT, item_id=_ITEM, item={})
    with pytest.raises(ValueError, match='ops is required'):
        tool.patch_item(vault_id=_VAULT, item_id=_ITEM, ops=[])
    assert transport.requests == []

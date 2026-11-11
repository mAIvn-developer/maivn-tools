# pyright: strict
"""Characterization tests for the Zendesk connector (U06 child B)."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.zendesk import ZendeskToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://acme.zendesk.com/api/v2'


def _zd(*bodies: Any) -> tuple[ZendeskToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        ZendeskToolSet(
            subdomain='acme', email='agent@example.test', api_token='tok-fake', transport=transport
        ),
        transport,
    )


# MARK: - Construction


def test_basic_auth_uses_token_suffix_and_subdomain_url() -> None:
    zd, transport = _zd({'user': {}})
    zd.get_user(7)
    request = transport.requests[0]
    assert request.url == f'{BASE}/users/7.json'
    expected = base64.b64encode(b'agent@example.test/token:tok-fake').decode()
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert zd.client.auth is not None


def test_constructor_validation_and_base_url_override() -> None:
    with pytest.raises(ValueError, match='Either subdomain or base_url is required'):
        ZendeskToolSet(email='a@example.test', api_token='t')
    with pytest.raises(ValueError, match='email is required'):
        ZendeskToolSet(subdomain='acme', email='', api_token='t')
    with pytest.raises(ValueError, match='api_token is required'):
        ZendeskToolSet(subdomain='acme', email='a@example.test', api_token='')
    transport = MockTransport()
    transport.enqueue(json_response({}))
    zd = ZendeskToolSet(
        email='a@example.test', api_token='t', base_url='https://sandbox.test/', transport=transport
    )
    zd.get_user(1)
    assert transport.requests[0].url == 'https://sandbox.test/api/v2/users/1.json'


# MARK: - Tickets


def test_search_tickets_filters_non_tickets_and_reports_cursors() -> None:
    zd, transport = _zd(
        {
            'results': [
                {
                    'id': 1,
                    'result_type': 'ticket',
                    'subject': 'Broken',
                    'status': 'open',
                    'priority': 'high',
                    'requester_id': 9,
                    'updated_at': 'u',
                    'tags': ['a'],
                },
                {'id': 2, 'result_type': 'user'},
                'junk',
                {'id': 3, 'type': 'ticket', 'tags': None},
                {'id': 4},
            ],
            'next_page': 'n',
            'previous_page': None,
            'count': 5,
        }
    )
    result = zd.search_tickets(
        'status:open', sort_by='created_at', sort_order='asc', page=2, per_page=5, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/search.json'
    assert request.params == {
        'query': 'status:open',
        'page': 2,
        'per_page': 5,
        'sort_order': 'asc',
        'sort_by': 'created_at',
    }
    assert [t['ticket_id'] for t in result['tickets']] == [1, 3, 4]
    assert [t['ticket_ref'] for t in result['tickets']] == ['ticket_1', 'ticket_2', 'ticket_3']
    assert result['tickets'][0] == {
        'ticket_ref': 'ticket_1',
        'subject': 'Broken',
        'status': 'open',
        'priority': 'high',
        'requester_id': 9,
        'updated_at': 'u',
        'tags': ['a'],
        'ticket_id': 1,
    }
    assert result['tickets'][1]['tags'] == []
    assert (result['next_page'], result['previous_page'], result['count']) == ('n', None, 5)


def test_search_tickets_defaults_raw_mode_and_validation() -> None:
    zd, transport = _zd({'results': [{'id': 1}]}, {'results': [], 'raw': 1}, {'results': []})
    summary = zd.search_tickets('x')
    assert transport.requests[0].params == {
        'query': 'x',
        'page': 1,
        'per_page': 25,
        'sort_order': 'desc',
        'sort_by': 'updated_at',
    }
    assert 'ticket_id' not in summary['tickets'][0]
    assert zd.search_tickets('x', include_metadata=False) == {'results': [], 'raw': 1}
    zd.search_tickets('x', sort_by=None)
    assert 'sort_by' not in transport.requests[2].params
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        zd.search_tickets('')
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            zd.search_tickets('x', per_page=bad)


def test_list_tickets_modes() -> None:
    zd, transport = _zd({'tickets': [{'id': 5, 'subject': 's'}], 'count': 1}, {'tickets': []})
    result = zd.list_tickets(
        sort_by='updated_at', sort_order='desc', page=3, per_page=7, include_ids=True
    )
    assert transport.requests[0].url == f'{BASE}/tickets.json'
    assert transport.requests[0].params == {
        'sort_by': 'updated_at',
        'sort_order': 'desc',
        'page': 3,
        'per_page': 7,
    }
    assert result['tickets'][0]['ticket_id'] == 5
    assert result['count'] == 1
    assert zd.list_tickets(include_metadata=False) == {'tickets': []}
    assert transport.requests[1].params == {
        'sort_by': 'id',
        'sort_order': 'asc',
        'page': 1,
        'per_page': 25,
    }
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            zd.list_tickets(per_page=bad)


def test_summaries_skip_non_dict_entries() -> None:
    zd, _ = _zd({'tickets': ['junk', {'id': 2}]}, {'tickets': None})
    assert [t['ticket_ref'] for t in zd.list_tickets()['tickets']] == ['ticket_1']
    assert zd.list_tickets() == {'tickets': []}


def test_get_create_update_ticket() -> None:
    zd, transport = _zd({'ticket': {}}, {'ticket': {}}, {'ticket': {}}, {'ticket': {}})
    zd.get_ticket({'ticket_id': '12'})
    zd.create_ticket(
        'Subject',
        'Body',
        requester_email='r@example.test',
        priority='urgent',
        tags=['x', 'y'],
        extra_fields={'type': 'incident'},
    )
    zd.create_ticket('Subject', 'Body')
    zd.update_ticket(12, {'status': 'solved'})
    get, create, bare, update = transport.requests
    assert get.url == f'{BASE}/tickets/12.json'
    assert (create.method, create.url) == ('POST', f'{BASE}/tickets.json')
    assert create.json_body == {
        'ticket': {
            'subject': 'Subject',
            'comment': {'body': 'Body'},
            'requester': {'email': 'r@example.test'},
            'priority': 'urgent',
            'tags': ['x', 'y'],
            'type': 'incident',
        }
    }
    assert bare.json_body == {'ticket': {'subject': 'Subject', 'comment': {'body': 'Body'}}}
    assert (update.method, update.url, update.json_body) == (
        'PUT',
        f'{BASE}/tickets/12.json',
        {'ticket': {'status': 'solved'}},
    )
    with pytest.raises(ValueError, match='subject must be a non-empty string'):
        zd.create_ticket('', 'b')
    with pytest.raises(ValueError, match='description must be a non-empty string'):
        zd.create_ticket('s', '')
    with pytest.raises(ValueError, match='patch must be a non-empty dict'):
        zd.update_ticket(12, {})


def test_add_comment_and_merge() -> None:
    zd, transport = _zd({}, {}, {}, {})
    zd.add_comment(5, 'internal note', public=False)
    zd.merge_tickets({'id': 9}, ['10', {'ticket_id': 11}], comment='merged')
    zd.merge_tickets(9, [10])
    comment, merge, bare_merge = transport.requests
    assert comment.json_body == {'ticket': {'comment': {'body': 'internal note', 'public': False}}}
    assert (merge.method, merge.url) == ('POST', f'{BASE}/tickets/9/merge.json')
    assert merge.json_body == {
        'ids': [10, 11],
        'target_comment': 'merged',
        'source_comment': 'merged',
    }
    assert bare_merge.json_body == {'ids': [10]}
    with pytest.raises(ValueError, match='body must be a non-empty string'):
        zd.add_comment(5, '')
    with pytest.raises(ValueError, match='at least one id'):
        zd.merge_tickets(9, [])


_BAD_TICKET_IDS: list[tuple[Any, str]] = [
    (True, 'got bool'),
    ('abc', 'must be numeric'),
    ({'id': 'x'}, 'could not extract Zendesk ticket id'),
    ({'ticket_id': None}, 'could not extract Zendesk ticket id'),
    ([], 'could not extract Zendesk ticket id'),
    (['x', {}], 'could not extract Zendesk ticket id'),
    (1.5, 'could not extract Zendesk ticket id'),
    (None, 'could not extract Zendesk ticket id'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_TICKET_IDS)
def test_ticket_id_failures_make_no_request(candidate: Any, message: str) -> None:
    zd, transport = _zd()
    with pytest.raises(ValueError, match=message):
        zd.get_ticket(candidate)
    assert transport.requests == []


_GOOD_TICKET_IDS: list[tuple[Any, int]] = [
    (7, 7),
    ('8', 8),
    ({'ticket_id': 9}, 9),
    ({'ticket_id': 'bad', 'id': '10'}, 10),
    (['bad', {'id': 11}], 11),
    (({'id': '12'},), 12),
]


@pytest.mark.parametrize(('candidate', 'expected'), _GOOD_TICKET_IDS)
def test_ticket_id_resolution(candidate: Any, expected: int) -> None:
    zd, transport = _zd({})
    zd.get_ticket(candidate)
    assert transport.requests[0].url == f'{BASE}/tickets/{expected}.json'


# MARK: - Users, organizations, macros


def test_users_organizations_and_macros() -> None:
    zd, transport = _zd({}, {}, {}, {}, {}, {}, {}, {}, {})
    zd.list_users(role='agent', page=2, per_page=10)
    zd.list_users()
    zd.create_user(name='Ann', email='ann@example.test', role='agent', extra_fields={'phone': '+1'})
    zd.create_user(name='Bob', email='bob@example.test')
    zd.list_organizations()
    zd.get_organization(3)
    zd.create_organization(name='Acme', extra_fields={'notes': 'n'})
    zd.create_organization(name='Beta')
    zd.list_macros(active=True, page=2, per_page=5)
    users, users_bare, user, user_bare = transport.requests[:4]
    assert users.url == f'{BASE}/users.json'
    assert users.params == {'page': 2, 'per_page': 10, 'role': 'agent'}
    assert users_bare.params == {'page': 1, 'per_page': 100}
    assert user.json_body == {
        'user': {'name': 'Ann', 'email': 'ann@example.test', 'role': 'agent', 'phone': '+1'}
    }
    assert user_bare.json_body == {
        'user': {'name': 'Bob', 'email': 'bob@example.test', 'role': 'end-user'}
    }
    orgs, org_get, org, org_bare, macros = transport.requests[4:]
    assert orgs.url == f'{BASE}/organizations.json'
    assert org_get.url == f'{BASE}/organizations/3.json'
    assert org.json_body == {'organization': {'name': 'Acme', 'notes': 'n'}}
    assert org_bare.json_body == {'organization': {'name': 'Beta'}}
    assert macros.url == f'{BASE}/macros.json'
    assert macros.params == {'page': 2, 'per_page': 5, 'active': 'true'}
    with pytest.raises(ValueError, match='name and email must be non-empty'):
        zd.create_user(name='', email='x@example.test')
    with pytest.raises(ValueError, match='name and email must be non-empty'):
        zd.create_user(name='x', email='')
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        zd.create_organization(name='')


def test_macros_default_params() -> None:
    zd, transport = _zd({})
    zd.list_macros()
    assert transport.requests[0].params == {'page': 1, 'per_page': 100}

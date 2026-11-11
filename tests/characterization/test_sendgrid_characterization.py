# pyright: strict
"""Characterization tests for the SendGrid connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.sendgrid import SendGridToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://sendgrid.example.test'


def _sg(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return SendGridToolSet(
        api_key='SG.secret', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        SendGridToolSet(api_key='')
    tool, transport = _sg({'scopes': []})
    tool.get_account_scopes()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v3/scopes'
    assert request.headers['Authorization'] == 'Bearer SG.secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    SendGridToolSet(api_key='k', transport=default).get_account_scopes()
    assert default.requests[0].url == 'https://api.sendgrid.com/v3/scopes'


def test_send_email_minimal_payload_and_response_shape() -> None:
    tool, transport = _sg({})
    result = tool.send_email(
        from_address='noreply@example.test', to='ada@example.test', subject='Hi', text='hello'
    )
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{_BASE}/v3/mail/send')
    assert request.json_body == {
        'personalizations': [{'to': [{'email': 'ada@example.test'}], 'subject': 'Hi'}],
        'from': {'email': 'noreply@example.test'},
        'content': [{'type': 'text/plain', 'value': 'hello'}],
    }
    assert result['status'] == 200
    assert result['headers']['Content-Type'] == 'application/json'


def test_send_email_full_payload() -> None:
    tool, transport = _sg({})
    tool.send_email(
        from_address='noreply@example.test',
        to=['a@example.test', 'b@example.test'],
        subject='Hi',
        text='plain',
        html='<b>rich</b>',
        template_id='d-123',
        dynamic_template_data={'name': 'Ada'},
        cc=['c@example.test'],
        bcc=['d@example.test'],
        attachments=[{'content': 'QQ==', 'filename': 'a.txt'}],
        categories=['welcome'],
        send_at=1_700_000_000,
    )
    assert transport.requests[0].json_body == {
        'personalizations': [
            {
                'to': [{'email': 'a@example.test'}, {'email': 'b@example.test'}],
                'subject': 'Hi',
                'cc': [{'email': 'c@example.test'}],
                'bcc': [{'email': 'd@example.test'}],
                'dynamic_template_data': {'name': 'Ada'},
            }
        ],
        'from': {'email': 'noreply@example.test'},
        'content': [
            {'type': 'text/plain', 'value': 'plain'},
            {'type': 'text/html', 'value': '<b>rich</b>'},
        ],
        'template_id': 'd-123',
        'attachments': [{'content': 'QQ==', 'filename': 'a.txt'}],
        'categories': ['welcome'],
        'send_at': 1_700_000_000,
    }


def test_send_email_without_body_omits_content_and_html_only_is_supported() -> None:
    tool, transport = _sg({}, {})
    tool.send_email(
        from_address='f@example.test', to='t@example.test', subject='S', template_id='d-1'
    )
    tool.send_email(
        from_address='f@example.test', to='t@example.test', subject='S', html='<p>x</p>'
    )
    assert 'content' not in transport.requests[0].json_body
    assert transport.requests[1].json_body['content'] == [
        {'type': 'text/html', 'value': '<p>x</p>'}
    ]


def test_send_email_validation() -> None:
    tool, transport = _sg()
    with pytest.raises(ValueError, match='from_address and subject must be non-empty'):
        tool.send_email(from_address='', to='t@example.test', subject='S')
    with pytest.raises(ValueError, match='from_address and subject must be non-empty'):
        tool.send_email(from_address='f@example.test', to='t@example.test', subject='')
    with pytest.raises(ValueError, match='to must contain at least one recipient'):
        tool.send_email(from_address='f@example.test', to=[], subject='S')
    assert transport.requests == []


def test_list_templates_params_summary_and_pagination() -> None:
    template = {'id': 'd-1', 'name': 'Welcome', 'generation': 'dynamic', 'updated_at': 't'}
    tool, transport = _sg(
        {'templates': [template, 'junk'], 'next_page_token': 'tok'},
        {'result': [template], '_metadata': {'next': 'https://sendgrid.test/next'}},
        {'templates': [], '_metadata': {'next': ''}},
        {'raw': True},
        {'templates': [template], 'next_page_token': ''},
    )
    result = tool.list_templates(
        generations='legacy', page_size=10, page_token='p', include_ids=True
    )
    assert transport.requests[0].url == f'{_BASE}/v3/templates'
    assert transport.requests[0].params == {
        'generations': 'legacy',
        'page_size': 10,
        'page_token': 'p',
    }
    assert result == {
        'templates': [
            {
                'template_ref': 'template_1',
                'name': 'Welcome',
                'generation': 'dynamic',
                'updated_at': 't',
                'template_id': 'd-1',
            }
        ],
        'count': 1,
        'next_page_token': 'tok',
    }
    legacy = tool.list_templates()
    assert transport.requests[1].params == {'generations': 'dynamic', 'page_size': 200}
    assert 'template_id' not in legacy['templates'][0]
    assert legacy['next_page_token'] == 'https://sendgrid.test/next'
    assert tool.list_templates() == {'templates': [], 'count': 0, 'next_page_token': None}
    assert tool.list_templates(include_raw=True) == {'raw': True}
    assert tool.list_templates()['next_page_token'] is None


def test_list_page_size_validation() -> None:
    tool, transport = _sg({'templates': []}, {'templates': []}, {'result': []}, {'result': []})
    for bad in (0, 201):
        with pytest.raises(ValueError, match='page_size must be between 1 and 200'):
            tool.list_templates(page_size=bad)
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='page_size must be between 1 and 1000'):
            tool.list_lists(page_size=bad)
    assert transport.requests == []
    tool.list_templates(page_size=1)
    tool.list_templates(page_size=200)
    tool.list_lists(page_size=1)
    tool.list_lists(page_size=1000)
    assert [r.params['page_size'] for r in transport.requests] == [1, 200, 1, 1000]


def test_list_lists_params_summary_and_raw() -> None:
    lst = {'id': 'l-1', 'name': 'Newsletter', 'contact_count': 42}
    tool, transport = _sg(
        {'result': [lst, 'junk', {}], '_metadata': {'next': 'next-url'}},
        {'result': [lst]},
        {'raw': 1},
        {'result': None},
        {'result': [lst], '_metadata': 'odd'},
    )
    result = tool.list_lists(page_size=5, page_token='p', include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/v3/marketing/lists'
    assert transport.requests[0].params == {'page_size': 5, 'page_token': 'p'}
    assert result['lists'][0] == {
        'list_ref': 'list_1',
        'name': 'Newsletter',
        'contact_count': 42,
        'list_id': 'l-1',
    }
    assert result['lists'][1] == {
        'list_ref': 'list_2',
        'name': '',
        'contact_count': 0,
        'list_id': '',
    }
    assert result['next_page_token'] == 'next-url'
    assert result['count'] == 2
    plain = tool.list_lists()
    assert transport.requests[1].params == {'page_size': 25}
    assert 'list_id' not in plain['lists'][0]
    assert tool.list_lists(include_raw=True) == {'raw': 1}
    assert tool.list_lists() == {'lists': [], 'count': 0, 'next_page_token': None}
    assert tool.list_lists()['next_page_token'] is None


# (method, args, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, tuple[Any, ...], dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('get_template', ('d-1',), {}, 'GET', '/v3/templates/d-1', {}, None),
    (
        'create_template',
        (),
        {'name': 'T'},
        'POST',
        '/v3/templates',
        {},
        {'name': 'T', 'generation': 'dynamic'},
    ),
    (
        'create_template',
        (),
        {'name': 'T', 'generation': 'legacy'},
        'POST',
        '/v3/templates',
        {},
        {'name': 'T', 'generation': 'legacy'},
    ),
    ('get_marketing_contacts', (), {}, 'GET', '/v3/marketing/contacts/count', {}, None),
    (
        'upsert_marketing_contacts',
        ([{'email': 'a@example.test'}],),
        {},
        'PUT',
        '/v3/marketing/contacts',
        {},
        {'contacts': [{'email': 'a@example.test'}]},
    ),
    (
        'upsert_marketing_contacts',
        ([{'email': 'a@example.test'}],),
        {'list_ids': ['l-1']},
        'PUT',
        '/v3/marketing/contacts',
        {},
        {'contacts': [{'email': 'a@example.test'}], 'list_ids': ['l-1']},
    ),
    ('create_list', (), {'name': 'L'}, 'POST', '/v3/marketing/lists', {}, {'name': 'L'}),
    ('list_bounces', (), {}, 'GET', '/v3/suppression/bounces', {}, None),
    (
        'list_bounces',
        (),
        {'start_time': 1, 'end_time': 2},
        'GET',
        '/v3/suppression/bounces',
        {'start_time': 1, 'end_time': 2},
        None,
    ),
    ('list_blocks', (), {}, 'GET', '/v3/suppression/blocks', {}, None),
    ('get_account_scopes', (), {}, 'GET', '/v3/scopes', {}, None),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'verb', 'path', 'params', 'body'), _CASES)
def test_request_shapes(  # noqa: PLR0913
    method: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    verb: str,
    path: str,
    params: dict[str, Any],
    body: Any,
) -> None:
    tool, transport = _sg({'ok': True})
    assert getattr(tool, method)(*args, **kwargs) == {'ok': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )


def test_delete_tools_report_ids() -> None:
    tool, transport = _sg({}, {}, {}, {})
    assert tool.delete_template('d-1') == {'id': 'd-1', 'deleted': True}
    assert tool.delete_list('l-1') == {'id': 'l-1', 'deleted': True}
    assert tool.delete_list('l-2', delete_contacts=True) == {'id': 'l-2', 'deleted': True}
    assert tool.delete_bounce('a@example.test') == {'email': 'a@example.test', 'deleted': True}
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests]
    assert got == [
        ('DELETE', '/v3/templates/d-1', {}),
        ('DELETE', '/v3/marketing/lists/l-1', {'delete_contacts': 'false'}),
        ('DELETE', '/v3/marketing/lists/l-2', {'delete_contacts': 'true'}),
        ('DELETE', '/v3/suppression/bounces/a%40example.test', {}),
    ]


_VALIDATION: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ('get_template', ('',), {}, 'template_id must be a non-empty string'),
    ('create_template', (), {'name': ''}, 'name must be a non-empty string'),
    ('delete_template', ('',), {}, 'template_id must be a non-empty string'),
    ('upsert_marketing_contacts', ([],), {}, 'contacts must be non-empty'),
    ('create_list', (), {'name': ''}, 'name must be a non-empty string'),
    ('delete_list', ('',), {}, 'list_id must be a non-empty string'),
    ('delete_bounce', ('',), {}, 'email must be a non-empty string'),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _sg()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(*args, **kwargs)
    assert transport.requests == []

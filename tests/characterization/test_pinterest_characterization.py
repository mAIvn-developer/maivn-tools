# pyright: strict
"""Characterization tests for the Pinterest connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.pinterest import PinterestToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://pinterest.example.test'


def _pin(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return PinterestToolSet(
        access_token='pin-secret', base_url=_BASE + '/', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        PinterestToolSet(access_token='')
    tool, transport = _pin({'username': 'ada'})
    tool.get_user_account()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v5/user_account'
    assert request.headers['Authorization'] == 'Bearer pin-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    PinterestToolSet(access_token='t', transport=default).get_user_account()
    assert default.requests[0].url == 'https://api.pinterest.com/v5/user_account'


_BOARD = {
    'id': 'b1',
    'name': 'Recipes',
    'description': 'Dinner ideas',
    'privacy': 'PUBLIC',
    'owner': {'username': 'ada'},
    'pin_count': 12,
    'follower_count': 3,
    'created_at': 't',
}


def test_list_boards_params_summary_and_raw() -> None:
    tool, transport = _pin(
        {'items': [_BOARD, 'junk', {'owner': 'odd'}], 'bookmark': 'bm'},
        {'items': [_BOARD]},
        {'raw': True},
        {},
    )
    result = tool.list_boards(bookmark='b', page_size=5, privacy='SECRET', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v5/boards'
    assert request.params == {'page_size': 5, 'bookmark': 'b', 'privacy': 'SECRET'}
    assert result['bookmark'] == 'bm'
    assert result['boards'][0] == {
        'board_ref': 'board_1',
        'name': 'Recipes',
        'description': 'Dinner ideas',
        'privacy': 'PUBLIC',
        'owner': 'ada',
        'pin_count': 12,
        'follower_count': 3,
        'created_at': 't',
        'board_id': 'b1',
    }
    assert result['boards'][1] == {
        'board_ref': 'board_3',
        'name': '',
        'description': '',
        'privacy': '',
        'owner': '',
        'pin_count': 0,
        'follower_count': 0,
        'created_at': '',
        'board_id': '',
    }
    plain = tool.list_boards()
    assert transport.requests[1].params == {'page_size': 25}
    assert 'board_id' not in plain['boards'][0]
    assert tool.list_boards(include_metadata=False) == {'raw': True}
    assert tool.list_boards() == {'boards': [], 'bookmark': None}


_PIN = {
    'id': 'p1',
    'board_id': 'b1',
    'title': 'Pasta',
    'description': 'd',
    'alt_text': 'a',
    'link': 'https://example.test/pasta',
    'created_at': 't',
}


@pytest.mark.parametrize(
    ('method', 'args', 'path'),
    [('list_board_pins', ('b1',), '/v5/boards/b1/pins'), ('list_pins', (), '/v5/pins')],
)
def test_pin_listings(method: str, args: tuple[Any, ...], path: str) -> None:
    tool, transport = _pin(
        {'items': [_PIN, 'junk', {}], 'bookmark': 'bm'},
        {'items': [_PIN]},
        {'raw': 1},
        {},
    )
    result = getattr(tool, method)(*args, bookmark='b', page_size=5, include_ids=True)
    assert transport.requests[0].url == _BASE + path
    assert transport.requests[0].params == {'page_size': 5, 'bookmark': 'b'}
    assert result['bookmark'] == 'bm'
    assert result['pins'][0] == {
        'pin_ref': 'pin_1',
        'title': 'Pasta',
        'description': 'd',
        'alt_text': 'a',
        'link': 'https://example.test/pasta',
        'created_at': 't',
        'url': 'https://www.pinterest.com/pin/p1/',
        'pin_id': 'p1',
        'board_id': 'b1',
    }
    assert result['pins'][1]['url'] == ''
    assert result['pins'][1]['pin_id'] == ''
    assert 'board_id' not in result['pins'][1]
    plain = getattr(tool, method)(*args)
    assert transport.requests[1].params == {'page_size': 25}
    assert 'pin_id' not in plain['pins'][0]
    assert getattr(tool, method)(*args, include_metadata=False) == {'raw': 1}
    assert getattr(tool, method)(*args) == {'pins': [], 'bookmark': None}


def test_board_and_pin_crud_requests() -> None:
    tool, transport = _pin(*[{'ok': True}] * 9)
    tool.get_board('b1')
    tool.create_board(name='Recipes')
    tool.create_board(name='Secret', description='d', privacy='SECRET')
    assert tool.delete_board('b1') == {'board_id': 'b1', 'deleted': True, 'status': 200}
    tool.get_pin('p1')
    tool.create_pin(
        board_id='b1',
        media_source={'source_type': 'image_url', 'url': 'https://img.example.test/a.png'},
    )
    tool.create_pin(
        board_id='b1',
        media_source={'source_type': 'image_url'},
        title='T',
        description='D',
        link='https://example.test',
        alt_text='A',
    )
    assert tool.delete_pin('p1') == {'pin_id': 'p1', 'deleted': True, 'status': 200}
    assert tool.delete_pin({'pin_id': 'p2', 'id': 'ignored'})['pin_id'] == 'p2'
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/v5/boards/b1', None),
        ('POST', '/v5/boards', {'name': 'Recipes', 'privacy': 'PUBLIC'}),
        ('POST', '/v5/boards', {'name': 'Secret', 'privacy': 'SECRET', 'description': 'd'}),
        ('DELETE', '/v5/boards/b1', None),
        ('GET', '/v5/pins/p1', None),
        (
            'POST',
            '/v5/pins',
            {
                'board_id': 'b1',
                'media_source': {
                    'source_type': 'image_url',
                    'url': 'https://img.example.test/a.png',
                },
            },
        ),
        (
            'POST',
            '/v5/pins',
            {
                'board_id': 'b1',
                'media_source': {'source_type': 'image_url'},
                'title': 'T',
                'description': 'D',
                'link': 'https://example.test',
                'alt_text': 'A',
            },
        ),
        ('DELETE', '/v5/pins/p1', None),
        ('DELETE', '/v5/pins/p2', None),
    ]


def test_privacy_values() -> None:
    tool, transport = _pin({}, {}, {})
    for privacy in ('PUBLIC', 'SECRET', 'PROTECTED'):
        tool.create_board(name='n', privacy=privacy)
    assert [r.json_body['privacy'] for r in transport.requests] == ['PUBLIC', 'SECRET', 'PROTECTED']
    with pytest.raises(ValueError, match='privacy must be PUBLIC/SECRET/PROTECTED'):
        tool.create_board(name='n', privacy='PRIVATE')


def test_analytics_requests() -> None:
    tool, transport = _pin({}, {})
    tool.get_pin_analytics(
        'p1', start_date='2026-01-01', end_date='2026-01-31', metric_types=['IMPRESSION', 'SAVE']
    )
    tool.get_user_analytics(
        start_date='2026-01-01', end_date='2026-01-31', metric_types=['IMPRESSION']
    )
    assert transport.requests[0].url == f'{_BASE}/v5/pins/p1/analytics'
    assert transport.requests[0].params == {
        'start_date': '2026-01-01',
        'end_date': '2026-01-31',
        'metric_types': 'IMPRESSION,SAVE',
    }
    assert transport.requests[1].url == f'{_BASE}/v5/user_account/analytics'
    assert transport.requests[1].params['metric_types'] == 'IMPRESSION'


def test_pin_id_resolution() -> None:
    tool, transport = _pin({}, {}, {})
    tool.delete_pin({'id': 'p3'})
    tool.delete_pin(['p4', 'ignored'])
    tool.delete_pin([{'pin_id': 'p5'}])
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['p3', 'p4', 'p5']
    for bad in _vals('', {}, {'pin_id': ''}, [], None, 5):
        with pytest.raises(ValueError):
            tool.delete_pin(bad)
    assert len(transport.requests) == 3


def test_required_arguments() -> None:
    tool, transport = _pin()
    calls = [
        (lambda: tool.get_board(''), 'board_id is required'),
        (lambda: tool.create_board(name=''), 'name is required'),
        (lambda: tool.delete_board(''), 'board_id is required'),
        (lambda: tool.list_board_pins(''), 'board_id is required'),
        (lambda: tool.get_pin(''), 'pin_id is required'),
        (
            lambda: tool.create_pin(board_id='', media_source={'a': 1}),
            'board_id and media_source are required',
        ),
        (
            lambda: tool.create_pin(board_id='b', media_source={}),
            'board_id and media_source are required',
        ),
        (
            lambda: tool.get_pin_analytics('', start_date='s', end_date='e', metric_types=['m']),
            'are required',
        ),
        (
            lambda: tool.get_pin_analytics('p', start_date='', end_date='e', metric_types=['m']),
            'are required',
        ),
        (
            lambda: tool.get_pin_analytics('p', start_date='s', end_date='', metric_types=['m']),
            'are required',
        ),
        (
            lambda: tool.get_pin_analytics('p', start_date='s', end_date='e', metric_types=[]),
            'are required',
        ),
        (
            lambda: tool.get_user_analytics(start_date='', end_date='e', metric_types=['m']),
            'are required',
        ),
        (
            lambda: tool.get_user_analytics(start_date='s', end_date='', metric_types=['m']),
            'are required',
        ),
        (
            lambda: tool.get_user_analytics(start_date='s', end_date='e', metric_types=[]),
            'are required',
        ),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []

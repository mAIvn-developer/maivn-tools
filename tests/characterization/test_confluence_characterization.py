# pyright: strict
"""Characterization of the Confluence tools: site URL, content ids, summaries, optional params."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.confluence import ConfluenceToolSet
from maivn_tools.testing import MockTransport, json_response

SITE = 'https://acme.atlassian.example'


def _conf(base_url: str = SITE) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return (
        ConfluenceToolSet(
            base_url=base_url, email='a@example.test', api_token='tok-fake', transport=transport
        ),
        transport,
    )


# MARK: - Construction


def test_site_url_gets_a_wiki_suffix_exactly_once() -> None:
    plain, plain_transport = _conf(SITE)
    wiki, wiki_transport = _conf(f'{SITE}/wiki/')
    for client, transport in ((plain, plain_transport), (wiki, wiki_transport)):
        transport.enqueue(json_response({}))
        client.get_current_user()
    assert plain_transport.requests[0].url == f'{SITE}/wiki/rest/api/user/current'
    assert wiki_transport.requests[0].url == f'{SITE}/wiki/rest/api/user/current'
    assert plain.client is plain.client


def test_constructor_requires_every_credential() -> None:
    transport = MockTransport()
    with pytest.raises(ValueError, match='base_url is required'):
        ConfluenceToolSet(base_url='', email='a', api_token='t', transport=transport)
    with pytest.raises(ValueError, match='email is required'):
        ConfluenceToolSet(base_url=SITE, email='', api_token='t', transport=transport)
    with pytest.raises(ValueError, match='api_token is required'):
        ConfluenceToolSet(base_url=SITE, email='a', api_token='', transport=transport)


# MARK: - Spaces and pages


def test_create_space_variants() -> None:
    conf, transport = _conf()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    conf.create_space(key='ENG', name='Engineering')
    conf.create_space(key='PRIV', name='Private', description='Secret space', private=True)
    plain, private = transport.requests
    assert plain.url.endswith('/wiki/rest/api/space')
    assert plain.json_body == {'key': 'ENG', 'name': 'Engineering'}
    assert private.url.endswith('/wiki/rest/api/space/_private')
    assert private.json_body == {
        'key': 'PRIV',
        'name': 'Private',
        'description': {'plain': {'value': 'Secret space', 'representation': 'plain'}},
    }
    with pytest.raises(ValueError, match='key and name are required'):
        conf.create_space(key='', name='x')


def test_create_page_optional_parent() -> None:
    conf, transport = _conf()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    conf.create_page(space_key='ENG', title='Home', body='<p>hi</p>')
    conf.create_page(
        space_key='ENG', title='Child', body='hi', parent_id='123', representation='wiki'
    )
    root, child = transport.requests
    assert root.json_body == {
        'type': 'page',
        'title': 'Home',
        'space': {'key': 'ENG'},
        'body': {'storage': {'value': '<p>hi</p>', 'representation': 'storage'}},
    }
    assert child.json_body['ancestors'] == [{'id': '123'}]
    assert child.json_body['body'] == {'wiki': {'value': 'hi', 'representation': 'wiki'}}


def test_children_labels_and_comments() -> None:
    conf, transport = _conf()
    for _ in range(4):
        transport.enqueue(json_response({}))
    conf.list_children('123')
    conf.list_children(123, type='comment', start=5, limit=10, expand='body.view')
    conf.add_label('123', 'draft')
    conf.add_label({'id': 123}, 'review', prefix='my')
    plain, expanded, label, prefixed = transport.requests
    assert plain.url.endswith('/rest/api/content/123/child/page')
    assert plain.params == {'start': 0, 'limit': 25}
    assert expanded.url.endswith('/rest/api/content/123/child/comment')
    assert expanded.params == {'start': 5, 'limit': 10, 'expand': 'body.view'}
    assert label.json_body == [{'prefix': 'global', 'name': 'draft'}]
    assert prefixed.url.endswith('/rest/api/content/123/label')
    assert prefixed.json_body == [{'prefix': 'my', 'name': 'review'}]
    with pytest.raises(ValueError, match='label must be a non-empty string'):
        conf.add_label('123', '')


# MARK: - Search


def test_search_and_search_content_parameters_and_raw() -> None:
    conf, transport = _conf()
    raw = {'results': [{'title': 'x'}]}
    for _ in range(4):
        transport.enqueue(json_response(raw))
    transport.enqueue(json_response({'results': []}))
    transport.enqueue(json_response({'results': []}))
    assert conf.search('type=page', include_metadata=False) == raw
    assert conf.search_content('type=page', include_metadata=False) == raw
    conf.search('type=page', start=5, limit=10, expand='content.space')
    conf.search_content('type=page', start=5, limit=10, expand='space')
    conf.search('type=page')
    conf.search_content('type=page')
    raw_search, raw_content, search, content, plain_search, plain_content = transport.requests
    assert raw_search.url.endswith('/rest/api/search')
    assert raw_content.url.endswith('/rest/api/content/search')
    assert search.params == {'cql': 'type=page', 'start': 5, 'limit': 10, 'expand': 'content.space'}
    assert content.params == {'cql': 'type=page', 'start': 5, 'limit': 10, 'expand': 'space'}
    assert plain_search.params == {'cql': 'type=page', 'start': 0, 'limit': 25}
    assert plain_content.params == {'cql': 'type=page', 'start': 0, 'limit': 25}
    with pytest.raises(ValueError, match='cql must be a non-empty string'):
        conf.search('')
    with pytest.raises(ValueError, match='cql must be a non-empty string'):
        conf.search_content('')


def test_search_summaries_cover_content_and_bare_entities() -> None:
    conf, transport = _conf()
    transport.enqueue(
        json_response(
            {
                'results': [
                    {
                        'content': {
                            'id': '123',
                            'title': 'Home',
                            'type': 'page',
                            'status': 'current',
                            'space': {'key': 'ENG'},
                            'version': {'number': 4},
                            '_links': {'webui': '/spaces/ENG/pages/123'},
                        },
                        'excerpt': 'hello',
                        'resultGlobalContainer': {'title': 'Engineering'},
                    },
                    'junk',
                    {
                        'title': 'Space result',
                        'entityType': 'space',
                        'url': '/spaces/X',
                        'excerpt': 'e',
                    },
                    {'title': 'Typed', 'type': 'user'},
                ],
                'start': 0,
                'limit': 25,
                'size': 3,
                'totalSize': 3,
                'cqlQuery': 'type=page',
                'ignored': True,
            }
        )
    )
    result = conf.search('type=page', include_ids=True)
    page, space, typed = result['results']
    assert page == {
        'page_ref': 'page_1',
        'title': 'Home',
        'type': 'page',
        'status': 'current',
        'space_key': 'ENG',
        'version': 4,
        'url': '/spaces/ENG/pages/123',
        'content_id': '123',
        'excerpt': 'hello',
        'resultGlobalContainer': {'title': 'Engineering'},
    }
    assert space == {
        'page_ref': 'page_3',
        'title': 'Space result',
        'type': 'space',
        'url': '/spaces/X',
        'excerpt': 'e',
    }
    assert typed['type'] == 'user'
    assert {k: result[k] for k in result if k != 'results'} == {
        'start': 0,
        'limit': 25,
        'size': 3,
        'totalSize': 3,
        'cqlQuery': 'type=page',
    }


def test_content_summaries_tolerate_malformed_blocks() -> None:
    conf, transport = _conf()
    transport.enqueue(
        json_response(
            {
                'results': [
                    {'id': '9', 'title': 'Odd', 'space': 'bad', 'version': 'bad', '_links': 'bad'},
                    'junk',
                ],
                '_links': {'next': '/next'},
                'size': 1,
            }
        )
    )
    result = conf.search_content('type=page')
    assert result['results'] == [
        {
            'page_ref': 'page_1',
            'title': 'Odd',
            'type': '',
            'status': '',
            'space_key': '',
            'version': 0,
            'url': '',
        }
    ]
    assert result['_links'] == {'next': '/next'}
    assert result['size'] == 1
    assert 'start' not in result


# MARK: - Content id resolution


def test_content_id_shapes() -> None:
    conf, transport = _conf()
    for _ in range(8):
        transport.enqueue(json_response({}))
    conf.get_content('plain')
    conf.get_content(42)
    conf.get_content({'content_id': 'a', 'page_id': 'ignored'})
    conf.get_content({'page_id': 7})
    conf.get_content({'id': 8})
    conf.get_content([{}, 'from-list'])
    conf.get_content(({'id': 'tuple-id'},))
    conf.get_content({'content_id': '', 'id': 'fallback'})
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == [
        'plain',
        '42',
        'a',
        '7',
        '8',
        'from-list',
        'tuple-id',
        'fallback',
    ]


_BAD_IDS: list[Any] = ['', True, {}, {'id': ''}, {'id': True}, [], [{}, ''], 1.5, None]


@pytest.mark.parametrize('candidate', _BAD_IDS)
def test_content_id_failures(candidate: Any) -> None:
    conf, transport = _conf()
    with pytest.raises(
        ValueError, match=r'content_id must be a non-empty string|could not extract'
    ):
        conf.get_content(candidate)
    assert transport.requests == []

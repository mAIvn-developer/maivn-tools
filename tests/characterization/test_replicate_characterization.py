# pyright: strict
"""Characterization tests for the Replicate connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.replicate import ReplicateToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.replicate.com/v1'


def _rep(*bodies: Any) -> tuple[ReplicateToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return ReplicateToolSet(api_token='r8_fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    rep, transport = _rep({'results': []})
    rep.list_models()
    assert transport.requests[0].url == f'{BASE}/models'
    assert transport.requests[0].headers['Authorization'] == 'Bearer r8_fake'
    assert rep.client.auth is not None
    with pytest.raises(ValueError, match='api_token is required'):
        ReplicateToolSet(api_token='')


# MARK: - Models


def test_list_models_summaries() -> None:
    rep, transport = _rep(
        {
            'results': [
                {
                    'owner': 'meta',
                    'name': 'llama',
                    'description': 'LLM',
                    'run_count': 5,
                    'visibility': 'public',
                    'latest_version': {'id': 'v1'},
                },
                'junk',
                {'name': 'solo', 'latest_version': 'bad'},
                {'owner': 'only-owner'},
            ],
            'next': 'cursor',
        },
        {'results': [{'name': 'a'}, {'name': 'b'}, {'name': 'c'}]},
        'oops',
    )
    result = rep.list_models(max_results=10, include_ids=True)
    assert result['next'] == 'cursor'
    assert result['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'meta/llama',
        'owner': 'meta',
        'name': 'llama',
        'description': 'LLM',
        'run_count': 5,
        'visibility': 'public',
        'latest_version_id': 'v1',
    }
    assert result['models'][1]['model_ref'] == 'model_3'
    assert result['models'][1]['model_name'] == 'solo'
    assert result['models'][1]['latest_version_id'] == ''
    assert result['models'][2]['model_name'] == ''
    limited = rep.list_models(max_results=2)
    assert [m['model_ref'] for m in limited['models']] == ['model_1', 'model_2']
    assert 'latest_version_id' not in limited['models'][0]
    with pytest.raises(ValueError, match='max_results must be positive'):
        rep.list_models(max_results=0)
    assert len(transport.requests) == 2


def test_get_model() -> None:
    rep, transport = _rep({'name': 'llama'})
    rep.get_model(owner='meta', name='llama')
    assert transport.requests[0].url == f'{BASE}/models/meta/llama'
    with pytest.raises(ValueError, match='owner and name must be non-empty'):
        rep.get_model(owner='', name='llama')
    with pytest.raises(ValueError, match='owner and name must be non-empty'):
        rep.get_model(owner='meta', name='')


# MARK: - Predictions


def test_create_prediction_by_version_or_model() -> None:
    rep, transport = _rep({'id': 'p1'}, {'id': 'p2'}, {'id': 'p3'})
    rep.create_prediction(
        version='abc123',
        input={'prompt': 'hi'},
        webhook='https://hooks.example.test/r',
        stream=True,
    )
    rep.create_prediction(model='meta/llama', input={'prompt': 'hi'})
    rep.create_prediction(version='abc123', model='meta/llama', input={'prompt': 'hi'})
    by_version, by_model, both = transport.requests
    assert (by_version.method, by_version.url) == ('POST', f'{BASE}/predictions')
    assert by_version.json_body == {
        'input': {'prompt': 'hi'},
        'version': 'abc123',
        'webhook': 'https://hooks.example.test/r',
        'stream': True,
    }
    assert by_model.url == f'{BASE}/models/meta/llama/predictions'
    assert by_model.json_body == {'input': {'prompt': 'hi'}}
    assert both.url == f'{BASE}/predictions'
    assert both.json_body == {'input': {'prompt': 'hi'}, 'version': 'abc123'}
    with pytest.raises(ValueError, match='input and one of version/model are required'):
        rep.create_prediction(version='abc', input={})
    with pytest.raises(ValueError, match='input and one of version/model are required'):
        rep.create_prediction(input={'prompt': 'hi'})


_IDS: list[tuple[Any, str]] = [
    ('pred1', 'pred1'),
    ({'prediction_id': 'pred2'}, 'pred2'),
    ({'id': 'pred3'}, 'pred3'),
    ({'prediction_id': '', 'id': 'pred4'}, 'pred4'),
    ({'results': [{'id': 'pred5'}, {'id': 'other'}]}, 'pred5'),
    ([{'x': 1}, 'pred6'], 'pred6'),
    (({'id': 'pred7'},), 'pred7'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _IDS)
def test_prediction_id_resolution(candidate: Any, expected: str) -> None:
    rep, transport = _rep({}, {})
    rep.get_prediction(candidate)
    rep.cancel_prediction(candidate)
    get, cancel = transport.requests
    assert get.url == f'{BASE}/predictions/{expected}'
    assert (cancel.method, cancel.url, cancel.json_body) == (
        'POST',
        f'{BASE}/predictions/{expected}/cancel',
        {},
    )


_BAD_IDS: list[tuple[Any, str]] = [
    ('', 'prediction_id must be a non-empty string'),
    ({}, 'could not resolve id from dict'),
    ({'id': 5}, 'could not resolve id from dict'),
    ({'results': []}, 'could not resolve id from dict'),
    ([], 'identifier must be a non-empty string, dict, or list'),
    ([{}, 5], 'identifier must be a non-empty string, dict, or list'),
    (None, 'identifier must be a non-empty string, dict, or list'),
    (7, 'identifier must be a non-empty string, dict, or list'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_IDS)
def test_prediction_id_failures_make_no_request(candidate: Any, message: str) -> None:
    rep, transport = _rep()
    with pytest.raises(ValueError, match=message):
        rep.get_prediction(candidate)
    with pytest.raises(ValueError, match=message):
        rep.cancel_prediction(candidate)
    assert transport.requests == []


def test_list_predictions_summaries() -> None:
    rep, transport = _rep(
        {
            'results': [
                {
                    'id': 'p1',
                    'version': 'v1',
                    'status': 'succeeded',
                    'created_at': 'c',
                    'completed_at': 'd',
                },
                'junk',
                {'id': 'p3'},
            ],
            'next': 'n',
        },
        {'results': [{'id': 'a'}, {'id': 'b'}, {'id': 'c'}]},
    )
    result = rep.list_predictions(max_results=10, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/predictions'
    assert result['next'] == 'n'
    assert result['predictions'][0] == {
        'prediction_ref': 'prediction_1',
        'version': 'v1',
        'status': 'succeeded',
        'created_at': 'c',
        'completed_at': 'd',
        'prediction_id': 'p1',
    }
    assert result['predictions'][1]['prediction_ref'] == 'prediction_3'
    limited = rep.list_predictions(max_results=2)
    assert len(limited['predictions']) == 2
    assert 'prediction_id' not in limited['predictions'][0]
    with pytest.raises(ValueError, match='max_results must be positive'):
        rep.list_predictions(max_results=0)


# MARK: - Deployments


def test_list_deployments_summaries() -> None:
    rep, transport = _rep(
        {
            'results': [
                {
                    'id': 'dep1',
                    'owner': 'acme',
                    'name': 'upscaler',
                    'current_release': {'version': 'v9'},
                },
                'junk',
                {'owner': 'acme', 'current_release': 'bad'},
            ],
            'next': 'n',
        },
        {'results': [{'name': 'a'}, {'name': 'b'}, {'name': 'c'}]},
    )
    result = rep.list_deployments(max_results=10, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/deployments'
    assert result['next'] == 'n'
    assert result['deployments'][0] == {
        'deployment_ref': 'deployment_1',
        'owner': 'acme',
        'name': 'upscaler',
        'deployment_path': 'acme/upscaler',
        'current_release_version': 'v9',
        'id': 'dep1',
    }
    assert result['deployments'][1]['deployment_ref'] == 'deployment_3'
    assert result['deployments'][1]['deployment_path'] == ''
    assert result['deployments'][1]['current_release_version'] == ''
    limited = rep.list_deployments(max_results=2)
    assert len(limited['deployments']) == 2
    assert 'id' not in limited['deployments'][0]
    with pytest.raises(ValueError, match='max_results must be positive'):
        rep.list_deployments(max_results=0)


def test_predict_deployment() -> None:
    rep, transport = _rep({'id': 'p1'})
    rep.predict_deployment(
        owner='acme', name='upscaler', input={'image': 'https://img.example.test/a.png'}
    )
    request = transport.requests[0]
    assert (request.method, request.url, request.json_body) == (
        'POST',
        f'{BASE}/deployments/acme/upscaler/predictions',
        {'input': {'image': 'https://img.example.test/a.png'}},
    )
    bad_calls: list[dict[str, Any]] = [
        {'owner': '', 'name': 'n', 'input': {'a': 1}},
        {'owner': 'o', 'name': '', 'input': {'a': 1}},
        {'owner': 'o', 'name': 'n', 'input': {}},
    ]
    for kwargs in bad_calls:
        with pytest.raises(ValueError, match='owner, name, and input must be non-empty'):
            rep.predict_deployment(**kwargs)

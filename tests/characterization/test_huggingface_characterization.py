# pyright: strict
"""Characterization tests for the Hugging Face connector (hub + inference router)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.huggingface import HuggingFaceToolSet
from maivn_tools.testing import MockTransport, json_response, text_response

_HUB = 'https://hub.example.test'
_INFERENCE = 'https://router.example.test'


def _hf(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = HuggingFaceToolSet(
        token='hf-secret', hub_url=_HUB + '/', inference_url=_INFERENCE + '/', transport=transport
    )
    return tool, transport


def test_constructor_and_both_clients_carry_the_token() -> None:
    with pytest.raises(ValueError, match='token is required'):
        HuggingFaceToolSet(token='')
    tool, transport = _hf({'name': 'me'}, {'generated_text': 'x'})
    tool.whoami()
    tool.run_inference(model='gpt2', payload={'inputs': 'hi'})
    hub, inference = transport.requests
    assert hub.url == f'{_HUB}/api/whoami-v2'
    assert inference.url == f'{_INFERENCE}/hf-inference/models/gpt2'
    assert hub.headers['Authorization'] == 'Bearer hf-secret'
    assert inference.headers['Authorization'] == 'Bearer hf-secret'
    assert tool.hub_client is not tool.inference_client
    default = MockTransport()
    default.enqueue(json_response({}))
    default.enqueue(json_response({}))
    d = HuggingFaceToolSet(token='t', transport=default)
    d.whoami()
    d.run_inference(model='m', payload={})
    assert default.requests[0].url == 'https://huggingface.co/api/whoami-v2'
    assert default.requests[1].url == 'https://router.huggingface.co/hf-inference/models/m'


def test_list_models_params_summary_and_cap() -> None:
    model = {
        'id': 'org/model',
        'pipeline_tag': 'text-generation',
        'downloads': 100,
        'likes': 5,
        'lastModified': 't',
    }
    tool, transport = _hf([model, 'junk', {}, model], [model], {'not': 'a list'})
    result = tool.list_models(
        search='bert',
        author='org',
        filter='text-classification',
        sort='likes',
        max_results=3,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{_HUB}/api/models'
    assert request.params == {
        'sort': 'likes',
        'limit': 3,
        'search': 'bert',
        'author': 'org',
        'filter': 'text-classification',
    }
    assert result['total'] == 4
    assert [m['model_ref'] for m in result['models']] == ['model_1', 'model_3']
    assert result['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'org/model',
        'pipeline_tag': 'text-generation',
        'downloads': 100,
        'likes': 5,
        'last_modified': 't',
        'id': 'org/model',
    }
    assert result['models'][1] == {
        'model_ref': 'model_3',
        'model_name': '',
        'pipeline_tag': '',
        'downloads': None,
        'likes': None,
        'last_modified': None,
        'id': '',
    }
    plain = tool.list_models()
    assert transport.requests[1].params == {'sort': 'downloads', 'limit': 25}
    assert 'id' not in plain['models'][0]
    assert tool.list_models() == {'models': [], 'total': 0}
    with pytest.raises(ValueError, match='max_results must be positive'):
        tool.list_models(max_results=0)


def test_list_datasets_params_summary_and_cap() -> None:
    dataset = {'id': 'org/data', 'tags': ['nlp'], 'downloads': 7, 'lastModified': 't'}
    tool, transport = _hf([dataset, 'junk', {}, dataset], [dataset], {'oops': 1})
    result = tool.list_datasets(search='wiki', author='org', max_results=3, include_ids=True)
    assert transport.requests[0].url == f'{_HUB}/api/datasets'
    assert transport.requests[0].params == {'limit': 3, 'search': 'wiki', 'author': 'org'}
    assert result['total'] == 4
    assert len(result['datasets']) == 2
    assert result['datasets'][0] == {
        'dataset_ref': 'dataset_1',
        'dataset_name': 'org/data',
        'tags': ['nlp'],
        'downloads': 7,
        'last_modified': 't',
        'id': 'org/data',
    }
    assert result['datasets'][1]['tags'] == []
    assert result['datasets'][1]['dataset_ref'] == 'dataset_3'
    assert 'id' not in tool.list_datasets()['datasets'][0]
    assert transport.requests[1].params == {'limit': 25}
    assert tool.list_datasets() == {'datasets': [], 'total': 0}
    with pytest.raises(ValueError, match='max_results must be positive'):
        tool.list_datasets(max_results=0)


def test_get_model_and_validation() -> None:
    tool, transport = _hf({'id': 'org/model'})
    tool.get_model('org/model')
    assert transport.requests[0].url == f'{_HUB}/api/models/org/model'
    with pytest.raises(ValueError, match='model_id must be a non-empty string'):
        tool.get_model('')
    with pytest.raises(ValueError, match='model must be a non-empty string'):
        tool.run_inference(model='', payload={})
    assert len(transport.requests) == 1


def test_run_inference_headers_and_response_shapes() -> None:
    transport = MockTransport()
    transport.enqueue(json_response([{'generated_text': 'hi'}]))
    transport.enqueue(text_response('raw text output', status=200))
    transport.enqueue(json_response({}))
    tool = HuggingFaceToolSet(token='t', inference_url=_INFERENCE, transport=transport)
    assert tool.run_inference(model='org/model', payload={'inputs': 'hello'}) == {
        'status': 200,
        'body': [{'generated_text': 'hi'}],
    }
    assert tool.run_inference(
        model='org/model', payload={'inputs': 'hello'}, wait_for_model=False
    ) == {
        'status': 200,
        'body': 'raw text output',
    }
    tool.run_inference(model='org/model', payload={'inputs': 'x'}, wait_for_model=False)
    first, second, _ = transport.requests
    assert (first.method, first.url) == ('POST', f'{_INFERENCE}/hf-inference/models/org/model')
    assert first.json_body == {'inputs': 'hello'}
    assert first.headers['x-wait-for-model'] == 'true'
    assert 'x-wait-for-model' not in second.headers

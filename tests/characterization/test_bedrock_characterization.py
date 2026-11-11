# pyright: strict
"""Characterization tests for the Amazon Bedrock connector (four service endpoints)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.auth.base import AuthStrategy
from maivn_tools.connectors.bedrock import BedrockToolSet
from maivn_tools.testing import MockTransport, json_response, text_response


class _Signer(AuthStrategy):
    def apply(self, request: dict[str, Any]) -> dict[str, Any]:
        headers = dict(request.get('headers') or {})
        headers['Authorization'] = 'AWS4-HMAC-SHA256 Credential=FAKE'
        request['headers'] = headers
        return request


def _bd(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    kwargs.setdefault('region', 'eu-west-1')
    return BedrockToolSet(transport=transport, **kwargs), transport


def test_region_endpoints_overrides_and_auth() -> None:
    with pytest.raises(ValueError, match='region is required'):
        BedrockToolSet(region='')
    tool, transport = _bd({}, {}, {}, {})
    tool.list_foundation_models()
    tool.converse(model_id='m', messages=[{'role': 'user', 'content': []}])
    tool.list_knowledge_bases()
    tool.retrieve(knowledge_base_id='kb', query={'text': 'q'})
    assert [r.url.split('/')[2] for r in transport.requests] == [
        'bedrock.eu-west-1.amazonaws.com',
        'bedrock-runtime.eu-west-1.amazonaws.com',
        'bedrock-agent.eu-west-1.amazonaws.com',
        'bedrock-agent-runtime.eu-west-1.amazonaws.com',
    ]
    assert all('Authorization' not in r.headers for r in transport.requests)
    assert tool.runtime_client is not tool.control_client
    assert tool.agent_client is not tool.agent_runtime_client
    custom, transport2 = _bd(
        {},
        {},
        {},
        {},
        auth=_Signer(),
        runtime_url='http://localhost:1/rt/',
        control_url='http://localhost:2/ctl/',
        agent_url='http://localhost:3/agent/',
        agent_runtime_url='http://localhost:4/agent-rt/',
    )
    custom.list_foundation_models()
    custom.converse(model_id='m', messages=[{'role': 'user', 'content': []}])
    custom.list_knowledge_bases()
    custom.retrieve(knowledge_base_id='kb', query={'text': 'q'})
    assert [r.url for r in transport2.requests] == [
        'http://localhost:2/ctl/foundation-models',
        'http://localhost:1/rt/model/m/converse',
        'http://localhost:3/agent/knowledgebases/',
        'http://localhost:4/agent-rt/knowledgebases/kb/retrieve',
    ]
    assert all(
        r.headers['Authorization'].startswith('AWS4-HMAC-SHA256') for r in transport2.requests
    )


def test_list_foundation_models_params_summary_and_cap() -> None:
    model = {
        'modelId': 'anthropic.claude',
        'modelArn': 'arn:aws:bedrock:eu-west-1::foundation-model/anthropic.claude',
        'providerName': 'Anthropic',
        'inputModalities': ['TEXT'],
        'outputModalities': ['TEXT'],
        'modelLifecycle': {'status': 'ACTIVE'},
    }
    tool, transport = _bd(
        {'modelSummaries': [model, 'junk', {}, model]},
        {'modelSummaries': [model]},
        {'modelSummaries': 'oops'},
        {},
    )
    result = tool.list_foundation_models(
        by_provider='Anthropic', by_output_modality='TEXT', max_results=3, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == 'https://bedrock.eu-west-1.amazonaws.com/foundation-models'
    assert request.params == {'byProvider': 'Anthropic', 'byOutputModality': 'TEXT'}
    assert result['total'] == 4
    assert [m['model_ref'] for m in result['models']] == ['model_1', 'model_3']
    assert result['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'anthropic.claude',
        'provider': 'Anthropic',
        'input_modalities': ['TEXT'],
        'output_modalities': ['TEXT'],
        'model_lifecycle': {'status': 'ACTIVE'},
        'model_arn': 'arn:aws:bedrock:eu-west-1::foundation-model/anthropic.claude',
    }
    assert result['models'][1] == {
        'model_ref': 'model_3',
        'model_name': '',
        'provider': '',
        'input_modalities': [],
        'output_modalities': [],
        'model_lifecycle': {},
        'model_arn': '',
    }
    plain = tool.list_foundation_models()
    assert transport.requests[1].params == {}
    assert 'model_arn' not in plain['models'][0]
    assert tool.list_foundation_models() == {'models': [], 'total': 0}
    assert tool.list_foundation_models() == {'models': [], 'total': 0}
    with pytest.raises(ValueError, match='max_results must be positive'):
        tool.list_foundation_models(max_results=0)


def test_converse_and_invoke_bodies() -> None:
    tool, transport = _bd({'output': {}}, {'output': {}}, {'ok': True}, {'ok': True})
    messages = [{'role': 'user', 'content': [{'text': 'hi'}]}]
    tool.converse(model_id='anthropic.claude-v2:1', messages=messages)
    tool.converse(
        model_id='m',
        messages=messages,
        system=[{'text': 'be brief'}],
        inference_config={'maxTokens': 100},
        tool_config={'tools': []},
    )
    first, second = transport.requests
    assert (first.method, first.url) == (
        'POST',
        'https://bedrock-runtime.eu-west-1.amazonaws.com/model/anthropic.claude-v2%3A1/converse',
    )
    assert first.json_body == {'messages': messages}
    assert second.json_body == {
        'messages': messages,
        'system': [{'text': 'be brief'}],
        'inferenceConfig': {'maxTokens': 100},
        'toolConfig': {'tools': []},
    }
    assert tool.invoke_model(model_id='m', body={'prompt': 'hi'}) == {
        'status': 200,
        'body': {'ok': True},
    }
    assert (
        tool.invoke_model(model_id='m', body={'prompt': 'hi'}, accept='application/x-ndjson')[
            'status'
        ]
        == 200
    )
    assert transport.requests[2].url.endswith('/model/m/invoke')
    assert transport.requests[2].headers['Accept'] == 'application/json'
    assert transport.requests[2].json_body == {'prompt': 'hi'}
    assert transport.requests[3].headers['Accept'] == 'application/x-ndjson'


def test_invoke_model_falls_back_to_text_for_non_json() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('plain output', status=200))
    tool = BedrockToolSet(region='eu-west-1', transport=transport)
    assert tool.invoke_model(model_id='m', body={}) == {'status': 200, 'body': 'plain output'}


def test_knowledge_bases_and_retrieve() -> None:
    kb = {
        'knowledgeBaseId': 'KB1',
        'knowledgeBaseArn': 'arn:aws:bedrock:eu-west-1:000000000000:knowledge-base/KB1',
        'name': 'Docs',
        'description': 'd',
        'status': 'ACTIVE',
        'updatedAt': 't',
    }
    tool, transport = _bd(
        {'knowledgeBaseSummaries': [kb, 'junk', {}], 'nextToken': 'n'},
        {'knowledgeBaseSummaries': [kb]},
        {'knowledgeBaseSummaries': 'oops'},
        {'results': []},
        {'results': []},
    )
    result = tool.list_knowledge_bases(max_results=5, include_ids=True)
    request = transport.requests[0]
    assert (request.method, request.json_body) == ('POST', {'maxResults': 5})
    assert result['nextToken'] == 'n'
    assert result['knowledge_bases'][0] == {
        'kb_ref': 'kb_1',
        'knowledge_base_id': 'KB1',
        'name': 'Docs',
        'description': 'd',
        'status': 'ACTIVE',
        'updated_at': 't',
        'knowledge_base_arn': 'arn:aws:bedrock:eu-west-1:000000000000:knowledge-base/KB1',
    }
    assert result['knowledge_bases'][1]['knowledge_base_id'] == ''
    assert 'knowledge_base_arn' not in tool.list_knowledge_bases()['knowledge_bases'][0]
    assert transport.requests[1].json_body == {'maxResults': 10}
    assert tool.list_knowledge_bases() == {'knowledge_bases': [], 'nextToken': None}
    tool.retrieve(knowledge_base_id='KB1', query={'text': 'what is x'})
    tool.retrieve(knowledge_base_id='KB1', query={'text': 'q'}, number_of_results=9)
    assert transport.requests[3].json_body == {
        'retrievalQuery': {'text': 'what is x'},
        'retrievalConfiguration': {'vectorSearchConfiguration': {'numberOfResults': 5}},
    }
    assert transport.requests[4].json_body['retrievalConfiguration'] == {
        'vectorSearchConfiguration': {'numberOfResults': 9}
    }


def test_validation_errors() -> None:
    tool, transport = _bd()
    calls = [
        (
            lambda: tool.converse(model_id='', messages=[{'a': 1}]),
            'model_id and messages must be non-empty',
        ),
        (
            lambda: tool.converse(model_id='m', messages=[]),
            'model_id and messages must be non-empty',
        ),
        (lambda: tool.invoke_model(model_id='', body={}), 'model_id must be a non-empty string'),
        (lambda: tool.list_knowledge_bases(max_results=0), 'max_results must be positive'),
        (
            lambda: tool.retrieve(knowledge_base_id='', query={}),
            'knowledge_base_id must be a non-empty string',
        ),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []

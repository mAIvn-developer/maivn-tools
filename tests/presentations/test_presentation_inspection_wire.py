"""Real SSE/local-tool execution preserves intake identities and public schemas."""

# ruff: noqa: SLF001 - private local composition is the boundary under test.

# pyright: reportPrivateUsage=false

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
from maivn import Agent, Client, RunOptions
from maivn._internal import inspection as bridge
from maivn._internal.wire import _function_tool_spec
from pptx import Presentation

from maivn_tools import PresentationsToolSet

if TYPE_CHECKING:
    from maivn._internal.models import StreamEvent

_EXPECTED_SLIDES = 2


@pytest.mark.parametrize('thread_id', [None, 'existing-thread'])
def test_stream_inspection_binds_exact_intake_without_wire_configuration(  # noqa: PLR0915 - end-to-end offline wire/source/native artifact fixture.
    tmp_path: Path,
    thread_id: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a fresh original intake can add an attributed hint through actual SSE."""
    # Preserve the SDK suite's isolation from an existing developer vault.
    monkeypatch.setenv('MAIVN_VAULT_DIRECTORY', str(tmp_path / 'vault'))
    tools = PresentationsToolSet(tmp_path)
    deck = tools.create_presentation('wire.pptx')
    tools.put_slide(deck, 'slide', {'anchor': 'end'})
    reference = tools.compose_artifact(deck, 'body', {'kind': 'text', 'text': 'Complete source'})
    tools.put_element(
        deck,
        'slide',
        'body',
        {'type': 'text', 'composition': reference, 'x': 1, 'y': 1, 'width': 8, 'height': 2},
    )
    tools.put_slide(deck, 'chart-slide', {'anchor': 'end'})
    chart = tools.compose_artifact(
        deck,
        'chart',
        {
            'kind': 'chart',
            'categories': ['April', 'June'],
            'series': [{'name': 'Revenue', 'values': [10.0, 12.0]}],
        },
    )
    tools.put_element(
        deck,
        'chart-slide',
        'chart',
        {'type': 'chart', 'composition': chart, 'x': 1, 'y': 1, 'width': 8, 'height': 4},
    )
    source_before = tools._workspace.load(deck)
    registered = Agent(name='offline', api_key='offline').add_toolset(tools)
    target = next(tool for tool in registered if tool.target == tools.inspect_layout)
    original_spec = _function_tool_spec(target)
    original_tools = [_function_tool_spec(tool) for tool in registered]
    seen: list[bridge.InspectionCall] = []

    async def review(
        _source: bridge.InspectionSource, call: bridge.InspectionCall
    ) -> bridge._SemanticReview:
        seen.append(call)
        assert call.invoke.messages[0]['content'] == 'Exact original request'
        assert cast('dict[str, object]', call.tool_call['lineage'])['invocation_id'] == 'inv-wire'
        return bridge._SemanticReview(
            bridge._RUBRIC_VERSION,
            (bridge._SemanticObservation('prose_presentation', 0, 'slide', 'body', 'body'),),
        )

    bridge._enroll_offline_reviewer(tools, review)
    bodies: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == 'POST':
            body = json.loads(request.content)
            bodies.append((request.url.path, body))
            if request.url.path == '/v1/invoke':
                return httpx.Response(202, json={'session_id': 'ses-wire', 'stream_position': 0})
            return httpx.Response(200, json={'accepted': True})
        if '/threads/' in request.url.path:
            return httpx.Response(200, json={'private_data': {}})
        call = {
            'call_id': 'call-wire',
            'spec_ref': {'tool_id': target.name, 'namespace': 'sdk', 'version': 'v1'},
            'arguments': {'presentation': deck},
            'lineage': {'session_id': 'ses-wire', 'invocation_id': 'inv-wire'},
        }
        events = [
            ('system_tool_start', {'tool_call': call}),
            (
                'final',
                {
                    'message': {
                        'message_id': 'final',
                        'role': 'assistant',
                        'content': 'done',
                        'ts': '2026-10-03T12:00:00Z',
                    },
                    'usage': {'input_tokens': 1, 'output_tokens': 1},
                },
            ),
        ]
        frames = ''
        for i, (kind, payload) in enumerate(events, 1):
            data = json.dumps({'type': kind, 'session_id': 'ses-wire', 'payload': payload})
            frames += f'id: {i}\nevent: {kind}\ndata: {data}\n\n'
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=frames)

    client = Client(
        api_key='offline', base_url='http://testserver', transport=httpx.MockTransport(handler)
    )

    async def run() -> list[StreamEvent]:
        return [
            event
            async for event in client.astream(
                'Exact original request', options=RunOptions(thread_id=thread_id), tools=registered
            )
        ]

    asyncio.run(run())
    assert len(seen) == (0 if thread_id else 1), bodies
    invoke = next(body for path, body in bodies if path == '/v1/invoke')
    assert 'inspection' not in json.dumps(invoke)
    assert invoke['tools'] == original_tools
    assert set(invoke['run_config']) == {'user_id', 'thread_id'}
    assert _function_tool_spec(target) == original_spec
    if seen:
        assert seen[0].invoke.messages[0]['message_id'] == invoke['messages'][0]['message_id']
    posted_results = [body for path, body in bodies if path != '/v1/invoke']
    assert bool(posted_results)
    assert ('semantic_review_prose_presentation' in json.dumps(posted_results)) is (not thread_id)
    assert tools._workspace.load(deck) == source_before
    generated = tools.render_presentation(deck)
    raw = Path(generated.path).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == generated.sha256
    assert generated.workspace is not None
    assert generated.workspace['source_revision']
    native = Presentation(generated.path)
    assert len(native.slides) == _EXPECTED_SLIDES
    assert cast('Any', native.slides[0].shapes[0]).text == 'Complete source'
    native_chart = cast('Any', native.slides[1].shapes[0]).chart
    assert [category.label for category in native_chart.plots[0].categories] == ['April', 'June']
    assert list(native_chart.series[0].values) == [10.0, 12.0]
    assert native_chart.series[0].name == 'Revenue'

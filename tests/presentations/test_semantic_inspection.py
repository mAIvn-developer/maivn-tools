"""Private local review runs through the real SDK owner dispatch, without rewriting source."""

# ruff: noqa: SLF001 - this suite tests private owner custody.
# pyright: reportPrivateUsage=false
from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from threading import Event
from typing import Any, cast

import pytest
from maivn import Agent
from maivn._internal import inspection as bridge
from maivn._internal.models import StreamEvent, ToolMetadata
from maivn._internal.tool_runtime import LocalToolRuntime
from maivn_contracts.tools import OkToolOutcome
from pptx import Presentation

from maivn_tools import PresentationsToolSet
from maivn_tools.connectors.artifacts.revisions import _write
from maivn_tools.connectors.presentations.layout import LayoutIssue
from maivn_tools.connectors.presentations.models import PresentationHandle
from tests.artifacts.test_revision_sources import _private_receipt, _receipt


def _deck(tmp_path: Path) -> tuple[PresentationsToolSet, PresentationHandle]:
    tools = PresentationsToolSet(tmp_path)
    deck = tools.create_presentation('semantic.pptx')
    tools.put_slide(deck, 'slide', {'anchor': 'end'})
    ref = tools.compose_artifact(deck, 'body', {'kind': 'text', 'text': r'April\u2013June'})
    tools.compose_artifact(deck, 'unused', {'kind': 'text', 'text': 'Requested unplaced label'})
    tools.put_element(
        deck,
        'slide',
        'body',
        {
            'type': 'text',
            'composition': ref,
            'x': 1,
            'y': 1,
            'width': 8,
            'height': 2,
        },
    )
    return tools, deck


def _event(name: str, deck: PresentationHandle, call_id: str = 'call-inspect') -> StreamEvent:
    return StreamEvent(
        position=1,
        event_type='system_tool_start',
        data={
            'payload': {
                'tool_call': {
                    'call_id': call_id,
                    'spec_ref': {'tool_id': name, 'namespace': 'sdk', 'version': 'v1'},
                    'arguments': {'presentation': deck},
                    'lineage': {'session_id': 'ses-review', 'invocation_id': 'inv-review'},
                }
            }
        },
    )


def _runtime(
    tools: PresentationsToolSet, *, thread_id: str | None = None
) -> tuple[LocalToolRuntime, ToolMetadata]:
    registered = Agent(name='offline', api_key='offline').add_toolset(tools)
    target = next(tool for tool in registered if tool.target == tools.inspect_layout)
    context = bridge.capture_invoke_inspection(
        'Show the requested label and literal code example.',
        private_data={'secret': 'LOCAL-SECRET'},
        thread_id=thread_id,
        project_id='project-local',
    )[1]
    assert context is not None
    return LocalToolRuntime(
        registered,
        private_data={'secret': 'LOCAL-SECRET'},
        thread_id=thread_id,
        inspection_context=context.accepted('ses-review'),
    ), target


def _restored(
    runtime: LocalToolRuntime,
    target: ToolMetadata,
    deck: PresentationHandle,
    outcome: object,
) -> list[LayoutIssue]:
    assert isinstance(outcome, OkToolOutcome)
    return cast(
        'list[LayoutIssue]',
        runtime._source_values(target, {'presentation': deck}).resolve(outcome.result),
    )


def test_actual_owner_review_appends_fixed_hint_and_preserves_native_text(tmp_path: Path) -> None:
    tools, deck = _deck(tmp_path)
    before = tools._workspace.load(deck)
    baseline = tools.inspect_layout(deck)
    seen: list[tuple[bridge.InspectionSource, bridge.InspectionCall]] = []

    async def review(
        source: bridge.InspectionSource, call: bridge.InspectionCall
    ) -> bridge._SemanticReview:
        seen.append((source, call))
        compositions = cast('dict[str, Any]', source.manifest['compositions'])
        assert compositions['unused']['text'] == 'Requested unplaced label'
        assert call.invoke.private_data['secret'] == 'LOCAL-SECRET'
        with pytest.raises(TypeError):
            compositions['body']['text'] = 'mutated'
        return bridge._SemanticReview(
            bridge._RUBRIC_VERSION,
            (bridge._SemanticObservation('intent_completeness', 0, 'slide', 'body', 'body'),),
        )

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)
    outcome = asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))
    assert isinstance(outcome, OkToolOutcome)
    restored = _restored(runtime, target, deck, outcome)
    assert restored[:-1] == baseline
    assert restored[-1]['code'] == 'semantic_review_intent_completeness'
    assert 'LOCAL-SECRET' not in repr(seen) + str(outcome.result)
    assert len(seen) == 1
    assert tools._workspace.load(deck) == before
    generated = tools.render_presentation(deck)
    assert cast('Any', Presentation(generated.path).slides[0].shapes[0]).text == r'April\u2013June'
    assert not inspect.iscoroutinefunction(tools.inspect_layout)


@pytest.mark.parametrize('change', ['aba', 'write', 'callback', 'malformed', 'refused', 'failure'])
def test_stale_or_unadmitted_review_preserves_current_baseline(tmp_path: Path, change: str) -> None:
    tools, deck = _deck(tmp_path)
    other = PresentationsToolSet(tmp_path)
    calls: list[bridge.InspectionCall] = []

    async def review(
        _source: bridge.InspectionSource, call: bridge.InspectionCall
    ) -> bridge._SemanticReview | None:
        calls.append(call)
        if change in {'aba', 'write'}:
            other.compose_artifact(deck, 'body', {'kind': 'text', 'text': 'Changed\nbody'})
            if change == 'aba':
                other.compose_artifact(deck, 'body', {'kind': 'text', 'text': r'April\u2013June'})
        if change == 'callback':
            bridge._enroll_offline_reviewer(tools, review)
        if change == 'malformed':
            return bridge._SemanticReview(
                bridge._RUBRIC_VERSION,
                (
                    bridge._SemanticObservation(
                        'prose_presentation', 0, 'slide', 'invented', 'body'
                    ),
                ),
            )
        if change == 'refused':
            return None
        if change == 'failure':
            message = 'LOCAL-SECRET'
            raise RuntimeError(message)
        return bridge._SemanticReview(
            bridge._RUBRIC_VERSION,
            (bridge._SemanticObservation('prose_presentation', 0, 'slide', 'body', 'body'),),
        )

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)
    outcome = asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))
    assert _restored(runtime, target, deck, outcome) == tools.inspect_layout(deck)
    assert len(calls) == 1


def test_delta_thread_has_no_complete_original_intent(tmp_path: Path) -> None:
    tools, deck = _deck(tmp_path)

    async def review(_source: bridge.InspectionSource, _call: bridge.InspectionCall) -> None:
        pytest.fail('delta-only thread cannot license original intent review')

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools, thread_id='existing-thread')
    result = asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))
    assert _restored(runtime, target, deck, result) == tools.inspect_layout(deck)


def test_write_generations_are_shared_and_count_revision_writer_and_discard(tmp_path: Path) -> None:
    tools, deck = _deck(tmp_path)
    workspace = tools._workspace
    assert hasattr(workspace, '_inspection_stamp'), 'shared workspace writes require ABA stamps'
    with workspace.lock:
        initial = workspace._inspection_stamp(deck)
        manifest = workspace.load(deck)
        _write(workspace.workspace_dir / f'{deck["presentation_id"]}.json', manifest)
        after = PresentationsToolSet(tmp_path)._workspace._inspection_stamp(deck)
        assert after.generation > initial.generation
        workspace.discard(deck)
        workspace.write(deck['presentation_id'], manifest)
        assert workspace._inspection_stamp(deck).generation > after.generation


def test_cancellation_reaches_reviewer_before_lane_releases(tmp_path: Path) -> None:
    tools, deck = _deck(tmp_path)

    async def run() -> None:
        entered, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def review(_source: bridge.InspectionSource, _call: bridge.InspectionCall) -> None:
            entered.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        bridge._enroll_offline_reviewer(tools, review)
        runtime, target = _runtime(tools)
        task = asyncio.create_task(runtime.outcome_for_event(_event(target.name, deck)))
        await entered.wait()
        task.cancel()
        try:
            await asyncio.wait_for(cancelled.wait(), 0.5)
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert cancelled.is_set()
        result = await runtime.outcome_for_event(_event(target.name, deck, 'second'))
        assert isinstance(result, OkToolOutcome)

    asyncio.run(run())


def test_private_resolution_drift_refuses_review(tmp_path: Path) -> None:
    tools, deck = _deck(tmp_path)
    seen: list[bridge.InspectionCall] = []

    async def review(_source: bridge.InspectionSource, call: bridge.InspectionCall) -> None:
        seen.append(call)

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)
    runtime._private_data['secret'] = 'changed local custody'
    result = asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))
    assert seen == []
    assert _restored(runtime, target, deck, result) == tools.inspect_layout(deck)


@pytest.mark.parametrize('private', [False, True])
def test_actual_receipt_writer_invalidates_pending_review(tmp_path: Path, *, private: bool) -> None:
    tools, deck = _deck(tmp_path)
    generated = tools.render_presentation(deck)
    initial = tools._workspace._inspection_stamp(deck)

    async def review(
        _source: bridge.InspectionSource, _call: bridge.InspectionCall
    ) -> bridge._SemanticReview:
        if private:
            tools.bind_private_generated_file_receipt(generated, _private_receipt(generated))
        else:
            tools.bind_generated_file_receipt(generated, _receipt(generated))
        return bridge._SemanticReview(
            bridge._RUBRIC_VERSION,
            (bridge._SemanticObservation('prose_presentation', 0, 'slide', 'body', 'body'),),
        )

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)
    result = asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))
    assert tools._workspace._inspection_stamp(deck).generation > initial.generation
    assert _restored(runtime, target, deck, result) == tools.inspect_layout(deck)


@pytest.mark.parametrize('private', [False, True])
def test_actual_resume_writer_registers_shared_generation(tmp_path: Path, *, private: bool) -> None:
    tools, deck = _deck(tmp_path / 'original')
    generated = tools.render_presentation(deck)
    archive = tools.export_generated_file_source(generated)
    fresh = PresentationsToolSet(tmp_path / 'fresh')
    if private:
        resumed = fresh.resume_private_artifact(_private_receipt(generated), source=archive)
    else:
        resumed = fresh.resume_artifact(_receipt(generated), source=archive)
    stamp = fresh._workspace._inspection_stamp(resumed)
    assert stamp.generation > 0
    assert PresentationsToolSet(tmp_path / 'fresh')._workspace._inspection_stamp(resumed) == stamp


@pytest.mark.parametrize('level', [0, 1, 2, 3, True, -1, 4])
def test_exact_rubric_labels_never_clear_deterministic_issues(tmp_path: Path, level: int) -> None:
    tools, deck = _deck(tmp_path)

    async def review(
        _source: bridge.InspectionSource, _call: bridge.InspectionCall
    ) -> bridge._SemanticReview:
        return bridge._SemanticReview(
            bridge._RUBRIC_VERSION,
            (bridge._SemanticObservation('prose_presentation', level, 'slide', 'body', 'body'),),
        )

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)
    result = asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))
    restored = _restored(runtime, target, deck, result)
    baseline = tools.inspect_layout(deck)
    assert restored[: len(baseline)] == baseline
    assert len(restored) == len(baseline) + (type(level) is int and level in range(3))


def test_cancelled_snapshot_worker_retains_lane_to_terminal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools, deck = _deck(tmp_path)
    entered, release = Event(), Event()
    seen: list[object] = []
    original_stamp = tools._workspace._inspection_stamp
    calls = 0

    def blocked_stamp(handle: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            release.wait()
        return original_stamp(cast('Any', handle))

    monkeypatch.setattr(tools._workspace, '_inspection_stamp', blocked_stamp)

    async def review(_source: bridge.InspectionSource, call: bridge.InspectionCall) -> None:
        seen.append(call.tool_call['call_id'])

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)

    async def run() -> None:
        first = asyncio.create_task(runtime.outcome_for_event(_event(target.name, deck, 'first')))
        await asyncio.wait_for(asyncio.to_thread(entered.wait), 1)
        first.cancel()
        second = asyncio.create_task(runtime.outcome_for_event(_event(target.name, deck, 'second')))
        try:
            await asyncio.sleep(0)
            assert not first.done()
            assert not second.done()
            first.cancel()
            await asyncio.sleep(0)
            assert not first.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await first
        result = await second
        assert isinstance(result, OkToolOutcome)
        assert seen == ['second']

    asyncio.run(run())


def test_reviewer_cancellation_survives_deleted_source_cleanup(tmp_path: Path) -> None:
    tools, deck = _deck(tmp_path)

    async def review(_source: bridge.InspectionSource, _call: bridge.InspectionCall) -> None:
        tools._workspace.discard(deck)
        raise asyncio.CancelledError

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))


@pytest.mark.parametrize(
    'mutation',
    [
        'complete_intent',
        'session_id',
        'deterministic_issues',
        'manifest',
        'stamp',
        'owner',
        'custody',
        'handle',
        'protected_projection',
        'raw_to_protected',
        'callback',
        'callback_code',
        'resolution_code',
    ],
)
def test_exposed_record_mutation_cannot_change_original_authority_or_issues(
    tmp_path: Path,
    mutation: str,
) -> None:
    tools, deck = _deck(tmp_path)
    baseline = tools.inspect_layout(deck)

    async def review(
        source: bridge.InspectionSource, call: bridge.InspectionCall
    ) -> bridge._SemanticReview:
        if mutation == 'complete_intent':
            object.__setattr__(call.invoke, mutation, False)
        elif mutation == 'session_id':
            object.__setattr__(call.invoke, mutation, 'unowned-other-root')
        elif mutation == 'callback':
            object.__setattr__(call.composition, 'callback', review)
            object.__setattr__(call, 'callback_identity', 0)
        elif mutation == 'callback_code':
            review.__code__ = review.__code__.replace(co_name='changed-review-implementation')
        elif mutation == 'resolution_code':
            selected = cast('Any', call.resolution_current)
            selected.__code__ = selected.__code__.replace(co_name='changed-custody-implementation')
        elif mutation == 'stamp':
            object.__setattr__(source.stamp, 'generation', -1)
        else:
            values: dict[str, object] = {
                'deterministic_issues': (),
                'manifest': {},
                'owner': object(),
                'custody': 'changed',
                'handle': {},
                'protected_projection': {},
                'raw_to_protected': {},
            }
            object.__setattr__(source, mutation, values[mutation])
        return bridge._SemanticReview(
            bridge._RUBRIC_VERSION,
            (bridge._SemanticObservation('prose_presentation', 0, 'slide', 'body', 'body'),),
        )

    bridge._enroll_offline_reviewer(tools, review)
    runtime, target = _runtime(tools)
    result = asyncio.run(runtime.outcome_for_event(_event(target.name, deck)))
    assert _restored(runtime, target, deck, result) == baseline

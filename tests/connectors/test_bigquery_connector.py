# pyright: strict
from __future__ import annotations

from typing import Any, cast

import pytest
from maivn import Agent
from maivn import toolify_options as get_toolify_options

from maivn_tools.connectors.bigquery import BigQueryToolSet
from maivn_tools.testing import MockTransport, json_response


def _connector() -> tuple[BigQueryToolSet, MockTransport]:
    transport = MockTransport()
    connector = BigQueryToolSet(token='t', project_id='my-proj', transport=transport)
    return connector, transport


def _make_agent() -> Agent:
    return Agent(name='t', api_key='key')


def test_bigquery_list_tools_register_first_class_output_schemas() -> None:
    connector, _ = _connector()
    agent = _make_agent()
    tools = agent.add_toolset(connector)

    schemas_by_name = {tool.name: tool.output_schema for tool in tools}
    # (tool name, expected array property key)
    expected: dict[str, str] = {
        'BIGQUERY_list_datasets': 'datasets',
        'BIGQUERY_list_tables': 'tables',
    }
    for name, array_key in expected.items():
        schema = schemas_by_name.get(name)
        assert isinstance(schema, dict), f'{name} missing first-class output_schema'
        properties = cast('dict[str, object]', schema['properties'])
        array_prop = cast('dict[str, object]', properties[array_key])
        assert array_prop['type'] == 'array', f'{name}.{array_key} should be an array'


def test_bigquery_output_schemas_not_published_through_metadata() -> None:
    connector, _ = _connector()
    for method in (connector.list_datasets, connector.list_tables):
        opts = get_toolify_options(method)
        assert opts is not None
        assert 'output_schema' not in opts.metadata


def _query_body(connector_kwargs: dict[str, Any], **call: Any) -> dict[str, Any]:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    connector = BigQueryToolSet(
        token='t', project_id='my-proj', transport=transport, **connector_kwargs
    )
    connector.run_query('SELECT 1', **call)
    return cast('dict[str, Any]', transport.requests[0].json_body)


def test_run_query_caps_billed_bytes_by_default() -> None:
    body = _query_body({})
    assert body['maximumBytesBilled'] == str(10 * 1024**3)


def test_run_query_cap_is_overridable_through_the_constructor() -> None:
    body = _query_body({'max_bytes_billed': 1_000_000})
    assert body['maximumBytesBilled'] == '1000000'


def test_dry_run_query_carries_the_cap_too() -> None:
    body = _query_body({}, dry_run=True)
    assert body['maximumBytesBilled'] == str(10 * 1024**3)
    assert body['dryRun'] is True


@pytest.mark.parametrize('bad', [0, -1, True, '5', None])
def test_max_bytes_billed_must_be_a_positive_int(bad: object) -> None:
    with pytest.raises(ValueError, match='max_bytes_billed'):
        BigQueryToolSet(token='t', project_id='p', max_bytes_billed=bad)  # type: ignore[arg-type]

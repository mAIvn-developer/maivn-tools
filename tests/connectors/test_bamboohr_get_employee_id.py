# pyright: strict
"""BambooHR get_employee validates its id like update_employee (U06-D36)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.bamboohr import BambooHRToolSet
from maivn_tools.testing import MockTransport, json_response


def _hr() -> tuple[BambooHRToolSet, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    return BambooHRToolSet(subdomain='acme', api_key='bhr-fake', transport=transport), transport


@pytest.mark.parametrize('bad', ['1/../../meta/users', 'abc', -3, True])
def test_a_non_numeric_or_non_positive_id_is_refused_before_any_request(bad: Any) -> None:
    hr, transport = _hr()

    with pytest.raises(ValueError, match='employee_id must be'):
        hr.get_employee(bad, fields=['firstName'])

    assert transport.requests == []


def test_a_numeric_string_or_listed_dict_resolves_to_the_id() -> None:
    hr, transport = _hr()
    transport.enqueue(json_response({}))

    hr.get_employee('7', fields=['firstName'])  # pyright: ignore[reportArgumentType]
    hr.get_employee({'employee_id': 8}, fields=['firstName'])  # pyright: ignore[reportArgumentType]

    assert [request.url.rsplit('/', 1)[1] for request in transport.requests] == ['7', '8']

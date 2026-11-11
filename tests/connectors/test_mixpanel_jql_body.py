# pyright: strict
"""Mixpanel JQL scripts reach the server intact (U06-D17)."""

from __future__ import annotations

from urllib.parse import parse_qs

from maivn_tools.connectors.mixpanel import MixpanelToolSet
from maivn_tools.testing import MockTransport, json_response

SCRIPT = "function main() { return Events({}).filter(e => e.a && e.b + 1 == 2 || e.c == '50%'); }"


def test_the_script_round_trips_through_form_decoding() -> None:
    transport = MockTransport()
    transport.enqueue(json_response([]))
    mixpanel = MixpanelToolSet(
        project_token='tok',
        service_account_user='user',
        service_account_secret='secret',
        project_id=1,
        transport=transport,
    )

    mixpanel.query_jql(script=SCRIPT)

    body = transport.requests[0].data
    assert body is not None
    assert parse_qs(body.decode()) == {'script': [SCRIPT]}

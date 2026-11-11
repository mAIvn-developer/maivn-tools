# pyright: strict
"""An Excel range address cannot break out of its OData string (U06-D33)."""

from __future__ import annotations

from urllib.parse import unquote

from maivn_tools.connectors.ms_excel import MicrosoftExcelToolSet
from maivn_tools.testing import MockTransport, json_response

HOSTILE = "A1')/x('"
QUOTED = "range(address='A1'')/x(''')"


def _excel() -> tuple[MicrosoftExcelToolSet, MockTransport]:
    transport = MockTransport()
    for _ in range(3):
        transport.enqueue(json_response({}))
    return MicrosoftExcelToolSet(token='t', transport=transport), transport


def test_quotes_in_addresses_are_doubled_in_every_range_tool() -> None:
    excel, transport = _excel()

    excel.get_range(item_id='item-1', worksheet='Sheet1', address=HOSTILE)
    excel.update_range(item_id='item-1', worksheet='Sheet1', address=HOSTILE, values=[[1]])
    excel.clear_range(item_id='item-1', worksheet='Sheet1', address=HOSTILE)

    for request in transport.requests:
        # The doubled-quote literal is percent-encoded into the one range segment (U06-D2).
        assert QUOTED in unquote(request.url)
        assert '/x(' not in request.url


def test_plain_addresses_are_unchanged() -> None:
    excel, transport = _excel()

    excel.get_range(item_id='item-1', worksheet='Sheet1', address='A1:B10')

    assert transport.requests[0].url.endswith("/worksheets/Sheet1/range(address='A1%3AB10')")

# pyright: strict
"""A partial Bitwarden update keeps the fields it was not given (U06-D28)."""

from __future__ import annotations

from maivn_tools.connectors.bitwarden import BitwardenToolSet
from maivn_tools.testing import MockTransport, json_response

CURRENT = {'id': 's-1', 'key': 'DB_URL', 'value': 'postgres://x', 'note': 'old'}


def _bitwarden(*bodies: object) -> tuple[BitwardenToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return BitwardenToolSet(
        access_token='t', organization_id='org-1', transport=transport
    ), transport


def test_a_note_only_update_keeps_key_and_value() -> None:
    bitwarden, transport = _bitwarden(CURRENT, {**CURRENT, 'note': 'rotated'})

    bitwarden.update_secret('s-1', note='rotated')

    read, write = transport.requests
    assert (read.method, read.json_body) == ('GET', {'id': 's-1'})
    assert write.method == 'PUT'
    assert write.json_body == {
        'id': 's-1',
        'key': 'DB_URL',
        'value': 'postgres://x',
        'note': 'rotated',
        'organizationId': 'org-1',
    }


def test_the_current_secret_may_come_in_a_data_envelope() -> None:
    bitwarden, transport = _bitwarden({'data': CURRENT}, {})

    bitwarden.update_secret('s-1', value='postgres://y')

    assert transport.requests[1].json_body['key'] == 'DB_URL'
    assert transport.requests[1].json_body['note'] == 'old'


def test_a_full_update_is_one_put() -> None:
    bitwarden, transport = _bitwarden({})

    bitwarden.update_secret('s-1', key='K', value='V', note='N')

    (write,) = transport.requests
    assert write.json_body['key'] == 'K'

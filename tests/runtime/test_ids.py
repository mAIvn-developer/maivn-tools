"""The shared id helpers match the connector copies they replaced."""

from __future__ import annotations

import pytest

from maivn_tools.runtime._ids import (
    coerce_resource_id,
    coerce_sku,
    coerce_string_id,
    extract_calendar_id,
    resolve_text_id,
    select_id_from_value,
    text_id_from,
)

KEYS = ('order_id', 'id')


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('  abc ', 'abc'),
        ('   ', None),
        ('', None),
        (0, None),
        (7, '7'),
        (True, None),
        (1.5, None),
        (None, None),
        ({'order_id': ' 9 '}, '9'),
        ({'order_id': 0, 'id': 4}, '4'),
        ({'other': 'x', 'id': 'k'}, 'k'),
        ({'wrap': {'id': 5}}, '5'),
        ({'wrap': 'plain'}, None),
        ([{}, {'id': 'a'}, 'b'], 'a'),
        (({'id': 3},), '3'),
        ({'wrap': [None, 12]}, '12'),
        ({}, None),
        ([], None),
    ],
)
def test_select_id_from_value(value: object, expected: str | None) -> None:
    assert select_id_from_value(value, KEYS) == expected


def test_coerce_resource_id_reads_raw_ids_then_field_then_id() -> None:
    assert coerce_resource_id(42, field='product_id') == 42
    assert coerce_resource_id('p-1', field='product_id') == 'p-1'
    assert coerce_resource_id({'product_id': 7, 'id': 8}, field='product_id') == 7
    assert coerce_resource_id({'product_id': '', 'id': 8}, field='product_id') == 8
    for bad in (0, '', {}, {'id': None}, [1], None):
        with pytest.raises(ValueError, match=r'^product_id is required \(got: '):
            coerce_resource_id(bad, field='product_id')


def test_coerce_sku_reads_raw_text_then_sku_then_product_sku() -> None:
    assert coerce_sku('SKU-1') == 'SKU-1'
    assert coerce_sku({'sku': 'A', 'product_sku': 'B'}) == 'A'
    assert coerce_sku({'sku': 3, 'product_sku': 'B'}) == 'B'
    for bad in ('', 5, {}, {'sku': ''}, None):
        with pytest.raises(ValueError, match=r'^sku is required \(got: '):
            coerce_sku(bad)


def test_coerce_string_id_accepts_text_records_and_lists() -> None:
    assert coerce_string_id('z1', field='zone_id') == 'z1'
    assert coerce_string_id({'zone_id': 'a', 'id': 'b'}, field='zone_id') == 'a'
    assert coerce_string_id({'id': 'b'}, field='zone_id') == 'b'
    assert coerce_string_id([{'id': 'c'}, 'd'], field='zone_id') == 'c'
    with pytest.raises(ValueError, match=r'^zone_id is required$'):
        coerce_string_id('', field='zone_id')
    bads: tuple[object, ...] = ([], {'id': 3}, 3, None)
    for bad in bads:
        with pytest.raises(ValueError, match=r'^zone_id must be a non-empty string'):
            coerce_string_id(bad, field='zone_id')


def test_extract_calendar_id() -> None:
    assert extract_calendar_id('primary') == 'primary'
    assert extract_calendar_id({'calendar_id': 'a', 'id': 'b'}) == 'a'
    assert extract_calendar_id({'id': 'b'}) == 'b'
    with pytest.raises(ValueError, match=r'^calendar_id must be a non-empty string$'):
        extract_calendar_id('')
    with pytest.raises(
        ValueError, match=r"^calendar dict must contain a non-empty 'calendar_id' or 'id'$"
    ):
        extract_calendar_id({'id': ''})
    with pytest.raises(ValueError, match=r'^calendar_id must be a string or dict with an id$'):
        extract_calendar_id(['primary'])


def test_resolve_text_id_searches_keys_then_nested_containers_depth_first() -> None:
    keys = ('payment_id', 'id')
    assert resolve_text_id('p1', keys=keys, provider='Acme') == 'p1'
    assert resolve_text_id({'id': 'b', 'payment_id': 'a'}, keys=keys, provider='Acme') == 'a'
    assert (
        resolve_text_id({'x': [{'y': 1}, ({'id': 'deep'},)]}, keys=keys, provider='Acme') == 'deep'
    )
    assert resolve_text_id([{}, '', 'second'], keys=keys, provider='Acme') == 'second'
    bads: tuple[object, ...] = ('', 7, None, {'id': 7}, [], ({'id': ''},))
    for bad in bads:
        with pytest.raises(ValueError, match=r'^could not resolve a Acme ID from the given input$'):
            resolve_text_id(bad, keys=keys, provider='Acme')


def test_text_id_from_reads_text_then_record_keys_in_order() -> None:
    keys = ('chat_id', 'id')
    assert text_id_from('c1', keys, 'bad') == 'c1'
    assert text_id_from({'id': 'b', 'chat_id': 'a'}, keys, 'bad') == 'a'
    assert text_id_from({'chat_id': '', 'id': 'b'}, keys, 'bad') == 'b'


def test_text_id_from_raises_one_message_unless_overridden() -> None:
    bads: tuple[object, ...] = ('', {}, {'id': 3}, 3, None, ['c1'])
    for bad in bads:
        with pytest.raises(ValueError, match=r'^bad$'):
            text_id_from(bad, ('id',), 'bad')
    with pytest.raises(ValueError, match=r'^empty$'):
        text_id_from('', ('id',), 'bad', empty='empty', missing='missing')
    with pytest.raises(ValueError, match=r'^missing$'):
        text_id_from({'id': ''}, ('id',), 'bad', empty='empty', missing='missing')
    with pytest.raises(ValueError, match=r'^bad$'):
        text_id_from(7, ('id',), 'bad', empty='empty', missing='missing')

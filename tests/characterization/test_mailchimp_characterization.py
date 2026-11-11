# pyright: strict
"""Characterization tests for the Mailchimp connector (U06 child B)."""

from __future__ import annotations

import base64
import hashlib
from typing import Any

import pytest

from maivn_tools.connectors.mailchimp import MailchimpToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://us19.api.mailchimp.com/3.0'


def _mc(*bodies: Any, **kwargs: Any) -> tuple[MailchimpToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    options: dict[str, Any] = {'api_key': 'abc123-us19'}
    options.update(kwargs)
    return MailchimpToolSet(transport=transport, **options), transport


def _md5(email: str) -> str:
    return hashlib.md5(email.encode()).hexdigest()  # noqa: S324 - Mailchimp's subscriber hash


# MARK: - Construction


def test_data_center_is_inferred_from_the_key_and_auth_is_basic() -> None:
    mc, transport = _mc({'health_status': 'ok'})
    mc.ping()
    request = transport.requests[0]
    assert request.url == f'{BASE}/ping'
    expected = base64.b64encode(b'anystring:abc123-us19').decode()
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert mc.client.auth is not None


def test_explicit_data_center_wins_and_missing_one_is_rejected() -> None:
    mc, transport = _mc({}, api_key='nodash', data_center='eu1')
    mc.ping()
    assert transport.requests[0].url == 'https://eu1.api.mailchimp.com/3.0/ping'
    with pytest.raises(ValueError, match='data_center could not be inferred from api_key'):
        MailchimpToolSet(api_key='nodash')
    with pytest.raises(ValueError, match='data_center could not be inferred from api_key'):
        MailchimpToolSet(api_key='trailing-')
    with pytest.raises(ValueError, match='api_key is required'):
        MailchimpToolSet(api_key='')


# MARK: - Audiences and members


def test_list_lists_summaries() -> None:
    mc, transport = _mc(
        {
            'lists': [
                {
                    'id': 'L1',
                    'name': 'News',
                    'stats': {'member_count': 10, 'unsubscribe_count': 2},
                    'date_created': 'd',
                },
                'junk',
                {'id': 'L3', 'stats': 'bad'},
            ],
            'total_items': 3,
        },
        {'lists': None},
        {'lists': [], 'raw': True},
    )
    result = mc.list_lists(count=5, offset=2, include_ids=True)
    assert mc.list_lists() == {'lists': [], 'count': 0, 'total_items': None}
    assert transport.requests[0].url == f'{BASE}/lists'
    assert transport.requests[0].params == {'count': 5, 'offset': 2}
    assert result['total_items'] == 3
    assert result['count'] == 2
    assert result['lists'][0] == {
        'list_ref': 'list_1',
        'name': 'News',
        'member_count': 10,
        'unsubscribe_count': 2,
        'date_created': 'd',
        'list_id': 'L1',
    }
    assert result['lists'][1]['list_ref'] == 'list_3'
    assert result['lists'][1]['member_count'] == 0
    assert mc.list_lists(include_raw=True) == {'lists': [], 'raw': True}
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='count must be between 1 and 1000'):
            mc.list_lists(count=bad)


def test_list_summaries_hide_ids_by_default() -> None:
    mc, _ = _mc({'lists': [{'id': 'L1'}]})
    assert 'list_id' not in mc.list_lists()['lists'][0]


def test_list_members_summaries() -> None:
    mc, transport = _mc(
        {
            'members': [
                {
                    'id': 'h1',
                    'unique_email_id': 'u1',
                    'email_address': 'ann@example.test',
                    'status': 'subscribed',
                    'merge_fields': {'FNAME': 'Ann', 'LNAME': 'Lee'},
                    'timestamp_signup': 's',
                    'last_changed': 'c',
                },
                'junk',
                {'email_address': 'bob@example.test', 'merge_fields': 'bad'},
            ],
            'total_items': 2,
        },
        {'members': None},
        {'members': [], 'raw': True},
    )
    result = mc.list_members('L1', status='subscribed', count=3, offset=1, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/lists/L1/members'
    assert request.params == {'count': 3, 'offset': 1, 'status': 'subscribed'}
    assert result['subscribers'][0] == {
        'subscriber_ref': 'subscriber_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'status': 'subscribed',
        'timestamp_signup': 's',
        'last_changed': 'c',
        'subscriber_id': 'h1',
        'unique_email_id': 'u1',
    }
    assert result['subscribers'][1]['subscriber_ref'] == 'subscriber_3'
    assert result['subscribers'][1]['name'] == 'bob@example.test'
    mc.list_members('L1')
    assert transport.requests[1].params == {'count': 10, 'offset': 0}
    assert mc.list_members('L1', include_raw=True) == {'members': [], 'raw': True}
    with pytest.raises(ValueError, match='list_id must be a non-empty string'):
        mc.list_members('')
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='count must be between 1 and 1000'):
            mc.list_members('L1', count=bad)


def test_member_summaries_hide_ids_by_default() -> None:
    mc, _ = _mc({'members': [{'id': 'h1', 'email_address': 'a@example.test'}]})
    summary = mc.list_members('L1')['subscribers'][0]
    assert 'subscriber_id' not in summary
    assert 'unique_email_id' not in summary


def test_upsert_and_archive_member_use_the_lowercase_md5_subscriber_hash() -> None:
    mc, transport = _mc({'id': 'h'}, {'id': 'h'}, {})
    mc.upsert_member(
        'L1',
        email='Ann@Example.Test',
        status='pending',
        merge_fields={'FNAME': 'Ann'},
        tags=['vip'],
    )
    mc.upsert_member('L1', email='bob@example.test')
    assert mc.archive_member('L1', email='Ann@Example.Test') == {
        'list_id': 'L1',
        'email': 'Ann@Example.Test',
        'archived': True,
        'status': 200,
    }
    full, bare, archive = transport.requests
    assert (full.method, full.url) == (
        'PUT',
        f'{BASE}/lists/L1/members/{_md5("ann@example.test")}',
    )
    assert full.json_body == {
        'email_address': 'Ann@Example.Test',
        'status_if_new': 'pending',
        'merge_fields': {'FNAME': 'Ann'},
        'tags': ['vip'],
    }
    assert bare.json_body == {'email_address': 'bob@example.test', 'status_if_new': 'subscribed'}
    assert (archive.method, archive.url) == (
        'DELETE',
        f'{BASE}/lists/L1/members/{_md5("ann@example.test")}',
    )
    for call in (
        lambda: mc.upsert_member('', email='a@example.test'),
        lambda: mc.upsert_member('L1', email=''),
        lambda: mc.archive_member('', email='a@example.test'),
        lambda: mc.archive_member('L1', email=''),
    ):
        with pytest.raises(ValueError, match='list_id and email must be non-empty'):
            call()


# MARK: - Campaigns


def test_list_campaigns_summaries() -> None:
    mc, transport = _mc(
        {
            'campaigns': [
                {
                    'id': 'C1',
                    'type': 'regular',
                    'status': 'sent',
                    'send_time': 't',
                    'emails_sent': 100,
                    'settings': {'title': 'Spring', 'subject_line': 'Hello'},
                },
                'junk',
                {'id': 'C3', 'settings': 'bad'},
            ],
            'total_items': 2,
        },
        {'campaigns': None},
        {'campaigns': [], 'raw': True},
    )
    result = mc.list_campaigns(status='sent', count=3, offset=1, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/campaigns'
    assert request.params == {'count': 3, 'offset': 1, 'status': 'sent'}
    assert result['total_items'] == 2
    assert result['campaigns'][0] == {
        'campaign_ref': 'campaign_1',
        'title': 'Spring',
        'subject_line': 'Hello',
        'type': 'regular',
        'status': 'sent',
        'send_time': 't',
        'emails_sent': 100,
        'campaign_id': 'C1',
    }
    assert result['campaigns'][1]['campaign_ref'] == 'campaign_3'
    assert result['campaigns'][1]['title'] == ''
    plain = mc.list_campaigns()
    assert transport.requests[1].params == {'count': 10, 'offset': 0}
    assert plain['campaigns'] == []
    assert mc.list_campaigns(include_raw=True) == {'campaigns': [], 'raw': True}
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='count must be between 1 and 1000'):
            mc.list_campaigns(count=bad)


def test_campaign_summaries_hide_ids_by_default() -> None:
    mc, _ = _mc({'campaigns': [{'id': 'C1'}]})
    assert 'campaign_id' not in mc.list_campaigns()['campaigns'][0]


def test_campaign_lifecycle_requests() -> None:
    mc, transport = _mc({'id': 'C1'}, {}, {}, {})
    mc.create_campaign({'type': 'regular'})
    assert mc.send_campaign('C1') == {'id': 'C1', 'sent': True, 'status': 200}
    assert mc.schedule_campaign('C1', schedule_time='2026-12-01T10:00:00+00:00') == {
        'id': 'C1',
        'scheduled': True,
        'status': 200,
    }
    assert mc.delete_campaign('C1') == {'id': 'C1', 'deleted': True}
    create, send, schedule, delete = transport.requests
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{BASE}/campaigns',
        {'type': 'regular'},
    )
    assert (send.method, send.url) == ('POST', f'{BASE}/campaigns/C1/actions/send')
    assert (schedule.url, schedule.json_body) == (
        f'{BASE}/campaigns/C1/actions/schedule',
        {'schedule_time': '2026-12-01T10:00:00+00:00'},
    )
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/campaigns/C1')
    with pytest.raises(ValueError, match='payload must be non-empty'):
        mc.create_campaign({})
    with pytest.raises(ValueError, match='campaign_id must be a non-empty string'):
        mc.send_campaign('')
    with pytest.raises(ValueError, match='campaign_id and schedule_time must be non-empty'):
        mc.schedule_campaign('', schedule_time='t')
    with pytest.raises(ValueError, match='campaign_id and schedule_time must be non-empty'):
        mc.schedule_campaign('C1', schedule_time='')
    with pytest.raises(ValueError, match='campaign_id must be a non-empty string'):
        mc.delete_campaign('')


def test_templates_and_reports() -> None:
    mc, transport = _mc({}, {}, {}, {})
    mc.list_templates(count=5, offset=1)
    mc.list_reports()
    mc.get_report('C1')
    assert [(r.url, r.params) for r in transport.requests[:2]] == [
        (f'{BASE}/templates', {'count': 5, 'offset': 1}),
        (f'{BASE}/reports', {'count': 10, 'offset': 0}),
    ]
    assert transport.requests[2].url == f'{BASE}/reports/C1'
    with pytest.raises(ValueError, match='campaign_id must be a non-empty string'):
        mc.get_report('')

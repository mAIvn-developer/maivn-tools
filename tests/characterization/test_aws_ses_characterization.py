# pyright: strict
"""Characterization tests for the Amazon SES v2 connector."""

from __future__ import annotations

import json
from typing import Any

import pytest

from maivn_tools.auth.base import AuthStrategy
from maivn_tools.connectors.aws_ses import AmazonSESToolSet
from maivn_tools.testing import MockTransport, json_response


class _Signer(AuthStrategy):
    def apply(self, request: dict[str, Any]) -> dict[str, Any]:
        headers = dict(request.get('headers') or {})
        headers['Authorization'] = 'AWS4-HMAC-SHA256 Credential=FAKE'
        request['headers'] = headers
        return request


def _kw(*items: dict[str, Any]) -> list[dict[str, Any]]:
    return list(items)


def _ses(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    kwargs.setdefault('region', 'eu-west-1')
    return AmazonSESToolSet(transport=transport, **kwargs), transport


def test_region_endpoint_base_url_and_auth_injection() -> None:
    with pytest.raises(ValueError, match='region is required'):
        AmazonSESToolSet(region='')
    tool, transport = _ses({})
    tool.get_account()
    assert transport.requests[0].url == 'https://email.eu-west-1.amazonaws.com/v2/email/account'
    assert 'Authorization' not in transport.requests[0].headers
    assert tool.client is tool.client
    custom, transport2 = _ses({}, base_url='http://localhost:4566/', auth=_Signer())
    custom.get_account()
    assert transport2.requests[0].url == 'http://localhost:4566/v2/email/account'
    assert transport2.requests[0].headers['Authorization'].startswith('AWS4-HMAC-SHA256')


def test_send_email_payloads_and_validation() -> None:
    tool, transport = _ses({'MessageId': 'm1'}, {'MessageId': 'm2'}, {'MessageId': 'm3'})
    assert tool.send_email(
        from_address='a@example.test', to=['b@example.test'], subject='Hi', text_body='plain'
    ) == {'MessageId': 'm1'}
    tool.send_email(
        from_address='a@example.test',
        to=['b@example.test', 'c@example.test'],
        subject='Hi',
        text_body='plain',
        html_body='<b>x</b>',
        cc=['d@example.test'],
        bcc=['e@example.test'],
        configuration_set_name='cfg',
        tags=[{'Name': 'campaign', 'Value': 'x'}],
    )
    tool.send_email(
        from_address='a@example.test', to=['b@example.test'], subject='Hi', html_body='<b>x</b>'
    )
    first, second, third = transport.requests
    assert (first.method, first.url) == (
        'POST',
        'https://email.eu-west-1.amazonaws.com/v2/email/outbound-emails',
    )
    assert first.json_body == {
        'FromEmailAddress': 'a@example.test',
        'Destination': {'ToAddresses': ['b@example.test']},
        'Content': {'Simple': {'Subject': {'Data': 'Hi'}, 'Body': {'Text': {'Data': 'plain'}}}},
    }
    assert second.json_body == {
        'FromEmailAddress': 'a@example.test',
        'Destination': {
            'ToAddresses': ['b@example.test', 'c@example.test'],
            'CcAddresses': ['d@example.test'],
            'BccAddresses': ['e@example.test'],
        },
        'Content': {
            'Simple': {
                'Subject': {'Data': 'Hi'},
                'Body': {'Text': {'Data': 'plain'}, 'Html': {'Data': '<b>x</b>'}},
            }
        },
        'ConfigurationSetName': 'cfg',
        'EmailTags': [{'Name': 'campaign', 'Value': 'x'}],
    }
    assert third.json_body['Content']['Simple']['Body'] == {'Html': {'Data': '<b>x</b>'}}
    for kwargs in _kw(
        {'from_address': '', 'to': ['b'], 'subject': 's', 'text_body': 't'},
        {'from_address': 'a', 'to': [], 'subject': 's', 'text_body': 't'},
        {'from_address': 'a', 'to': ['b'], 'subject': '', 'text_body': 't'},
    ):
        with pytest.raises(ValueError, match='from_address, to, and subject must be non-empty'):
            tool.send_email(**kwargs)
    with pytest.raises(ValueError, match='provide text_body or html_body'):
        tool.send_email(from_address='a', to=['b'], subject='s')
    assert len(transport.requests) == 3


def test_send_template_payload_serializes_data_as_json_text() -> None:
    tool, transport = _ses({}, {})
    tool.send_template(
        from_address='a@example.test',
        to=['b@example.test'],
        template_name='welcome',
        template_data={'name': 'Ada'},
    )
    tool.send_template(
        from_address='a@example.test',
        to=['b@example.test'],
        template_name='welcome',
        template_data={},
        configuration_set_name='cfg',
    )
    first, second = transport.requests
    template = first.json_body['Content']['Template']
    assert template['TemplateName'] == 'welcome'
    assert isinstance(template['TemplateData'], str)
    assert json.loads(template['TemplateData']) == {'name': 'Ada'}
    assert 'ConfigurationSetName' not in first.json_body
    assert second.json_body['ConfigurationSetName'] == 'cfg'
    for kwargs in _kw(
        {'from_address': '', 'to': ['b'], 'template_name': 't', 'template_data': {}},
        {'from_address': 'a', 'to': ['b'], 'template_name': '', 'template_data': {}},
        {'from_address': 'a', 'to': [], 'template_name': 't', 'template_data': {}},
    ):
        with pytest.raises(
            ValueError, match='from_address, template_name, and to must be non-empty'
        ):
            tool.send_template(**kwargs)
    assert len(transport.requests) == 2


def test_list_identities_params_summary_and_raw() -> None:
    identity = {
        'IdentityName': 'example.test',
        'IdentityType': 'DOMAIN',
        'SendingEnabled': True,
        'VerificationStatus': 'SUCCESS',
        'IdentityArn': 'arn:aws:ses:eu-west-1:000000000000:identity/example.test',
    }
    tool, transport = _ses(
        {'EmailIdentities': [identity, 'junk', {}], 'NextToken': 'n'},
        {'EmailIdentities': [identity]},
        {'raw': True},
        {'EmailIdentities': None},
    )
    result = tool.list_identities(page_size=5, next_token='t', include_ids=True)
    request = transport.requests[0]
    assert request.url == 'https://email.eu-west-1.amazonaws.com/v2/email/identities'
    assert request.params == {'PageSize': 5, 'NextToken': 't'}
    assert result['next_token'] == 'n'
    assert result['count'] == 2
    assert result['identities'][0] == {
        'identity_ref': 'identity_1',
        'identity_name': 'example.test',
        'identity_type': 'DOMAIN',
        'sending_enabled': True,
        'verification_status': 'SUCCESS',
        'identity_arn': 'arn:aws:ses:eu-west-1:000000000000:identity/example.test',
    }
    assert result['identities'][1]['identity_name'] == ''
    assert result['identities'][1]['sending_enabled'] is None
    plain = tool.list_identities()
    assert transport.requests[1].params == {'PageSize': 25}
    assert 'identity_arn' not in plain['identities'][0]
    assert tool.list_identities(include_raw=True) == {'raw': True}
    assert tool.list_identities() == {'identities': [], 'count': 0, 'next_token': None}


def test_list_templates_params_summary_and_raw() -> None:
    template = {'TemplateName': 'welcome', 'CreatedTimestamp': 't'}
    tool, transport = _ses(
        {'TemplatesMetadata': [template, 'junk', {}], 'NextToken': 'n'}, {'raw': 1}, {}
    )
    result = tool.list_templates(page_size=5, next_token='t')
    assert transport.requests[0].url == 'https://email.eu-west-1.amazonaws.com/v2/email/templates'
    assert transport.requests[0].params == {'PageSize': 5, 'NextToken': 't'}
    assert result == {
        'templates': [
            {'template_ref': 'template_1', 'template_name': 'welcome', 'created_timestamp': 't'},
            {'template_ref': 'template_3', 'template_name': '', 'created_timestamp': ''},
        ],
        'count': 2,
        'next_token': 'n',
    }
    assert tool.list_templates(include_raw=True) == {'raw': 1}
    assert tool.list_templates() == {'templates': [], 'count': 0, 'next_token': None}
    assert transport.requests[1].params == {'PageSize': 25}


def test_page_size_boundaries() -> None:
    tool, transport = _ses({}, {}, {}, {})
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='page_size must be between 1 and 1000'):
            tool.list_identities(page_size=bad)
        with pytest.raises(ValueError, match='page_size must be between 1 and 1000'):
            tool.list_suppressed_destinations(page_size=bad)
    for bad in (0, 101):
        with pytest.raises(ValueError, match='page_size must be between 1 and 100'):
            tool.list_templates(page_size=bad)
    assert transport.requests == []
    tool.list_identities(page_size=1000)
    tool.list_templates(page_size=100)
    tool.list_suppressed_destinations(page_size=1)
    assert [r.params['PageSize'] for r in transport.requests] == [1000, 100, 1]


def test_identity_template_and_suppression_requests() -> None:
    tool, transport = _ses(*[{'ok': True}] * 9)
    tool.get_identity('example.test')
    tool.create_identity('example.test')
    tool.delete_identity('example.test')
    tool.create_template(name='welcome', subject_part='Hi')
    tool.create_template(name='welcome', subject_part='Hi', text_part='t', html_part='<p>h</p>')
    tool.delete_template('welcome')
    tool.list_suppressed_destinations()
    tool.list_suppressed_destinations(page_size=5, next_token='n', reasons=['BOUNCE', 'COMPLAINT'])
    tool.remove_suppressed_destination('a@example.test')
    base = 'https://email.eu-west-1.amazonaws.com'
    got = [(r.method, r.url.removeprefix(base), r.params, r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/v2/email/identities/example.test', {}, None),
        ('POST', '/v2/email/identities', {}, {'EmailIdentity': 'example.test'}),
        ('DELETE', '/v2/email/identities/example.test', {}, None),
        (
            'POST',
            '/v2/email/templates',
            {},
            {'TemplateName': 'welcome', 'TemplateContent': {'Subject': 'Hi'}},
        ),
        (
            'POST',
            '/v2/email/templates',
            {},
            {
                'TemplateName': 'welcome',
                'TemplateContent': {'Subject': 'Hi', 'Text': 't', 'Html': '<p>h</p>'},
            },
        ),
        ('DELETE', '/v2/email/templates/welcome', {}, None),
        ('GET', '/v2/email/suppression/addresses', {'PageSize': 25}, None),
        (
            'GET',
            '/v2/email/suppression/addresses',
            {'PageSize': 5, 'NextToken': 'n', 'Reasons': 'BOUNCE,COMPLAINT'},
            None,
        ),
        ('DELETE', '/v2/email/suppression/addresses/a%40example.test', {}, None),
    ]


def test_required_identifier_validation() -> None:
    tool, transport = _ses()
    calls = [
        (lambda: tool.get_identity(''), 'identity must be a non-empty string'),
        (lambda: tool.create_identity(''), 'identity must be a non-empty string'),
        (lambda: tool.delete_identity(''), 'identity must be a non-empty string'),
        (
            lambda: tool.create_template(name='', subject_part='s'),
            'name and subject_part must be non-empty',
        ),
        (
            lambda: tool.create_template(name='n', subject_part=''),
            'name and subject_part must be non-empty',
        ),
        (lambda: tool.delete_template(''), 'name must be a non-empty string'),
        (lambda: tool.remove_suppressed_destination(''), 'email must be a non-empty string'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []

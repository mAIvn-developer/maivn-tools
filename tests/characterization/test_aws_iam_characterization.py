# pyright: strict
"""Characterization of the AWS IAM tools: signed form posts, XML parsing, name coercion."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

import pytest

from maivn_tools.connectors.aws_iam import AmazonIAMToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport

NS = 'https://iam.amazonaws.com/doc/2010-05-08/'


def _xml(body: str, *, status: int = 200) -> HttpResponse:
    return HttpResponse(
        status=status,
        headers={'Content-Type': 'text/xml'},
        body=body.encode('utf-8'),
        url='https://iam.amazonaws.com/',
    )


def _iam(session_token: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return (
        AmazonIAMToolSet(
            access_key='AKIAFAKEFAKEFAKE0000',
            secret_key='secret-fake-key',
            session_token=session_token,
            transport=transport,
        ),
        transport,
    )


def _form(transport: MockTransport, index: int = 0) -> dict[str, str]:
    data = transport.requests[index].data
    assert data is not None
    return {k: v[0] for k, v in parse_qs(data.decode()).items()}


def _list_response(action: str, container: str, items: str) -> str:
    return (
        f'<{action}Response xmlns="{NS}"><{action}Result><{container}>{items}'
        f'</{container}></{action}Result></{action}Response>'
    )


# MARK: - Construction and request signing


def test_constructor_requires_credentials() -> None:
    with pytest.raises(ValueError, match='access_key and secret_key are required'):
        AmazonIAMToolSet(access_key='', secret_key='s')
    with pytest.raises(ValueError, match='access_key and secret_key are required'):
        AmazonIAMToolSet(access_key='a', secret_key='')


def test_requests_are_sigv4_signed_form_posts_that_never_carry_the_secret() -> None:
    iam, transport = _iam(session_token='session-fake')
    transport.enqueue(_xml('<GetUserResponse/>'))
    iam.get_user()
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', 'https://iam.amazonaws.com/')
    assert request.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    assert request.headers['Authorization'].startswith(
        'AWS4-HMAC-SHA256 Credential=AKIAFAKEFAKEFAKE0000/'
    )
    assert '/us-east-1/iam/aws4_request' in request.headers['Authorization']
    assert request.headers['x-amz-security-token'] == 'session-fake'
    assert 'secret-fake-key' not in str(request.headers)
    assert _form(transport) == {'Action': 'GetUser', 'Version': '2010-05-08'}
    assert iam.client is iam.client


def test_no_security_token_header_without_a_session() -> None:
    iam, transport = _iam()
    transport.enqueue(_xml('<GetUserResponse/>'))
    iam.get_user()
    assert 'x-amz-security-token' not in transport.requests[0].headers


# MARK: - XML handling


def test_xml_responses_become_nested_dicts_with_repeated_keys_collected() -> None:
    iam, transport = _iam()
    transport.enqueue(
        _xml(
            f'<GetUserResponse xmlns="{NS}"><GetUserResult><User><UserName>alice</UserName>'
            '<Tag>a</Tag><Tag>b</Tag><Tag>c</Tag></User></GetUserResult></GetUserResponse>'
        )
    )
    result = iam.get_user(user_name='alice')
    assert result == {
        'GetUserResponse': {
            'GetUserResult': {'User': {'UserName': 'alice', 'Tag': ['a', 'b', 'c']}}
        }
    }
    assert _form(transport)['UserName'] == 'alice'


def test_doctype_declarations_are_rejected_and_the_raw_body_returned() -> None:
    iam, transport = _iam()
    hostile = (
        '<?xml version="1.0"?><!DOCTYPE lol [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
        '<GetUserResponse>&b;</GetUserResponse>'
    )
    transport.enqueue(_xml(hostile))
    result = iam.get_user()
    assert result == {'status': 200, 'body': hostile}


def test_malformed_xml_returns_status_and_body() -> None:
    iam, transport = _iam()
    transport.enqueue(_xml('not xml at all'))
    assert iam.get_user() == {'status': 200, 'body': 'not xml at all'}


# MARK: - Listing tools


def test_list_users_parameters_and_summaries() -> None:
    iam, transport = _iam()
    users = (
        '<member><UserName>alice</UserName><Path>/eng/</Path><UserId>AID1</UserId>'
        '<Arn>arn:aws:iam::123456789012:user/eng/alice</Arn></member>'
        '<member><UserName>bob</UserName></member>'
    )
    transport.enqueue(_xml(_list_response('ListUsers', 'Users', users)))
    transport.enqueue(_xml(_list_response('ListUsers', 'Users', users)))
    transport.enqueue(_xml('<Other/>'))
    transport.enqueue(_xml('<ListUsersResponse/>'))
    result = iam.list_users(path_prefix='/eng/', max_items=10, marker='m1', include_ids=True)
    plain = iam.list_users()
    assert _form(transport) == {
        'Action': 'ListUsers',
        'Version': '2010-05-08',
        'MaxItems': '10',
        'PathPrefix': '/eng/',
        'Marker': 'm1',
    }
    assert _form(transport, 1)['MaxItems'] == '25'
    assert 'PathPrefix' not in _form(transport, 1)
    alice, bob = result['users']
    assert alice == {
        'user_ref': 'user_1',
        'user_name': 'alice',
        'path': '/eng/',
        'create_date': '',
        'password_last_used': '',
        'user_id': 'AID1',
        'arn': 'arn:aws:iam::123456789012:user/eng/alice',
    }
    assert bob['user_name'] == 'bob'
    assert 'user_id' not in plain['users'][0]
    assert iam.list_users() == {'users': []}
    assert iam.list_users() == {'users': []}


def test_list_users_raw_and_validation_and_summary_cap() -> None:
    iam, transport = _iam()
    body = _list_response('ListUsers', 'Users', '<member><UserName>a</UserName></member>')
    transport.enqueue(_xml(body))
    transport.enqueue(_xml(body))
    raw = iam.list_users(include_metadata=False, max_items=500)
    assert 'ListUsersResponse' in raw
    assert _form(transport)['MaxItems'] == '500'
    iam.list_users(max_items=500)
    assert int(_form(transport, 1)['MaxItems']) < 500
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='max_items must be between 1 and 1000'):
            iam.list_users(max_items=bad)
        with pytest.raises(ValueError, match='max_items must be between 1 and 1000'):
            iam.list_roles(max_items=bad)
        with pytest.raises(ValueError, match='max_items must be between 1 and 1000'):
            iam.list_policies(max_items=bad)
    assert len(transport.requests) == 2


def test_list_roles_parameters_and_summaries() -> None:
    iam, transport = _iam()
    roles = (
        '<member><RoleName>deployer</RoleName><Path>/ci/</Path><Description>CI</Description>'
        '<MaxSessionDuration>3600</MaxSessionDuration><RoleId>AR1</RoleId>'
        '<Arn>arn:aws:iam::123456789012:role/ci/deployer</Arn></member>'
    )
    transport.enqueue(_xml(_list_response('ListRoles', 'Roles', roles)))
    transport.enqueue(_xml(_list_response('ListRoles', 'Roles', roles)))
    transport.enqueue(_xml('<ListRolesResponse/>'))
    ids = iam.list_roles(path_prefix='/ci/', marker='m', include_ids=True)
    plain = iam.list_roles()
    raw = iam.list_roles(include_metadata=False)
    assert _form(transport) == {
        'Action': 'ListRoles',
        'Version': '2010-05-08',
        'MaxItems': '25',
        'PathPrefix': '/ci/',
        'Marker': 'm',
    }
    assert ids['roles'][0] == {
        'role_ref': 'role_1',
        'role_name': 'deployer',
        'path': '/ci/',
        'description': 'CI',
        'create_date': '',
        'max_session_duration': '3600',
        'role_id': 'AR1',
        'arn': 'arn:aws:iam::123456789012:role/ci/deployer',
    }
    assert 'role_id' not in plain['roles'][0]
    assert raw == {'ListRolesResponse': {}}


def test_list_policies_parameters_and_summaries() -> None:
    iam, transport = _iam()
    policies = (
        '<member><PolicyName>ReadOnly</PolicyName><Arn>arn:aws:iam::aws:policy/ReadOnly</Arn>'
        '<PolicyId>ANPA1</PolicyId><AttachmentCount>2</AttachmentCount>'
        '<IsAttachable>true</IsAttachable></member>'
    )
    transport.enqueue(_xml(_list_response('ListPolicies', 'Policies', policies)))
    transport.enqueue(_xml(_list_response('ListPolicies', 'Policies', policies)))
    transport.enqueue(_xml('<ListPoliciesResponse/>'))
    ids = iam.list_policies(scope='Local', only_attached=True, marker='m', include_ids=True)
    plain = iam.list_policies()
    raw = iam.list_policies(include_metadata=False)
    assert _form(transport) == {
        'Action': 'ListPolicies',
        'Version': '2010-05-08',
        'Scope': 'Local',
        'OnlyAttached': 'true',
        'MaxItems': '25',
        'Marker': 'm',
    }
    assert _form(transport, 1)['OnlyAttached'] == 'false'
    assert 'Marker' not in _form(transport, 1)
    assert ids['policies'][0]['policy_arn'] == 'arn:aws:iam::aws:policy/ReadOnly'
    assert ids['policies'][0]['policy_id'] == 'ANPA1'
    assert ids['policies'][0]['attachment_count'] == '2'
    assert 'policy_arn' not in plain['policies'][0]
    assert raw == {'ListPoliciesResponse': {}}
    with pytest.raises(ValueError, match='scope must be All/AWS/Local'):
        iam.list_policies(scope='Everything')


# MARK: - Mutating tools and name coercion


def test_user_and_role_lifecycle_requests() -> None:
    iam, transport = _iam()
    for _ in range(8):
        transport.enqueue(_xml('<Ok/>'))
    iam.create_user(user_name='alice')
    iam.create_user(user_name='bob', path='/eng/', permissions_boundary='arn:aws:iam::1:policy/pb')
    iam.delete_user('alice')
    iam.create_role(role_name='r', assume_role_policy_document='{"Version":"2012-10-17"}')
    iam.create_role(
        role_name='r2',
        assume_role_policy_document='{}',
        path='/ci/',
        description='CI role',
        max_session_duration=7200,
    )
    iam.get_role({'RoleName': 'r'})
    iam.delete_role(['r'])
    iam.get_policy({'Arn': 'arn:aws:iam::aws:policy/ReadOnly'})
    forms = [_form(transport, i) for i in range(8)]
    assert forms[0]['Action'] == 'CreateUser'
    assert 'Path' not in forms[0]
    assert forms[1]['Path'] == '/eng/'
    assert forms[1]['PermissionsBoundary'] == 'arn:aws:iam::1:policy/pb'
    assert forms[2] == {'Action': 'DeleteUser', 'Version': '2010-05-08', 'UserName': 'alice'}
    assert forms[3]['AssumeRolePolicyDocument'] == '{"Version":"2012-10-17"}'
    assert 'Description' not in forms[3]
    assert forms[4]['Description'] == 'CI role'
    assert forms[4]['MaxSessionDuration'] == '7200'
    assert forms[4]['Path'] == '/ci/'
    assert forms[5]['RoleName'] == 'r'
    assert forms[6]['Action'] == 'DeleteRole'
    assert forms[7]['PolicyArn'] == 'arn:aws:iam::aws:policy/ReadOnly'
    with pytest.raises(ValueError, match='user_name is required'):
        iam.create_user(user_name='')
    with pytest.raises(ValueError, match='role_name and assume_role_policy_document are required'):
        iam.create_role(role_name='', assume_role_policy_document='{}')


def test_attachment_and_access_key_requests() -> None:
    iam, transport = _iam()
    for _ in range(5):
        transport.enqueue(_xml('<Ok/>'))
    arn = 'arn:aws:iam::aws:policy/ReadOnly'
    iam.attach_user_policy(user_name={'UserName': 'alice'}, policy_arn={'PolicyArn': arn})
    iam.attach_role_policy(role_name={'name': 'r'}, policy_arn={'arn': arn})
    iam.detach_user_policy(user_name=[{'user_name': 'alice'}], policy_arn=[arn])
    iam.create_access_key(user_name='alice')
    iam.delete_access_key(user_name='alice', access_key_id='AKIAOLDOLDOLDOLD0000')
    forms = [_form(transport, i) for i in range(5)]
    assert forms[0] == {
        'Action': 'AttachUserPolicy',
        'Version': '2010-05-08',
        'UserName': 'alice',
        'PolicyArn': arn,
    }
    assert forms[1]['Action'] == 'AttachRolePolicy'
    assert forms[1]['RoleName'] == 'r'
    assert forms[2]['Action'] == 'DetachUserPolicy'
    assert forms[3] == {'Action': 'CreateAccessKey', 'Version': '2010-05-08', 'UserName': 'alice'}
    assert forms[4]['AccessKeyId'] == 'AKIAOLDOLDOLDOLD0000'
    with pytest.raises(ValueError, match='access_key_id is required'):
        iam.delete_access_key(user_name='alice', access_key_id='')


_BAD_NAMES: list[Any] = ['', {}, {'UserName': ''}, [], 7, None]


@pytest.mark.parametrize('candidate', _BAD_NAMES)
def test_name_coercion_failures(candidate: Any) -> None:
    iam, transport = _iam()
    with pytest.raises(ValueError, match='user_name'):
        iam.delete_user(candidate)
    assert transport.requests == []


def test_a_form_value_cannot_inject_additional_parameters() -> None:
    iam, transport = _iam()
    transport.enqueue(_xml('<Ok/>'))
    iam.create_user(user_name='alice&Action=DeleteUser&UserName=root')
    form = _form(transport)
    assert form['Action'] == 'CreateUser'
    assert form['UserName'] == 'alice&Action=DeleteUser&UserName=root'


def test_stray_text_members_are_skipped_in_listings() -> None:
    iam, transport = _iam()
    transport.enqueue(
        _xml(
            _list_response(
                'ListUsers',
                'Users',
                '<member>stray</member><member><UserName>a</UserName></member>',
            )
        )
    )
    transport.enqueue(
        _xml(
            _list_response(
                'ListRoles',
                'Roles',
                '<member>stray</member><member><RoleName>r</RoleName></member>',
            )
        )
    )
    transport.enqueue(
        _xml(
            _list_response(
                'ListPolicies',
                'Policies',
                '<member>stray</member><member><PolicyName>p</PolicyName></member>',
            )
        )
    )
    users = iam.list_users()['users']
    roles = iam.list_roles()['roles']
    policies = iam.list_policies()['policies']
    assert [(u['user_ref'], u['user_name']) for u in users] == [('user_2', 'a')]
    assert [(r['role_ref'], r['role_name']) for r in roles] == [('role_2', 'r')]
    assert [(p['policy_ref'], p['policy_name']) for p in policies] == [('policy_2', 'p')]

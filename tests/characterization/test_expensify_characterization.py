# pyright: strict, reportPrivateUsage=false
"""Characterization of the Expensify tools: job descriptions, file-name hand-off, policies."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs

import pytest

from maivn_tools.connectors.expensify import ExpensifyToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, RecordedRequest, json_response, text_response

PATH = 'https://integrations.expensify.com/Integration-Server/ExpensifyIntegrations'
CREDENTIALS = {'partnerUserID': 'pid-fake', 'partnerUserSecret': 'psec-fake'}


def _ex() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    toolset = ExpensifyToolSet(
        partner_user_id='pid-fake', partner_user_secret='psec-fake', transport=transport
    )
    return toolset, transport


def _form(request: RecordedRequest) -> dict[str, str]:
    """Read the submitted form fields wherever the connector places them."""
    if 'requestJobDescription' in request.params:
        return {key: str(value) for key, value in request.params.items()}
    assert request.data is not None
    return {key: values[0] for key, values in parse_qs(request.data.decode()).items()}


def _job(request: RecordedRequest) -> dict[str, Any]:
    return json.loads(_form(request)['requestJobDescription'])


# MARK: - Construction


def test_constructor_requires_both_credentials() -> None:
    with pytest.raises(ValueError, match='partner_user_id and partner_user_secret are required'):
        ExpensifyToolSet(partner_user_id='', partner_user_secret='s')
    with pytest.raises(ValueError, match='partner_user_id and partner_user_secret are required'):
        ExpensifyToolSet(partner_user_id='p', partner_user_secret='')
    ex, transport = _ex()
    transport.enqueue(json_response({'policyList': []}))
    ex.get_policy_list()
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', PATH)
    assert _job(request)['credentials'] == CREDENTIALS
    assert 'Authorization' not in request.headers
    assert ex.client is ex.client
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    ExpensifyToolSet(
        partner_user_id='p',
        partner_user_secret='s',
        base_url='https://ex.example.test/',
        transport=custom_transport,
    ).get_policy_list()
    assert custom_transport.requests[0].url == (
        'https://ex.example.test/Integration-Server/ExpensifyIntegrations'
    )


# MARK: - Submission result shapes


def test_submit_returns_json_or_text_bodies() -> None:
    ex, transport = _ex()
    transport.enqueue(json_response({'policyList': [{'id': 'P1'}]}))
    transport.enqueue(text_response('not json at all', status=202))
    as_json = ex.get_policy_list()
    as_text = ex.get_policy_list()
    assert as_json == {'status': 200, 'body': {'policyList': [{'id': 'P1'}]}}
    assert as_text == {'status': 202, 'body': 'not json at all'}
    assert _job(transport.requests[0])['type'] == 'get'
    assert _job(transport.requests[0])['inputSettings'] == {'type': 'policyList'}


# MARK: - File exports


def test_export_report_downloads_the_returned_file() -> None:
    ex, transport = _ex()
    transport.enqueue(text_response('export_abc123.csv'))
    transport.enqueue(
        HttpResponse(status=200, headers={}, body=b'a,b\n1,2\n', url='https://example.test/')
    )
    result = ex.export_report(report_id='R1', file_extension='xlsx', template_ftl='<#list>')
    submit, download = transport.requests
    submitted = _job(submit)
    assert submitted['type'] == 'file'
    assert submitted['credentials'] == CREDENTIALS
    assert submitted['onReceive'] == {'immediateResponse': ['returnRandomFileName']}
    assert submitted['inputSettings'] == {
        'type': 'combinedReportData',
        'filters': {'reportIDList': 'R1'},
    }
    assert submitted['outputSettings'] == {'fileExtension': 'xlsx'}
    assert _form(submit)['template'] == '<#list>'
    assert _job(download) == {
        'credentials': CREDENTIALS,
        'type': 'download',
        'inputSettings': {
            'type': 'file',
            'fileName': 'export_abc123.csv',
            'fileSystem': 'integrationServer',
        },
    }
    assert 'template' not in _form(download)
    assert result == {'status': 200, 'body': 'a,b\n1,2\n'}


def test_file_name_extraction_rules() -> None:
    ex, transport = _ex()
    bodies: list[HttpResponse] = [
        json_response({'filename': 'from_json.csv'}),
        json_response({'fileName': 'camel.csv'}),
        json_response({'filename': '', 'fileName': 'fallback.csv'}),
        text_response('  padded.csv  \n'),
    ]
    for body in bodies:
        transport.enqueue(body)
        transport.enqueue(json_response({'downloaded': True}))
    for _ in range(4):
        ex.export_report(report_id='R1', template_ftl='t')
    downloads = transport.requests[1::2]
    assert [_job(r)['inputSettings']['fileName'] for r in downloads] == [
        'from_json.csv',
        'camel.csv',
        'fallback.csv',
        'padded.csv',
    ]


def test_responses_without_a_file_name_are_returned_as_is() -> None:
    ex, transport = _ex()
    unusable: list[HttpResponse] = [
        json_response({'responseCode': 500, 'responseMessage': 'bad'}),
        json_response({'filename': 5}),
        json_response(['x']),
        text_response('two\nlines'),
        text_response('{"broken": '),
        text_response('   '),
    ]
    for response in unusable:
        transport.enqueue(response)
    results = [ex.export_report(report_id='R1', template_ftl='t') for _ in unusable]
    assert len(transport.requests) == len(unusable)
    assert results[0] == {'status': 200, 'body': {'responseCode': 500, 'responseMessage': 'bad'}}
    assert results[3]['body'] == 'two\nlines'
    assert all(result['status'] == 200 for result in results)


def test_report_export_filters() -> None:
    ex, transport = _ex()
    for _ in range(3):
        transport.enqueue(json_response({'responseCode': 200}))
    ex.report_export(report_state='APPROVED', template_ftl='t')
    ex.report_export(
        report_state='REIMBURSED',
        template_ftl='t',
        file_extension='pdf',
        approved_after='2026-01-01',
        approved_before='2026-02-01',
        policy_id='P1',
    )
    ex.report_export(report_state='SUBMITTED', template_ftl='t', policy_id='P2')
    plain, filtered, policy_only = (_job(r) for r in transport.requests)
    assert plain['inputSettings'] == {'type': 'combinedReportData', 'reportState': 'APPROVED'}
    assert plain['outputSettings'] == {'fileExtension': 'csv'}
    assert filtered['inputSettings']['filters'] == {
        'approvedAfter': '2026-01-01',
        'approvedBefore': '2026-02-01',
        'policyIDList': ['P1'],
    }
    assert filtered['outputSettings'] == {'fileExtension': 'pdf'}
    assert policy_only['inputSettings']['filters'] == {'policyIDList': ['P2']}
    assert _form(transport.requests[0])['template'] == 't'


def test_export_argument_validation() -> None:
    ex, transport = _ex()
    with pytest.raises(ValueError, match='report_id must be a non-empty string'):
        ex.export_report(report_id='', template_ftl='t')
    with pytest.raises(ValueError, match='file_extension must be csv/pdf/xlsx'):
        ex.export_report(report_id='R1', file_extension='docx', template_ftl='t')
    with pytest.raises(ValueError, match='template_ftl must be a non-empty'):
        ex.export_report(report_id='R1', template_ftl='')
    with pytest.raises(ValueError, match='report_state must be a non-empty string'):
        ex.report_export(report_state='', template_ftl='t')
    with pytest.raises(ValueError, match='template_ftl must be a non-empty'):
        ex.report_export(report_state='APPROVED', template_ftl='')
    with pytest.raises(ValueError, match='file_extension must be csv/pdf/xlsx'):
        ex.report_export(report_state='APPROVED', template_ftl='t', file_extension='txt')
    assert transport.requests == []


# MARK: - Policies


def test_policy_reads_and_updates() -> None:
    ex, transport = _ex()
    for _ in range(3):
        transport.enqueue(json_response({'policyInfo': {}}))
    ex.get_policy('P1')
    ex.get_policy('P1', fields=['tags'])
    ex.update_policy(policy_id='P1', settings={'categories': {'Travel': {'enabled': True}}})
    default, custom, updated = (_job(r) for r in transport.requests)
    assert default['inputSettings'] == {
        'type': 'policy',
        'policyIDList': ['P1'],
        'fields': ['categories', 'tags', 'tax', 'reportFields', 'employees'],
    }
    assert custom['inputSettings']['fields'] == ['tags']
    assert updated['type'] == 'update'
    assert updated['inputSettings'] == {'type': 'policy', 'policyID': 'P1'}
    assert updated['categories'] == {'Travel': {'enabled': True}}
    with pytest.raises(ValueError, match='policy_id must be a non-empty string'):
        ex.get_policy('')
    with pytest.raises(ValueError, match='policy_id and settings must be non-empty'):
        ex.update_policy(policy_id='', settings={'a': 1})
    with pytest.raises(ValueError, match='policy_id and settings must be non-empty'):
        ex.update_policy(policy_id='P1', settings={})
    assert len(transport.requests) == 3


@pytest.mark.parametrize('extension', ['csv', 'pdf', 'xlsx'])
def test_every_documented_export_extension_is_requested(extension: str) -> None:
    ex, transport = _ex()
    transport.enqueue(json_response({'responseCode': 200}))
    transport.enqueue(json_response({'responseCode': 200}))
    ex.export_report(report_id='R1', file_extension=extension, template_ftl='t')
    ex.report_export(report_state='APPROVED', file_extension=extension, template_ftl='t')
    exported, report_exported = (_job(r) for r in transport.requests)
    assert exported['outputSettings'] == {'fileExtension': extension}
    assert report_exported['outputSettings'] == {'fileExtension': extension}


def test_report_export_returns_the_submission_when_no_file_name_comes_back() -> None:
    ex, transport = _ex()
    transport.enqueue(json_response({'responseCode': 500, 'responseMessage': 'bad template'}))
    result = ex.report_export(report_state='APPROVED', template_ftl='t')
    assert len(transport.requests) == 1
    assert result == {
        'status': 200,
        'body': {'responseCode': 500, 'responseMessage': 'bad template'},
    }


def test_report_export_downloads_the_returned_file() -> None:
    ex, transport = _ex()
    transport.enqueue(text_response('export_def456.csv'))
    transport.enqueue(json_response({'downloaded': True}))
    result = ex.report_export(report_state='APPROVED', template_ftl='t')
    _, download = transport.requests
    assert _job(download)['inputSettings']['fileName'] == 'export_def456.csv'
    assert result == {'status': 200, 'body': {'downloaded': True}}

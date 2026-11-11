"""Constructor configuration values that land in URL paths are encoded once, in ``__init__``."""

from __future__ import annotations

import importlib
from typing import Any

import pytest

from maivn_tools.connectors.azure_devops import AzureDevOpsToolSet
from maivn_tools.connectors.bamboohr import BambooHRToolSet
from maivn_tools.testing import MockTransport, json_response

_BAD = 'a/b'
_ENCODED = 'a%2Fb'

# (module, class, extra kwargs, constructor kwarg under test, attribute holding it)
_CASES: list[tuple[str, str, dict[str, Any], str, str]] = [
    ('meta', 'MetaToolSet', {'access_token': 't'}, 'graph_version', '_version'),
    ('meta_ads', 'MetaAdsToolSet', {'access_token': 't'}, 'graph_version', '_version'),
    ('threads', 'ThreadsToolSet', {'access_token': 't'}, 'graph_version', '_version'),
    ('instagram', 'InstagramToolSet', {'access_token': 't'}, 'graph_version', '_version'),
    (
        'whatsapp',
        'WhatsAppBusinessToolSet',
        {'access_token': 't', 'phone_number_id': '1'},
        'graph_version',
        '_version',
    ),
    ('discord', 'DiscordToolSet', {'token': 't'}, 'api_version', '_version'),
    (
        'google_ads',
        'GoogleAdsToolSet',
        {'access_token': 't', 'developer_token': 'd', 'login_customer_id': None},
        'api_version',
        '_version',
    ),
    (
        'tableau',
        'TableauToolSet',
        {'server_url': 'https://t.example.com', 'auth_token': 't'},
        'site_id',
        '_site_id',
    ),
    (
        'dbt_cloud',
        'DbtCloudToolSet',
        {'api_token': 't'},
        'account_id',
        '_account_id',
    ),
    (
        'workday',
        'WorkdayToolSet',
        {'tenant_url': 'https://w.example.com', 'access_token': 't'},
        'tenant',
        '_tenant',
    ),
    ('chroma', 'ChromaToolSet', {}, 'tenant', '_tenant'),
    ('chroma', 'ChromaToolSet', {}, 'database', '_database'),
    ('twilio', 'TwilioToolSet', {'auth_token': 't'}, 'account_sid', '_account_sid'),
    ('statuspage', 'StatuspageToolSet', {'api_key': 'k'}, 'page_id', '_page_id'),
    ('quickbooks', 'QuickBooksToolSet', {'access_token': 't'}, 'realm_id', '_realm_id'),
    ('bigcommerce', 'BigCommerceToolSet', {'access_token': 't'}, 'store_hash', '_store_hash'),
    (
        'salesforce',
        'SalesforceToolSet',
        {'instance_url': 'https://s.example.com', 'token': 't'},
        'api_version',
        '_api_version',
    ),
    (
        'shopify',
        'ShopifyToolSet',
        {'shop': 's', 'access_token': 't'},
        'api_version',
        '_api_version',
    ),
    (
        'tableau',
        'TableauToolSet',
        {'server_url': 'https://t.example.com', 'site_id': 's', 'auth_token': 't'},
        'api_version',
        '_api_version',
    ),
    ('azure_devops', 'AzureDevOpsToolSet', {'pat': 'p'}, 'organization', '_organization'),
]


def _build(module: str, cls_name: str, extra: dict[str, Any], key: str, value: Any) -> Any:
    cls = getattr(importlib.import_module(f'maivn_tools.connectors.{module}'), cls_name)
    return cls(**{**extra, key: value})


@pytest.mark.parametrize(('module', 'cls_name', 'extra', 'key', 'attr'), _CASES)
def test_path_value_is_encoded_at_construction(
    module: str, cls_name: str, extra: dict[str, Any], key: str, attr: str
) -> None:
    tools = _build(module, cls_name, extra, key, _BAD)
    assert getattr(tools, attr) == _ENCODED


@pytest.mark.parametrize(('module', 'cls_name', 'extra', 'key', 'attr'), _CASES)
def test_dot_segment_is_refused_at_construction(
    module: str, cls_name: str, extra: dict[str, Any], key: str, attr: str
) -> None:
    with pytest.raises(ValueError, match='invalid path segment'):
        _build(module, cls_name, extra, key, '..')


def test_integer_ids_stay_plain_digits() -> None:
    posthog = importlib.import_module('maivn_tools.connectors.posthog').PostHogToolSet
    attr = '_project_id'
    assert getattr(posthog(personal_api_key='k', project_id=42), attr) == '42'


def test_azure_devops_organization_is_encoded_in_the_request_url() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'value': []}))
    AzureDevOpsToolSet(organization=_BAD, pat='p', transport=transport).list_projects()
    assert transport.requests[0].url.startswith(f'https://dev.azure.com/{_ENCODED}/')


def test_bamboohr_subdomain_is_one_encoded_path_segment() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'employees': []}))
    BambooHRToolSet(subdomain=_BAD, api_key='k', transport=transport).list_employees()
    assert transport.requests[0].url.startswith(
        f'https://api.bamboohr.com/api/gateway.php/{_ENCODED}/'
    )
    with pytest.raises(ValueError, match='invalid path segment'):
        BambooHRToolSet(subdomain='..', api_key='k')


# Provider forms that ``segment`` would re-encode stay byte-identical; only
# values that could leave their path segment are refused.
# (module, class, extra kwargs, constructor kwarg, attribute, provider value, stored value)
_Checked = tuple[str, str, dict[str, Any], str, str, str, str]
_CHECKED: list[_Checked] = [
    (
        'google_workspace',
        'GmailToolSet',
        {'token': 't'},
        'user',
        '_user',
        'a+b@x.test',
        'a+b@x.test',
    ),
    (
        'microsoft_graph',
        'OutlookMailToolSet',
        {'token': 't'},
        'user',
        '_user',
        'a+b@x.test',
        'a+b@x.test',
    ),
    (
        'microsoft_graph',
        'OutlookCalendarToolSet',
        {'token': 't'},
        'user',
        '_user',
        'a@x.test',
        'a@x.test',
    ),
    (
        'ms_word',
        'MicrosoftWordToolSet',
        {'token': 't'},
        'drive_id',
        '_drive_root',
        'b!x-Y_z',
        'drives/b!x-Y_z',
    ),
    (
        'ms_powerpoint',
        'MicrosoftPowerPointToolSet',
        {'token': 't'},
        'drive_id',
        '_drive_root',
        'b!x',
        'drives/b!x',
    ),
    (
        'ms_excel',
        'MicrosoftExcelToolSet',
        {'token': 't'},
        'drive_id',
        '_drive_root',
        'b!x-Y_z',
        'drives/b!x-Y_z',
    ),
    (
        'microsoft_graph',
        'MicrosoftFilesToolSet',
        {'token': 't'},
        'drive_root',
        '_drive_root',
        '/sites/s!1/drive/',
        'sites/s!1/drive',
    ),
]


def _build_checked(case: _Checked, value: str) -> Any:
    module, cls_name, extra, key, _attr, _value, _stored = case
    return _build(module, cls_name, extra, key, value)


@pytest.mark.parametrize('case', _CHECKED)
def test_provider_form_is_kept_verbatim(case: _Checked) -> None:
    assert getattr(_build_checked(case, case[5]), case[4]) == case[6]


@pytest.mark.parametrize('bad', ['x/../y', '..', 'a?b', 'a#b', 'a%2Fb', 'a\\b', 'a//b'])
@pytest.mark.parametrize('case', _CHECKED)
def test_segment_breakers_are_refused(case: _Checked, bad: str) -> None:
    with pytest.raises(ValueError, match='invalid path segment'):
        _build_checked(case, bad)


@pytest.mark.parametrize('case', [case for case in _CHECKED if case[3] != 'drive_root'])
def test_single_segment_values_refuse_a_slash(case: _Checked) -> None:
    with pytest.raises(ValueError, match='invalid path segment'):
        _build_checked(case, _BAD)

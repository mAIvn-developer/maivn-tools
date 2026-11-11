# pyright: strict
"""Configuration that becomes a host cannot point a connector elsewhere (U06-D5)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from maivn_tools.connectors.auth0 import Auth0ToolSet
from maivn_tools.connectors.aws_cloudwatch_logs import AmazonCloudWatchLogsToolSet
from maivn_tools.connectors.aws_lambda import AmazonLambdaToolSet
from maivn_tools.connectors.aws_s3 import AmazonS3ToolSet
from maivn_tools.connectors.aws_ses import AmazonSESToolSet
from maivn_tools.connectors.bedrock import BedrockToolSet
from maivn_tools.connectors.chargebee import ChargebeeToolSet
from maivn_tools.connectors.datadog import DatadogToolSet
from maivn_tools.connectors.dbt_cloud import DbtCloudToolSet
from maivn_tools.connectors.duo import DuoToolSet
from maivn_tools.connectors.grafana import GrafanaToolSet
from maivn_tools.connectors.kubernetes import KubernetesToolSet
from maivn_tools.connectors.looker import LookerToolSet
from maivn_tools.connectors.mailchimp import MailchimpToolSet
from maivn_tools.connectors.marketo import MarketoToolSet
from maivn_tools.connectors.metabase import MetabaseToolSet
from maivn_tools.connectors.okta import OktaToolSet
from maivn_tools.connectors.onelogin import OneLoginToolSet
from maivn_tools.connectors.posthog import PostHogToolSet
from maivn_tools.connectors.shopify import ShopifyToolSet
from maivn_tools.connectors.snowflake import SnowflakeToolSet
from maivn_tools.connectors.workday import WorkdayToolSet
from maivn_tools.connectors.zendesk import ZendeskToolSet

EVIL = 'evil.example/x#'
EVIL_URL = 'https://user:pw@evil.example/x?y=1'

BUILDERS: list[tuple[str, Callable[[], Any]]] = [
    ('mailchimp key suffix', lambda: MailchimpToolSet(api_key=f'k-{EVIL}')),
    ('mailchimp data_center', lambda: MailchimpToolSet(api_key='k', data_center=EVIL)),
    ('zendesk subdomain', lambda: ZendeskToolSet(subdomain=EVIL, email='e@x.test', api_token='t')),
    (
        'zendesk base_url',
        lambda: ZendeskToolSet(base_url=EVIL_URL, email='e@x.test', api_token='t'),
    ),
    ('chargebee site', lambda: ChargebeeToolSet(site=EVIL, api_key='k')),
    ('snowflake account', lambda: SnowflakeToolSet(account=EVIL, token='t')),
    ('dbt host', lambda: DbtCloudToolSet(account_id=1, api_token='t', host=EVIL)),
    ('auth0 domain', lambda: Auth0ToolSet(domain=EVIL, access_token='t')),
    ('okta org_url', lambda: OktaToolSet(org_url='http://acme.okta.com', api_token='t')),
    ('kubernetes api_server', lambda: KubernetesToolSet(api_server=EVIL_URL)),
    ('grafana base_url', lambda: GrafanaToolSet(api_key='k', base_url=EVIL_URL)),
    ('looker base_url', lambda: LookerToolSet(base_url='looker.example.test', access_token='t')),
    ('metabase base_url', lambda: MetabaseToolSet(base_url=EVIL_URL, api_key='k')),
    (
        'workday tenant_url',
        lambda: WorkdayToolSet(tenant_url=EVIL_URL, tenant='t', access_token='t'),
    ),
    ('lambda region', lambda: AmazonLambdaToolSet(access_key='a', secret_key='s', region=EVIL)),
    ('s3 region', lambda: AmazonS3ToolSet(access_key='a', secret_key='s', region=EVIL)),
    (
        'cloudwatch logs region',
        lambda: AmazonCloudWatchLogsToolSet(access_key='a', secret_key='s', region=EVIL),
    ),
    ('ses region', lambda: AmazonSESToolSet(region=EVIL)),
    ('bedrock region', lambda: BedrockToolSet(region=EVIL)),
    ('marketo munchkin_id', lambda: MarketoToolSet(munchkin_id=EVIL, access_token='t')),
    ('shopify shop', lambda: ShopifyToolSet(shop=EVIL, access_token='t')),
    ('onelogin subdomain', lambda: OneLoginToolSet(access_token='t', subdomain=EVIL)),
    ('datadog site', lambda: DatadogToolSet(api_key='k', site=EVIL)),
    ('duo api_host', lambda: DuoToolSet(ikey='i', skey='s', api_host=EVIL)),
    ('posthog host', lambda: PostHogToolSet(personal_api_key='k', project_id=1, host=EVIL)),
    (
        'posthog host port',
        lambda: PostHogToolSet(personal_api_key='k', project_id=1, host='ph.example.test:0'),
    ),
    (
        'posthog host empty port',
        lambda: PostHogToolSet(personal_api_key='k', project_id=1, host='ph.example.test:'),
    ),
]


@pytest.mark.parametrize(('label', 'build'), BUILDERS, ids=[label for label, _ in BUILDERS])
def test_hostile_host_configuration_is_refused(label: str, build: Callable[[], Any]) -> None:
    with pytest.raises(ValueError, match='must be'):
        build()


def test_documented_shapes_are_accepted() -> None:
    MailchimpToolSet(api_key='abc123-us21')
    ZendeskToolSet(subdomain='acme', email='e@x.test', api_token='t')
    SnowflakeToolSet(account='xy12345.us-east-2.aws', token='t')
    Auth0ToolSet(domain='acme.eu.auth0.com', access_token='t')
    OktaToolSet(org_url='https://acme.okta.com', api_token='t')
    KubernetesToolSet(api_server='https://10-0-0-1.k8s.example.test:6443')
    AmazonLambdaToolSet(access_key='a', secret_key='s', region='eu-west-2')
    AmazonS3ToolSet(access_key='a', secret_key='s', region='us-gov-west-1')
    AmazonCloudWatchLogsToolSet(access_key='a', secret_key='s', region='ap-southeast-1')
    AmazonSESToolSet(region='us-east-1')
    BedrockToolSet(region='us-west-2')
    MarketoToolSet(munchkin_id='123-ABC-456', access_token='t')
    ShopifyToolSet(shop='acme', access_token='t')
    OneLoginToolSet(access_token='t', subdomain='acme')
    DatadogToolSet(api_key='k', site='us3.datadoghq.com')
    DuoToolSet(ikey='i', skey='s', api_host='api-abc123.duosecurity.com')
    PostHogToolSet(personal_api_key='k', project_id=1, host='eu.posthog.com')
    PostHogToolSet(personal_api_key='k', project_id=1, host='posthog.example.test:8000')

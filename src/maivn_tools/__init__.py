"""Optional tool integrations for the mAIvn Python SDK.

``maivn-tools`` is the official optional connector layer for the core
``maivn`` SDK. It ships the Tier 0 connector kernel (auth, runtime, events,
files, testing) and generic adapters (HTTP, OpenAPI, GraphQL, webhooks, MCP)
that provider-specific connectors build on. Install with::

    pip install maivn-tools

which pulls ``maivn`` as a direct dependency. There is no ``maivn[tools]``
extra; the two packages share a hard dependency edge instead, to avoid the
circular release coupling we removed for ``maivn[studio]`` in 0.3.0.

The top-level package re-exports the most commonly used primitives so that
callers can write::

    from maivn_tools import (
        AuthMode,
        ProviderMetadata,
        GenericHttpConnector,
        HttpEndpoint,
        register_connector,
    )

For lower-level access, import the focused subpackages directly:
:mod:`maivn_tools.core`, :mod:`maivn_tools.auth`, :mod:`maivn_tools.runtime`,
:mod:`maivn_tools.events`, :mod:`maivn_tools.files`,
:mod:`maivn_tools.testing`, and :mod:`maivn_tools.connectors`.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

from .__version__ import __version__

if TYPE_CHECKING:
    from .auth import (
        ApiKeyAuth,
        AuthStrategy,
        BasicAuth,
        BearerTokenAuth,
        ChainedSecretResolver,
        ConnectorAuthRequiredError,
        ConnectorGrantStaleError,
        ConnectorScopeUpgradeRequiredError,
        DeviceCodeGrant,
        EnvironmentSecretResolver,
        MissingSecretError,
        NoAuth,
        OAuth2BearerAuth,
        OAuth2EndpointConfig,
        OAuth2Flow,
        OAuth2Token,
        PKCEChallenge,
        SecretRef,
        SecretResolver,
        StaticSecretResolver,
        TokenCache,
        generate_pkce_challenge,
    )
    from .connectors.airbyte import AirbyteToolSet
    from .connectors.airtable import AirtableToolSet
    from .connectors.alpaca import AlpacaToolSet
    from .connectors.amazon_seller import AmazonSellerToolSet
    from .connectors.amplitude import AmplitudeToolSet
    from .connectors.anthropic import AnthropicToolSet
    from .connectors.assemblyai import AssemblyAIToolSet
    from .connectors.auth0 import Auth0ToolSet
    from .connectors.aws_cloudwatch_logs import AmazonCloudWatchLogsToolSet
    from .connectors.aws_iam import AmazonIAMToolSet
    from .connectors.aws_lambda import AmazonLambdaToolSet
    from .connectors.aws_s3 import AmazonS3ToolSet
    from .connectors.aws_ses import AmazonSESToolSet
    from .connectors.azure_devops import AzureDevOpsToolSet
    from .connectors.azure_openai import AzureOpenAIToolSet
    from .connectors.bamboohr import BambooHRToolSet
    from .connectors.bedrock import BedrockToolSet
    from .connectors.bigcommerce import BigCommerceToolSet
    from .connectors.bigquery import BigQueryToolSet
    from .connectors.billcom import BillToolSet
    from .connectors.binance import BinanceToolSet
    from .connectors.bitbucket import BitbucketToolSet
    from .connectors.bitwarden import BitwardenToolSet
    from .connectors.bluesky import BlueskyToolSet
    from .connectors.box import BoxToolSet
    from .connectors.brave_search import BraveSearchToolSet
    from .connectors.braze import BrazeToolSet
    from .connectors.brevo import BrevoToolSet
    from .connectors.brex import BrexToolSet
    from .connectors.buffer import BufferToolSet
    from .connectors.census import CensusToolSet
    from .connectors.chargebee import ChargebeeToolSet
    from .connectors.chroma import ChromaToolSet
    from .connectors.cloudflare import CloudflareToolSet
    from .connectors.cohere import CohereToolSet
    from .connectors.coinbase import CoinbaseToolSet
    from .connectors.confluence import ConfluenceToolSet
    from .connectors.customerio import CustomerIOToolSet
    from .connectors.databases import (
        MySQLToolSet,
        PostgresToolSet,
        SQLiteToolSet,
        SQLServerToolSet,
    )
    from .connectors.datadog import DatadogToolSet
    from .connectors.dbt_cloud import DbtCloudToolSet
    from .connectors.deel import DeelToolSet
    from .connectors.deepgram import DeepgramToolSet
    from .connectors.discord import DiscordToolSet
    from .connectors.documents import (
        CompositionDependencyError,
        DocumentsToolSet,
        requires_composition,
    )
    from .connectors.pdf import PDFToolSet
    from .connectors.images import ImagesToolSet, RoutedImageGenerator
    from .connectors.presentations import PresentationsToolSet
    from .connectors.workbooks import WorkbooksToolSet
    from .connectors.doppler import DopplerToolSet
    from .connectors.dropbox import DropboxToolSet
    from .connectors.duo import DuoToolSet
    from .connectors.ebay import EbayToolSet
    from .connectors.elevenlabs import ElevenLabsToolSet
    from .connectors.email import IMAPToolSet, SMTPToolSet
    from .connectors.expensify import ExpensifyToolSet
    from .connectors.files import LocalFilesToolSet
    from .connectors.fivetran import FivetranToolSet
    from .connectors.gemini import GeminiToolSet
    from .connectors.generic_api import (
        GenericHttpConnector,
        GraphQLConnector,
        GraphQLOperation,
        HttpEndpoint,
        OpenAPIConnector,
        WebhookListener,
    )
    from .connectors.github import GitHubToolSet
    from .connectors.gitlab import GitLabToolSet
    from .connectors.google_ads import GoogleAdsToolSet
    from .connectors.google_chat import GoogleChatToolSet
    from .connectors.google_docs import GoogleDocsToolSet
    from .connectors.google_sheets import GoogleSheetsToolSet
    from .connectors.google_slides import GoogleSlidesToolSet
    from .connectors.google_workspace import (
        GmailToolSet,
        GoogleCalendarToolSet,
        GoogleDriveToolSet,
    )
    from .connectors.grafana import GrafanaToolSet
    from .connectors.greenhouse import GreenhouseToolSet
    from .connectors.gusto import GustoToolSet
    from .connectors.hex import HexToolSet
    from .connectors.hightouch import HightouchToolSet
    from .connectors.hubspot import HubSpotToolSet
    from .connectors.huggingface import HuggingFaceToolSet
    from .connectors.infisical import InfisicalToolSet
    from .connectors.instagram import InstagramToolSet
    from .connectors.interactive_brokers import InteractiveBrokersToolSet
    from .connectors.iterable import IterableToolSet
    from .connectors.jira import JiraToolSet
    from .connectors.jumpcloud import JumpCloudToolSet
    from .connectors.klaviyo import KlaviyoToolSet
    from .connectors.kraken import KrakenToolSet
    from .connectors.kubernetes import KubernetesToolSet
    from .connectors.lever import LeverToolSet
    from .connectors.linear import LinearToolSet
    from .connectors.linkedin import LinkedInToolSet
    from .connectors.linkedin_ads import LinkedInAdsToolSet
    from .connectors.looker import LookerToolSet
    from .connectors.loops import LoopsToolSet
    from .connectors.magento import MagentoToolSet
    from .connectors.mailchimp import MailchimpToolSet
    from .connectors.mailgun import MailgunToolSet
    from .connectors.mandrill import MandrillToolSet
    from .connectors.marketo import MarketoToolSet
    from .connectors.mastodon import MastodonToolSet
    from .connectors.mcp_bridge import (
        MCPBridge,
        MCPHttpServer,
        MCPServerSpec,
        MCPStdioServer,
    )
    from .connectors.meta import MetaToolSet
    from .connectors.meta_ads import MetaAdsToolSet
    from .connectors.metabase import MetabaseToolSet
    from .connectors.microsoft_graph import (
        MicrosoftFilesToolSet,
        OutlookCalendarToolSet,
        OutlookMailToolSet,
    )
    from .connectors.milvus import MilvusToolSet
    from .connectors.mistral import MistralToolSet
    from .connectors.mixpanel import MixpanelToolSet
    from .connectors.ms_excel import MicrosoftExcelToolSet
    from .connectors.ms_powerpoint import MicrosoftPowerPointToolSet
    from .connectors.ms_word import MicrosoftWordToolSet
    from .connectors.netsuite import NetSuiteToolSet
    from .connectors.new_relic import NewRelicToolSet
    from .connectors.notion import NotionToolSet
    from .connectors.okta import OktaToolSet
    from .connectors.onelogin import OneLoginToolSet
    from .connectors.onepassword import OnePasswordToolSet
    from .connectors.openai import OpenAIToolSet
    from .connectors.pagerduty import PagerDutyToolSet
    from .connectors.partner_hubs import (
        ComposioToolSet,
        MakeToolSet,
        N8nToolSet,
        PipedreamToolSet,
        WorkatoToolSet,
        ZapierConnector,
    )
    from .connectors.paypal import PayPalToolSet
    from .connectors.pinecone import PineconeToolSet
    from .connectors.pinterest import PinterestToolSet
    from .connectors.plaid import PlaidToolSet
    from .connectors.polygon import PolygonToolSet
    from .connectors.posthog import PostHogToolSet
    from .connectors.postmark import PostmarkToolSet
    from .connectors.qdrant import QdrantToolSet
    from .connectors.quickbooks import QuickBooksToolSet
    from .connectors.ramp import RampToolSet
    from .connectors.recurly import RecurlyToolSet
    from .connectors.reddit import RedditToolSet
    from .connectors.replicate import ReplicateToolSet
    from .connectors.resend import ResendToolSet
    from .connectors.rippling import RipplingToolSet
    from .connectors.salesforce import SalesforceToolSet
    from .connectors.schwab import SchwabToolSet
    from .connectors.segment import SegmentToolSet
    from .connectors.sendgrid import SendGridToolSet
    from .connectors.sentry import SentryToolSet
    from .connectors.serpapi import SerpAPIToolSet
    from .connectors.servicenow import ServiceNowToolSet
    from .connectors.shopify import ShopifyToolSet
    from .connectors.sigma import SigmaToolSet
    from .connectors.slack import SlackApiError, SlackToolSet
    from .connectors.snowflake import SnowflakeToolSet
    from .connectors.snyk import SnykToolSet
    from .connectors.splunk import SplunkToolSet
    from .connectors.square import SquareToolSet
    from .connectors.stability import StabilityToolSet
    from .connectors.statuspage import StatuspageToolSet
    from .connectors.stitch import StitchToolSet
    from .connectors.stripe import StripeToolSet
    from .connectors.supabase import SupabaseToolSet
    from .connectors.tableau import TableauToolSet
    from .connectors.tavily import TavilyToolSet
    from .connectors.teams import MicrosoftTeamsToolSet
    from .connectors.telegram import TelegramToolSet
    from .connectors.threads import ThreadsToolSet
    from .connectors.tiktok import TikTokToolSet
    from .connectors.tiktok_ads import TikTokAdsToolSet
    from .connectors.tradier import TradierToolSet
    from .connectors.twilio import TwilioToolSet
    from .connectors.vault import VaultToolSet
    from .connectors.walmart_marketplace import WalmartMarketplaceToolSet
    from .connectors.weaviate import WeaviateToolSet
    from .connectors.whatsapp import WhatsAppBusinessToolSet
    from .connectors.woocommerce import WooCommerceToolSet
    from .connectors.workday import WorkdayToolSet
    from .connectors.x import XToolSet
    from .connectors.xero import XeroToolSet
    from .connectors.youtube import YouTubeToolSet
    from .connectors.zendesk import ZendeskToolSet
    from .connectors.zoom import ZoomToolSet
    from .core import (
        AuthMode,
        ConnectionHealth,
        ConnectionMetadata,
        ConnectionStatus,
        DryRunOutcome,
        DryRunPlan,
        MCPToolBackendExecutor,
        MCPToolSetBackend,
        NativeToolSetBackend,
        PermissionFlag,
        PermissionSet,
        ProviderCapability,
        ProviderMetadata,
        TokenMetadata,
        ToolSetRegistration,
        dry_run_capable,
        register_connector,
        register_tools,
        require_permissions,
        resolve_toolset_backend,
        toolset_contract_specs,
        toolset,
    )
    from .events import (
        AuditEvent,
        AuditEventKind,
        AuditEventSeverity,
        AuditSink,
        InMemoryAuditSink,
        SignatureAlgorithm,
        SignatureMismatchError,
        WebhookVerifier,
        verify_hmac_signature,
    )
    from .files import (
        Attachment,
        AttachmentSource,
        DocxTextExtractor,
        ExtractionResult,
        HtmlTextExtractor,
        PdfTextExtractor,
        TextExtractor,
        TransferOutcome,
        TransferProgress,
        TransferStatus,
        classify_kind,
        detect_mime_type,
        extractor_for,
        guess_mime_type,
        register_default_extractors,
        register_extractor,
    )
    from .runtime import (
        AuthError,
        ConnectorError,
        CursorPaginator,
        DeltaTokenPaginator,
        HttpClient,
        HttpRequest,
        HttpResponse,
        HttpTransport,
        NotFoundError,
        OffsetPaginator,
        PageTokenPaginator,
        PermissionDeniedError,
        ProviderError,
        RateLimitError,
        RateLimitPolicy,
        RetryableError,
        RetryPolicy,
        TokenBucket,
        TransportError,
        ValidationError,
    )

# Where each exported name lives. A name is imported from its module the first
# time it is used, so `import maivn_tools` does not load every connector and the
# document libraries behind them. Keep this table, the imports above and
# `__all__` in step; `tests/unit/test_lazy_exports.py` checks that they are.
_EXPORT_MODULES: dict[str, tuple[str, ...]] = {
    'auth': (
        'ApiKeyAuth',
        'AuthStrategy',
        'BasicAuth',
        'BearerTokenAuth',
        'ChainedSecretResolver',
        'ConnectorAuthRequiredError',
        'ConnectorGrantStaleError',
        'ConnectorScopeUpgradeRequiredError',
        'DeviceCodeGrant',
        'EnvironmentSecretResolver',
        'MissingSecretError',
        'NoAuth',
        'OAuth2BearerAuth',
        'OAuth2EndpointConfig',
        'OAuth2Flow',
        'OAuth2Token',
        'PKCEChallenge',
        'SecretRef',
        'SecretResolver',
        'StaticSecretResolver',
        'TokenCache',
        'generate_pkce_challenge',
    ),
    'connectors.airbyte': ('AirbyteToolSet',),
    'connectors.airtable': ('AirtableToolSet',),
    'connectors.alpaca': ('AlpacaToolSet',),
    'connectors.amazon_seller': ('AmazonSellerToolSet',),
    'connectors.amplitude': ('AmplitudeToolSet',),
    'connectors.anthropic': ('AnthropicToolSet',),
    'connectors.assemblyai': ('AssemblyAIToolSet',),
    'connectors.auth0': ('Auth0ToolSet',),
    'connectors.aws_cloudwatch_logs': ('AmazonCloudWatchLogsToolSet',),
    'connectors.aws_iam': ('AmazonIAMToolSet',),
    'connectors.aws_lambda': ('AmazonLambdaToolSet',),
    'connectors.aws_s3': ('AmazonS3ToolSet',),
    'connectors.aws_ses': ('AmazonSESToolSet',),
    'connectors.azure_devops': ('AzureDevOpsToolSet',),
    'connectors.azure_openai': ('AzureOpenAIToolSet',),
    'connectors.bamboohr': ('BambooHRToolSet',),
    'connectors.bedrock': ('BedrockToolSet',),
    'connectors.bigcommerce': ('BigCommerceToolSet',),
    'connectors.bigquery': ('BigQueryToolSet',),
    'connectors.billcom': ('BillToolSet',),
    'connectors.binance': ('BinanceToolSet',),
    'connectors.bitbucket': ('BitbucketToolSet',),
    'connectors.bitwarden': ('BitwardenToolSet',),
    'connectors.bluesky': ('BlueskyToolSet',),
    'connectors.box': ('BoxToolSet',),
    'connectors.brave_search': ('BraveSearchToolSet',),
    'connectors.braze': ('BrazeToolSet',),
    'connectors.brevo': ('BrevoToolSet',),
    'connectors.brex': ('BrexToolSet',),
    'connectors.buffer': ('BufferToolSet',),
    'connectors.census': ('CensusToolSet',),
    'connectors.chargebee': ('ChargebeeToolSet',),
    'connectors.chroma': ('ChromaToolSet',),
    'connectors.cloudflare': ('CloudflareToolSet',),
    'connectors.cohere': ('CohereToolSet',),
    'connectors.coinbase': ('CoinbaseToolSet',),
    'connectors.confluence': ('ConfluenceToolSet',),
    'connectors.customerio': ('CustomerIOToolSet',),
    'connectors.databases': (
        'MySQLToolSet',
        'PostgresToolSet',
        'SQLiteToolSet',
        'SQLServerToolSet',
    ),
    'connectors.datadog': ('DatadogToolSet',),
    'connectors.dbt_cloud': ('DbtCloudToolSet',),
    'connectors.deel': ('DeelToolSet',),
    'connectors.deepgram': ('DeepgramToolSet',),
    'connectors.discord': ('DiscordToolSet',),
    'connectors.documents': (
        'CompositionDependencyError',
        'DocumentsToolSet',
        'requires_composition',
    ),
    'connectors.pdf': ('PDFToolSet',),
    'connectors.images': (
        'ImagesToolSet',
        'RoutedImageGenerator',
    ),
    'connectors.presentations': ('PresentationsToolSet',),
    'connectors.workbooks': ('WorkbooksToolSet',),
    'connectors.doppler': ('DopplerToolSet',),
    'connectors.dropbox': ('DropboxToolSet',),
    'connectors.duo': ('DuoToolSet',),
    'connectors.ebay': ('EbayToolSet',),
    'connectors.elevenlabs': ('ElevenLabsToolSet',),
    'connectors.email': (
        'IMAPToolSet',
        'SMTPToolSet',
    ),
    'connectors.expensify': ('ExpensifyToolSet',),
    'connectors.files': ('LocalFilesToolSet',),
    'connectors.fivetran': ('FivetranToolSet',),
    'connectors.gemini': ('GeminiToolSet',),
    'connectors.generic_api': (
        'GenericHttpConnector',
        'GraphQLConnector',
        'GraphQLOperation',
        'HttpEndpoint',
        'OpenAPIConnector',
        'WebhookListener',
    ),
    'connectors.github': ('GitHubToolSet',),
    'connectors.gitlab': ('GitLabToolSet',),
    'connectors.google_ads': ('GoogleAdsToolSet',),
    'connectors.google_chat': ('GoogleChatToolSet',),
    'connectors.google_docs': ('GoogleDocsToolSet',),
    'connectors.google_sheets': ('GoogleSheetsToolSet',),
    'connectors.google_slides': ('GoogleSlidesToolSet',),
    'connectors.google_workspace': (
        'GmailToolSet',
        'GoogleCalendarToolSet',
        'GoogleDriveToolSet',
    ),
    'connectors.grafana': ('GrafanaToolSet',),
    'connectors.greenhouse': ('GreenhouseToolSet',),
    'connectors.gusto': ('GustoToolSet',),
    'connectors.hex': ('HexToolSet',),
    'connectors.hightouch': ('HightouchToolSet',),
    'connectors.hubspot': ('HubSpotToolSet',),
    'connectors.huggingface': ('HuggingFaceToolSet',),
    'connectors.infisical': ('InfisicalToolSet',),
    'connectors.instagram': ('InstagramToolSet',),
    'connectors.interactive_brokers': ('InteractiveBrokersToolSet',),
    'connectors.iterable': ('IterableToolSet',),
    'connectors.jira': ('JiraToolSet',),
    'connectors.jumpcloud': ('JumpCloudToolSet',),
    'connectors.klaviyo': ('KlaviyoToolSet',),
    'connectors.kraken': ('KrakenToolSet',),
    'connectors.kubernetes': ('KubernetesToolSet',),
    'connectors.lever': ('LeverToolSet',),
    'connectors.linear': ('LinearToolSet',),
    'connectors.linkedin': ('LinkedInToolSet',),
    'connectors.linkedin_ads': ('LinkedInAdsToolSet',),
    'connectors.looker': ('LookerToolSet',),
    'connectors.loops': ('LoopsToolSet',),
    'connectors.magento': ('MagentoToolSet',),
    'connectors.mailchimp': ('MailchimpToolSet',),
    'connectors.mailgun': ('MailgunToolSet',),
    'connectors.mandrill': ('MandrillToolSet',),
    'connectors.marketo': ('MarketoToolSet',),
    'connectors.mastodon': ('MastodonToolSet',),
    'connectors.mcp_bridge': (
        'MCPBridge',
        'MCPHttpServer',
        'MCPServerSpec',
        'MCPStdioServer',
    ),
    'connectors.meta': ('MetaToolSet',),
    'connectors.meta_ads': ('MetaAdsToolSet',),
    'connectors.metabase': ('MetabaseToolSet',),
    'connectors.microsoft_graph': (
        'MicrosoftFilesToolSet',
        'OutlookCalendarToolSet',
        'OutlookMailToolSet',
    ),
    'connectors.milvus': ('MilvusToolSet',),
    'connectors.mistral': ('MistralToolSet',),
    'connectors.mixpanel': ('MixpanelToolSet',),
    'connectors.ms_excel': ('MicrosoftExcelToolSet',),
    'connectors.ms_powerpoint': ('MicrosoftPowerPointToolSet',),
    'connectors.ms_word': ('MicrosoftWordToolSet',),
    'connectors.netsuite': ('NetSuiteToolSet',),
    'connectors.new_relic': ('NewRelicToolSet',),
    'connectors.notion': ('NotionToolSet',),
    'connectors.okta': ('OktaToolSet',),
    'connectors.onelogin': ('OneLoginToolSet',),
    'connectors.onepassword': ('OnePasswordToolSet',),
    'connectors.openai': ('OpenAIToolSet',),
    'connectors.pagerduty': ('PagerDutyToolSet',),
    'connectors.partner_hubs': (
        'ComposioToolSet',
        'MakeToolSet',
        'N8nToolSet',
        'PipedreamToolSet',
        'WorkatoToolSet',
        'ZapierConnector',
    ),
    'connectors.paypal': ('PayPalToolSet',),
    'connectors.pinecone': ('PineconeToolSet',),
    'connectors.pinterest': ('PinterestToolSet',),
    'connectors.plaid': ('PlaidToolSet',),
    'connectors.polygon': ('PolygonToolSet',),
    'connectors.posthog': ('PostHogToolSet',),
    'connectors.postmark': ('PostmarkToolSet',),
    'connectors.qdrant': ('QdrantToolSet',),
    'connectors.quickbooks': ('QuickBooksToolSet',),
    'connectors.ramp': ('RampToolSet',),
    'connectors.recurly': ('RecurlyToolSet',),
    'connectors.reddit': ('RedditToolSet',),
    'connectors.replicate': ('ReplicateToolSet',),
    'connectors.resend': ('ResendToolSet',),
    'connectors.rippling': ('RipplingToolSet',),
    'connectors.salesforce': ('SalesforceToolSet',),
    'connectors.schwab': ('SchwabToolSet',),
    'connectors.segment': ('SegmentToolSet',),
    'connectors.sendgrid': ('SendGridToolSet',),
    'connectors.sentry': ('SentryToolSet',),
    'connectors.serpapi': ('SerpAPIToolSet',),
    'connectors.servicenow': ('ServiceNowToolSet',),
    'connectors.shopify': ('ShopifyToolSet',),
    'connectors.sigma': ('SigmaToolSet',),
    'connectors.slack': (
        'SlackApiError',
        'SlackToolSet',
    ),
    'connectors.snowflake': ('SnowflakeToolSet',),
    'connectors.snyk': ('SnykToolSet',),
    'connectors.splunk': ('SplunkToolSet',),
    'connectors.square': ('SquareToolSet',),
    'connectors.stability': ('StabilityToolSet',),
    'connectors.statuspage': ('StatuspageToolSet',),
    'connectors.stitch': ('StitchToolSet',),
    'connectors.stripe': ('StripeToolSet',),
    'connectors.supabase': ('SupabaseToolSet',),
    'connectors.tableau': ('TableauToolSet',),
    'connectors.tavily': ('TavilyToolSet',),
    'connectors.teams': ('MicrosoftTeamsToolSet',),
    'connectors.telegram': ('TelegramToolSet',),
    'connectors.threads': ('ThreadsToolSet',),
    'connectors.tiktok': ('TikTokToolSet',),
    'connectors.tiktok_ads': ('TikTokAdsToolSet',),
    'connectors.tradier': ('TradierToolSet',),
    'connectors.twilio': ('TwilioToolSet',),
    'connectors.vault': ('VaultToolSet',),
    'connectors.walmart_marketplace': ('WalmartMarketplaceToolSet',),
    'connectors.weaviate': ('WeaviateToolSet',),
    'connectors.whatsapp': ('WhatsAppBusinessToolSet',),
    'connectors.woocommerce': ('WooCommerceToolSet',),
    'connectors.workday': ('WorkdayToolSet',),
    'connectors.x': ('XToolSet',),
    'connectors.xero': ('XeroToolSet',),
    'connectors.youtube': ('YouTubeToolSet',),
    'connectors.zendesk': ('ZendeskToolSet',),
    'connectors.zoom': ('ZoomToolSet',),
    'core': (
        'AuthMode',
        'ConnectionHealth',
        'ConnectionMetadata',
        'ConnectionStatus',
        'DryRunOutcome',
        'DryRunPlan',
        'MCPToolBackendExecutor',
        'MCPToolSetBackend',
        'NativeToolSetBackend',
        'PermissionFlag',
        'PermissionSet',
        'ProviderCapability',
        'ProviderMetadata',
        'TokenMetadata',
        'ToolSetRegistration',
        'dry_run_capable',
        'register_connector',
        'register_tools',
        'require_permissions',
        'resolve_toolset_backend',
        'toolset_contract_specs',
        'toolset',
    ),
    'events': (
        'AuditEvent',
        'AuditEventKind',
        'AuditEventSeverity',
        'AuditSink',
        'InMemoryAuditSink',
        'SignatureAlgorithm',
        'SignatureMismatchError',
        'WebhookVerifier',
        'verify_hmac_signature',
    ),
    'files': (
        'Attachment',
        'AttachmentSource',
        'DocxTextExtractor',
        'ExtractionResult',
        'HtmlTextExtractor',
        'PdfTextExtractor',
        'TextExtractor',
        'TransferOutcome',
        'TransferProgress',
        'TransferStatus',
        'classify_kind',
        'detect_mime_type',
        'extractor_for',
        'guess_mime_type',
        'register_default_extractors',
        'register_extractor',
    ),
    'runtime': (
        'AuthError',
        'ConnectorError',
        'CursorPaginator',
        'DeltaTokenPaginator',
        'HttpClient',
        'HttpRequest',
        'HttpResponse',
        'HttpTransport',
        'NotFoundError',
        'OffsetPaginator',
        'PageTokenPaginator',
        'PermissionDeniedError',
        'ProviderError',
        'RateLimitError',
        'RateLimitPolicy',
        'RetryableError',
        'RetryPolicy',
        'TokenBucket',
        'TransportError',
        'ValidationError',
    ),
}
_EXPORT_HOME = {name: module for module, names in _EXPORT_MODULES.items() for name in names}

__all__ = [
    '__version__',
    'AirbyteToolSet',
    'AirtableToolSet',
    'AlpacaToolSet',
    'AmazonCloudWatchLogsToolSet',
    'AmazonIAMToolSet',
    'AmazonLambdaToolSet',
    'AmazonS3ToolSet',
    'AmazonSESToolSet',
    'AmazonSellerToolSet',
    'AmplitudeToolSet',
    'AnthropicToolSet',
    'ApiKeyAuth',
    'AssemblyAIToolSet',
    'Attachment',
    'AttachmentSource',
    'Auth0ToolSet',
    'AuditEvent',
    'AuditEventKind',
    'AuditEventSeverity',
    'AuditSink',
    'AuthError',
    'AuthMode',
    'AuthStrategy',
    'AzureDevOpsToolSet',
    'AzureOpenAIToolSet',
    'BambooHRToolSet',
    'BasicAuth',
    'BearerTokenAuth',
    'BedrockToolSet',
    'BigCommerceToolSet',
    'BigQueryToolSet',
    'BillToolSet',
    'BinanceToolSet',
    'BitbucketToolSet',
    'BitwardenToolSet',
    'BlueskyToolSet',
    'BoxToolSet',
    'BraveSearchToolSet',
    'BrazeToolSet',
    'BrevoToolSet',
    'BrexToolSet',
    'BufferToolSet',
    'CensusToolSet',
    'ChainedSecretResolver',
    'ChargebeeToolSet',
    'ChromaToolSet',
    'CloudflareToolSet',
    'CohereToolSet',
    'CoinbaseToolSet',
    'ComposioToolSet',
    'CompositionDependencyError',
    'ConfluenceToolSet',
    'ConnectorAuthRequiredError',
    'ConnectorGrantStaleError',
    'ConnectorScopeUpgradeRequiredError',
    'CustomerIOToolSet',
    'DatadogToolSet',
    'DbtCloudToolSet',
    'DeelToolSet',
    'DeepgramToolSet',
    'DiscordToolSet',
    'DocumentsToolSet',
    'PDFToolSet',
    'ImagesToolSet',
    'RoutedImageGenerator',
    'PresentationsToolSet',
    'WorkbooksToolSet',
    'DopplerToolSet',
    'DuoToolSet',
    'ConnectionHealth',
    'ConnectionMetadata',
    'ConnectionStatus',
    'ConnectorError',
    'CursorPaginator',
    'DeltaTokenPaginator',
    'DeviceCodeGrant',
    'DocxTextExtractor',
    'DropboxToolSet',
    'DryRunOutcome',
    'DryRunPlan',
    'EbayToolSet',
    'ElevenLabsToolSet',
    'EnvironmentSecretResolver',
    'ExpensifyToolSet',
    'ExtractionResult',
    'FivetranToolSet',
    'GeminiToolSet',
    'GenericHttpConnector',
    'GitHubToolSet',
    'GitLabToolSet',
    'GmailToolSet',
    'GoogleAdsToolSet',
    'GoogleCalendarToolSet',
    'GoogleChatToolSet',
    'GoogleDocsToolSet',
    'GoogleDriveToolSet',
    'GoogleSheetsToolSet',
    'GoogleSlidesToolSet',
    'GrafanaToolSet',
    'GraphQLConnector',
    'GraphQLOperation',
    'GreenhouseToolSet',
    'GustoToolSet',
    'HexToolSet',
    'HightouchToolSet',
    'HtmlTextExtractor',
    'HttpClient',
    'HttpEndpoint',
    'HttpRequest',
    'HttpResponse',
    'HttpTransport',
    'HubSpotToolSet',
    'HuggingFaceToolSet',
    'IMAPToolSet',
    'InMemoryAuditSink',
    'InfisicalToolSet',
    'InstagramToolSet',
    'InteractiveBrokersToolSet',
    'IterableToolSet',
    'JiraToolSet',
    'JumpCloudToolSet',
    'KlaviyoToolSet',
    'KrakenToolSet',
    'KubernetesToolSet',
    'LeverToolSet',
    'LinearToolSet',
    'LinkedInAdsToolSet',
    'LinkedInToolSet',
    'LocalFilesToolSet',
    'LookerToolSet',
    'LoopsToolSet',
    'MailchimpToolSet',
    'MagentoToolSet',
    'MailgunToolSet',
    'MandrillToolSet',
    'MarketoToolSet',
    'MastodonToolSet',
    'MetaAdsToolSet',
    'MetabaseToolSet',
    'MetaToolSet',
    'MilvusToolSet',
    'MixpanelToolSet',
    'MCPBridge',
    'MCPHttpServer',
    'MCPServerSpec',
    'MCPStdioServer',
    'MCPToolBackendExecutor',
    'MCPToolSetBackend',
    'MakeToolSet',
    'MicrosoftExcelToolSet',
    'MicrosoftFilesToolSet',
    'MicrosoftPowerPointToolSet',
    'MicrosoftTeamsToolSet',
    'MicrosoftWordToolSet',
    'MissingSecretError',
    'MistralToolSet',
    'MySQLToolSet',
    'N8nToolSet',
    'NetSuiteToolSet',
    'NewRelicToolSet',
    'NativeToolSetBackend',
    'NoAuth',
    'NotFoundError',
    'NotionToolSet',
    'OktaToolSet',
    'OneLoginToolSet',
    'OnePasswordToolSet',
    'OAuth2BearerAuth',
    'OAuth2EndpointConfig',
    'OAuth2Flow',
    'OAuth2Token',
    'OffsetPaginator',
    'OpenAIToolSet',
    'OpenAPIConnector',
    'OutlookCalendarToolSet',
    'OutlookMailToolSet',
    'PagerDutyToolSet',
    'PKCEChallenge',
    'PageTokenPaginator',
    'PayPalToolSet',
    'PdfTextExtractor',
    'PermissionDeniedError',
    'PermissionFlag',
    'PermissionSet',
    'PineconeToolSet',
    'PinterestToolSet',
    'PipedreamToolSet',
    'PlaidToolSet',
    'PolygonToolSet',
    'PostHogToolSet',
    'PostgresToolSet',
    'PostmarkToolSet',
    'ProviderCapability',
    'ProviderError',
    'ProviderMetadata',
    'QdrantToolSet',
    'QuickBooksToolSet',
    'RampToolSet',
    'RateLimitError',
    'RateLimitPolicy',
    'RecurlyToolSet',
    'RedditToolSet',
    'ReplicateToolSet',
    'ResendToolSet',
    'RetryPolicy',
    'RetryableError',
    'RipplingToolSet',
    'SQLServerToolSet',
    'SQLiteToolSet',
    'SalesforceToolSet',
    'SegmentToolSet',
    'SchwabToolSet',
    'SecretRef',
    'SendGridToolSet',
    'SentryToolSet',
    'SerpAPIToolSet',
    'ServiceNowToolSet',
    'SecretResolver',
    'ShopifyToolSet',
    'SigmaToolSet',
    'SignatureAlgorithm',
    'SignatureMismatchError',
    'SlackApiError',
    'SnowflakeToolSet',
    'SnykToolSet',
    'SplunkToolSet',
    'SquareToolSet',
    'StabilityToolSet',
    'StatuspageToolSet',
    'StitchToolSet',
    'StripeToolSet',
    'SlackToolSet',
    'SMTPToolSet',
    'StaticSecretResolver',
    'SupabaseToolSet',
    'TableauToolSet',
    'TavilyToolSet',
    'TelegramToolSet',
    'TextExtractor',
    'ThreadsToolSet',
    'TikTokAdsToolSet',
    'TikTokToolSet',
    'TokenBucket',
    'TokenCache',
    'TokenMetadata',
    'ToolSetRegistration',
    'TradierToolSet',
    'TwilioToolSet',
    'TransferOutcome',
    'TransferProgress',
    'TransferStatus',
    'TransportError',
    'ValidationError',
    'VaultToolSet',
    'WebhookListener',
    'WebhookVerifier',
    'WalmartMarketplaceToolSet',
    'WeaviateToolSet',
    'WhatsAppBusinessToolSet',
    'WooCommerceToolSet',
    'WorkatoToolSet',
    'WorkdayToolSet',
    'XToolSet',
    'XeroToolSet',
    'YouTubeToolSet',
    'ZapierConnector',
    'ZendeskToolSet',
    'ZoomToolSet',
    'classify_kind',
    'detect_mime_type',
    'dry_run_capable',
    'extractor_for',
    'generate_pkce_challenge',
    'guess_mime_type',
    'register_connector',
    'register_default_extractors',
    'register_extractor',
    'register_tools',
    'require_permissions',
    'requires_composition',
    'resolve_toolset_backend',
    'toolset_contract_specs',
    'toolset',
    'verify_hmac_signature',
]


# Hidden from type checkers on purpose: they read the imports above, so a misspelt
# name stays an error for them instead of resolving through ``__getattr__``.
if not TYPE_CHECKING:

    def __getattr__(name: str) -> object:
        """Load an exported name, or a subpackage, the first time it is used."""
        # Only one plain name can be an export or a subpackage. Anything else, such as
        # a dotted or empty name, must not reach the import system.
        if name.startswith('_') or not name.isidentifier():
            raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
        home = _EXPORT_HOME.get(name)
        if home is not None:
            value = getattr(import_module(f'.{home}', __name__), name)
        else:
            try:
                value = import_module(f'.{name}', __name__)
            except ModuleNotFoundError as error:
                if error.name != f'{__name__}.{name}':
                    raise
                raise AttributeError(f'module {__name__!r} has no attribute {name!r}') from None
        globals()[name] = value
        return value

    def __dir__() -> list[str]:
        return sorted({*globals(), *__all__})

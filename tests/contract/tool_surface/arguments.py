"""Tool arguments the request recorder cannot derive from a schema alone.

The recorder generates arguments from each tool's published input schema. Some
tools validate further (a closed set of words, an SQL verb, one of two
alternatives), so a generated placeholder never reaches the network. The values
below are the smallest valid inputs for those tools, taken from each
connector's own validation messages and docstrings.

``CONSTRUCTOR_SETTINGS`` adds optional constructor settings some tools require
(a sender address, a routing key, a data-plane host). ``CLASS_ARGUMENTS``
replaces a generated argument for every tool of a connector that takes it.
``RESPONSE_BODIES`` replaces the canned ``{}`` response for connectors that
refuse a body without their envelope. ``TOOL_ARGUMENTS`` sets arguments for one
tool in both calls (required-only and all-arguments); ``OMIT`` removes an argument
the all-arguments call would otherwise send alongside its alternative.
"""

# pyright: strict

from __future__ import annotations

from typing import Final

OMIT: Final = object()

# Response bodies for connectors that check an envelope before shaping a result
# (the default canned body is ``{}``).
RESPONSE_BODIES: dict[str, bytes] = {
    'SlackToolSet': b'{"ok": true}',
}

CONSTRUCTOR_SETTINGS: dict[str, dict[str, object]] = {
    'GreenhouseToolSet': {'on_behalf_of': '101'},
    'N8nToolSet': {'base_url': 'https://n8n.example.test'},
    'NewRelicToolSet': {'ingest_license_key': 'placeholder-ingest-key'},
    'PagerDutyToolSet': {
        'from_email': 'oncall@example.test',
        'events_routing_key': 'placeholder-routing-key',
    },
    'PineconeToolSet': {'index_host': 'https://index-1.svc.example.test'},
    'PostHogToolSet': {'project_api_key': 'placeholder-project-key'},
}

CLASS_ARGUMENTS: dict[str, dict[str, object]] = {
    'AlpacaToolSet': {'side': 'buy'},
    'BigQueryToolSet': {'sql': 'SELECT 1'},
    'BinanceToolSet': {'side': 'BUY'},
    'BitbucketToolSet': {'kind': 'bug', 'state': 'OPEN'},
    'BoxToolSet': {'item_type': 'file'},
    'BrazeToolSet': {'subscription_state': 'subscribed'},
    'GoogleCalendarToolSet': {
        'scope_type': 'user',
        'response_status': 'accepted',
        'role': 'reader',
    },
    'GoogleDriveToolSet': {'permission_type': 'user', 'role': 'reader'},
    'HubSpotToolSet': {
        'object_type': 'contacts',
        'from_object_type': 'contacts',
        'to_object_type': 'companies',
        'engagement_type': 'notes',
    },
    'JumpCloudToolSet': {'op': 'add'},
    'MarketoToolSet': {'action': 'createOrUpdate', 'input': [{'id': 101}]},
    'OneLoginToolSet': {'user_id': 101},
    'OutlookCalendarToolSet': {'response': 'accept'},
    'PagerDutyToolSet': {'urgency': 'high'},
    'RampToolSet': {'card_type': 'virtual'},
    'RedditToolSet': {'kind': 'self', 'direction': 1},
    'SalesforceToolSet': {'object_name': 'Account'},
    'ServiceNowToolSet': {'table': 'incident', 'order_by': 'number', 'display_value': 'true'},
    'SigmaToolSet': {'format': 'csv'},
    'SnowflakeToolSet': {'name': 'ORDERS', 'sql': 'SELECT 1'},
    'StatuspageToolSet': {'status': 'operational'},
    'SupabaseToolSet': {'table': 'orders', 'function_name': 'match_documents'},
    'ThreadsToolSet': {'media_type': 'TEXT'},
    'TikTokAdsToolSet': {'operation_status': 'ENABLE'},
    'TradierToolSet': {'side': 'buy'},
    'WhatsAppBusinessToolSet': {'media_type': 'image'},
    'WorkatoToolSet': {'status': 'succeeded'},
    'ZoomToolSet': {'action': 'create'},
}

TOOL_ARGUMENTS: dict[str, dict[str, object]] = {
    'AmazonLambdaToolSet.update_function_code': {
        'zip_file': b'PK',
        's3_bucket': OMIT,
        's3_key': OMIT,
        's3_object_version': OMIT,
        'image_uri': OMIT,
    },
    'AzureDevOpsToolSet.complete_pull_request': {'repository': 'repo-1', 'pull_request_id': 7},
    'BitbucketToolSet.create_issue': {'repo_slug': 'repo-1'},
    'BitbucketToolSet.list_pull_requests': {'repo_slug': 'repo-1'},
    'BitbucketToolSet.merge_pull_request': {'repo_slug': 'repo-1', 'pr_id': 7},
    'BlueskyToolSet.like': {
        'uri': 'at://did:plc:example/app.bsky.feed.post/1',
        'cid': 'cid-1',
        'post': OMIT,
    },
    'BlueskyToolSet.repost': {
        'uri': 'at://did:plc:example/app.bsky.feed.post/1',
        'cid': 'cid-1',
        'post': OMIT,
    },
    'BrazeToolSet.delete_users': {'external_ids': ['external-1'], 'braze_ids': OMIT},
    'BrazeToolSet.export_user_ids': {'external_ids': ['external-1'], 'email_address': OMIT},
    'GitHubToolSet.close_issue': {'repo': 'repo-1', 'issue_number': 7},
    'GitHubToolSet.merge_pull_request': {'repo': 'repo-1', 'pull_number': 7},
    'GitHubToolSet.reopen_issue': {'repo': 'repo-1', 'issue_number': 7},
    'GitHubToolSet.update_issue': {'repo': 'repo-1', 'issue_number': 7, 'patch': {'title': 'x'}},
    'GoogleDocsToolSet.delete_content_range': {'start_index': 1, 'end_index': 5},
    'KubernetesToolSet.apply_manifest': {
        'manifest': {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'config-1'}},
    },
    'EbayToolSet.issue_refund': {
        'reason_for_refund': 'BUYER_CANCEL',
        'order_level_refund_amount': {'value': '1.00', 'currency': 'USD'},
        'refund_items': OMIT,
    },
    'LinkedInAdsToolSet.ad_analytics': {'pivot': 'CAMPAIGN'},
    'LookerToolSet.run_look': {'result_format': 'csv'},
    'LookerToolSet.run_query': {'result_format': 'csv'},
    'LoopsToolSet.find_contact': {'email': 'person@example.test', 'user_id': OMIT},
    # Partner-hub webhooks only accept the provider's own hosts (U06-D1).
    'MakeToolSet.trigger_webhook': {'webhook_url': 'https://hook.eu1.make.com/abc123'},
    'N8nToolSet.trigger_webhook': {'webhook_url': 'https://n8n.example.test/webhook/order'},
    'PipedreamToolSet.invoke_http_trigger': {'trigger_url': 'https://eo1abc.m.pipedream.net'},
    'WorkatoToolSet.run_recipe_trigger': {
        'trigger_url': 'https://webhooks.workato.com/webhooks/rest/abc/new-order'
    },
    'MagentoToolSet.upsert_product': {'product': {'sku': 'sku-1', 'name': 'Item'}},
    'MetabaseToolSet.query_dataset': {
        'query_type': 'native',
        'native': {'query': 'SELECT 1'},
        'query': OMIT,
    },
    'MicrosoftFilesToolSet.upload_small_file': {'content_base64': 'aGVsbG8='},
    'PagerDutyToolSet.update_incident': {'status': 'acknowledged'},
    'PineconeToolSet.delete_vectors': {'ids': ['vector-1'], 'filter': OMIT, 'delete_all': OMIT},
    'PineconeToolSet.query': {'vector': [0.5], 'id': OMIT},
    'QuickBooksToolSet.delete_entity': {
        'entity': 'Invoice',
        'payload': {'Id': '1', 'SyncToken': '0'},
    },
    'QuickBooksToolSet.update_entity': {
        'entity': 'Invoice',
        'payload': {'Id': '1', 'SyncToken': '0'},
    },
    'RampToolSet.create_card': {
        'payload': {'user_id': 'user-1', 'display_name': 'Card', 'card_program_id': 'program-1'},
    },
    'RedditToolSet.submit_post': {'text': 'Body text.', 'url': OMIT},
    'SalesforceToolSet.upsert_record': {'external_field': 'External_Id__c'},
    'SalesforceToolSet.query_all': {'query': 'SELECT Id FROM Account'},
    'SalesforceToolSet.query_more': {'next_records_url': '/services/data/v60.0/query/01gD0-2000'},
    'SalesforceToolSet.soql_query': {'query': 'SELECT Id FROM Account'},
    'SalesforceToolSet.sosl_search': {'query': 'FIND {Acme}'},
    'SlackToolSet.user_lookup': {'user_id': 'U101', 'email': OMIT},
    'StatuspageToolSet.update_component': {'name': 'API'},
    'StripeToolSet.create_checkout_session': {'mode': 'payment'},
    'StripeToolSet.create_customer': {'email': 'person@example.test'},
    'StripeToolSet.update_customer': {'email': 'person@example.test'},
    'WhatsAppBusinessToolSet.send_media': {'media_id': 'media-1', 'link': OMIT},
    'ZendeskToolSet.merge_tickets': {'source_ticket_ids': ['102']},
    'TwilioToolSet.make_call': {'url': 'https://hooks.example.test/twiml', 'twiml': OMIT},
    'WeaviateToolSet.create_class': {'schema': {'class': 'Document'}},
}

# pyright: strict
"""Lambda configuration changes are destructive; S3 code needs a key (U06-D10)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.aws_lambda import AmazonLambdaToolSet
from maivn_tools.core.backends import TOOLIFY_ATTR
from maivn_tools.testing import MockTransport, json_response


def test_update_function_configuration_is_marked_destructive() -> None:
    options = vars(AmazonLambdaToolSet.update_function_configuration)[TOOLIFY_ATTR]
    assert options.destructive is True


def test_an_s3_bucket_without_a_key_is_refused_before_any_request() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    toolset = AmazonLambdaToolSet(
        access_key='AKIDEXAMPLE', secret_key='secret', region='us-east-1', transport=transport
    )

    with pytest.raises(ValueError, match='s3_key'):
        toolset.update_function_code(function_name='fn', s3_bucket='code-bucket')

    assert transport.requests == []

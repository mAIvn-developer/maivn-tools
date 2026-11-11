# pyright: strict
"""Doppler downloads in text formats return the text (U06-D28)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.doppler import DopplerToolSet
from maivn_tools.testing import MockTransport, json_response, text_response


@pytest.mark.parametrize('fmt', ['env', 'docker', 'yaml', 'env-no-quotes'])
def test_text_formats_return_the_document_as_content(fmt: str) -> None:
    transport = MockTransport()
    transport.enqueue(text_response('DB_URL="postgres://x"\n'))
    doppler = DopplerToolSet(token='dp.st.x', transport=transport)

    result = doppler.download_secrets(project='app', config='prd', format=fmt)

    assert result == {'format': fmt, 'content': 'DB_URL="postgres://x"\n'}


def test_json_is_still_decoded() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'DB_URL': 'postgres://x'}))
    doppler = DopplerToolSet(token='dp.st.x', transport=transport)

    assert doppler.download_secrets(project='app', config='prd') == {'DB_URL': 'postgres://x'}

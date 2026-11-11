# pyright: strict
"""A socket read timeout surfaces as the runtime TimeoutError (U06-D29)."""

from __future__ import annotations

import builtins
import urllib.request

import pytest

from maivn_tools.runtime.errors import TimeoutError as RuntimeTimeoutError
from maivn_tools.runtime.errors import TransportError
from maivn_tools.runtime.http import HttpRequest, UrllibTransport


class _TimingOutOpener:
    def open(self, request: urllib.request.Request, timeout: float) -> object:
        message = 'The read operation timed out'
        raise builtins.TimeoutError(message)


def test_a_read_timeout_is_a_runtime_timeout_error() -> None:
    transport = UrllibTransport()
    transport._opener = _TimingOutOpener()  # pyright: ignore[reportPrivateUsage, reportAttributeAccessIssue]  # noqa: SLF001

    with pytest.raises(RuntimeTimeoutError) as caught:
        transport.send(HttpRequest(method='GET', url='https://api.example.test/x'))

    assert isinstance(caught.value, TransportError)
    assert isinstance(caught.value.__cause__, builtins.TimeoutError)

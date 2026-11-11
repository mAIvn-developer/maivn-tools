"""URL path segments built from caller-supplied values.

A value placed into a URL path must not change which endpoint the request
reaches: a ``/``, ``?``, ``#`` or ``..`` inside an id would otherwise select
another resource, add query parameters, or drop the rest of the path, all
with the connector's credential attached.
"""

# pyright: strict

from __future__ import annotations

from urllib.parse import quote

_DOT_SEGMENTS = frozenset({'.', '..'})


def segment(value: object) -> str:
    """Return ``value`` as one fully percent-encoded path segment.

    For identifiers: every character except the unreserved ones
    (``A-Z a-z 0-9 - . _ ~``) is encoded, ``/`` included.
    """
    if isinstance(value, bool):
        message = 'a path segment cannot be a boolean'
        raise ValueError(message)
    if not isinstance(value, (str, int)):
        message = f'a path segment must be text or an integer, not {type(value).__name__}'
        raise ValueError(message)
    text = str(value)
    if not text or text in _DOT_SEGMENTS:
        message = f'invalid path segment: {text!r}'
        raise ValueError(message)
    return quote(text, safe='')


def path_segments(value: str) -> str:
    """Return a ``/``-separated path with each segment percent-encoded.

    For values that are paths in the provider's API (repository file paths,
    object keys): ``/`` separates segments and is kept; empty, ``.`` and
    ``..`` segments are refused.
    """
    return '/'.join(segment(part) for part in value.split('/'))


def path_as_segment(value: str) -> str:
    """Return a ``/``-separated path encoded as ONE segment (``/`` becomes ``%2F``).

    For providers that take a whole path in a single segment (GitLab project
    paths and repository file paths); empty, ``.`` and ``..`` segments are
    refused as in :func:`path_segments`.
    """
    path_segments(value)
    return quote(value, safe='')


_SEGMENT_BREAKERS = frozenset('/\\?#%')


def checked_segment(value: str) -> str:
    """Return ``value`` unchanged once it is known to stay one path segment.

    For configuration values whose provider form carries characters that
    :func:`segment` would encode (Graph drive ids ``b!...``, mailbox addresses
    ``name@example.com``), so encoding them would change the request path.
    Empty, ``.``, ``..`` and values holding ``/ \\ ? # %`` are refused.
    """
    if not value or value in _DOT_SEGMENTS or not _SEGMENT_BREAKERS.isdisjoint(value):
        message = f'invalid path segment: {value!r}'
        raise ValueError(message)
    return value

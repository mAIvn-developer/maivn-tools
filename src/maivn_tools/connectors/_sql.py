"""Read-only SQL guard shared by the warehouse and BI connectors.

A statement passes when it is a single SELECT, WITH or EXPLAIN without a
data- or schema-changing keyword. This is a guard against obvious mutations
sent under a READ permission, not a SQL parser; the database account the
connector uses should still be read-only.
"""

# pyright: strict

from __future__ import annotations

import re

_FORBIDDEN_KEYWORDS = re.compile(
    r'\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge)\b',
    re.IGNORECASE,
)
_PLAIN_IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')

SELECT_WITH_EXPLAIN = frozenset({'select', 'with', 'explain'})


def without_string_literals(
    sql: str, *, double_quoted: bool = False, dollar_quoted: bool = False
) -> str:
    """Return ``sql`` with every string literal's content blanked out.

    For dialects where a backslash escapes the next character inside a
    literal (BigQuery, Snowflake); a doubled quote reads as two adjacent literals,
    which blanks the same text.
    ``double_quoted`` treats ``"..."`` as a string (BigQuery), and
    ``dollar_quoted`` blanks ``$$...$$`` blocks (Snowflake). An unterminated
    literal is kept as text, so a keyword after it still counts (fail closed).
    """
    quotes = '\'"' if double_quoted else "'"
    out: list[str] = []
    index = 0
    while index < len(sql):
        if dollar_quoted and sql.startswith('$$', index):
            end = sql.find('$$', index + 2)
            if end == -1:
                out.append(sql[index:])
                break
            out.append("''")
            index = end + 2
            continue
        quote = sql[index]
        if quote not in quotes:
            out.append(quote)
            index += 1
            continue
        start = index
        index += 1
        closed = False
        while index < len(sql):
            if sql[index] == '\\':
                index += 2
            elif sql[index] != quote:
                index += 1
            else:
                index += 1
                closed = True
                break
        if not closed:
            out.append(sql[start:])
            break
        out.append("''")
    return ''.join(out)


def is_plain_identifier(name: str) -> bool:
    """Return whether ``name`` is a plain SQL identifier: ``[A-Za-z_][A-Za-z0-9_]*``.

    Connectors that interpolate a schema or table name into a quoted
    identifier accept only this shape, so no quote character can break out.
    """
    return bool(_PLAIN_IDENTIFIER.fullmatch(name))


def check_read_only_sql(
    sql: object,
    *,
    forbidden: re.Pattern[str],
    statements: frozenset[str],
    statements_message: str,
    ignore_string_literals: bool = False,
) -> None:
    """Raise ``ValueError`` unless ``sql`` is one statement led by ``statements``
    and free of the ``forbidden`` keywords.

    ``ignore_string_literals`` (BigQuery) skips keywords inside ``'...'`` and
    ``"..."`` strings; leave it off where the target database's escaping is
    unknown.
    """
    stripped = sql.strip().rstrip(';') if isinstance(sql, str) else ''
    if not stripped.strip():
        raise ValueError('sql must be a non-empty string')
    if ';' in stripped:
        raise ValueError('Compound statements are not allowed')
    first_word = stripped.split(None, 1)[0].lower()
    if first_word not in statements:
        raise ValueError(statements_message)
    code = (
        without_string_literals(stripped, double_quoted=True)
        if ignore_string_literals
        else stripped
    )
    if forbidden.search(code):
        raise ValueError('Query contains a forbidden mutation keyword')


def validate_read_only_sql(sql: object, *, ignore_string_literals: bool = False) -> None:
    """Raise ``ValueError`` unless ``sql`` is one read-only SELECT, WITH or EXPLAIN.

    The warehouse and BI form of :func:`check_read_only_sql` (Metabase forwards
    to many databases, so it keeps string literals in the keyword scan).
    """
    check_read_only_sql(
        sql,
        forbidden=_FORBIDDEN_KEYWORDS,
        statements=SELECT_WITH_EXPLAIN,
        statements_message='Only SELECT, WITH, and EXPLAIN statements are allowed',
        ignore_string_literals=ignore_string_literals,
    )

# pyright: strict
"""The package root loads each export on first use and still offers every name."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

import maivn_tools

_ROOT = Path(maivn_tools.__file__)
_EXPORT_MODULES = maivn_tools._EXPORT_MODULES  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


def _typed_imports() -> dict[str, tuple[str, ...]]:
    tree = ast.parse(_ROOT.read_text(encoding='utf-8'))
    block = next(node for node in tree.body if isinstance(node, ast.If))
    return {
        node.module or '': tuple(alias.name for alias in node.names)
        for node in block.body
        if isinstance(node, ast.ImportFrom)
    }


def test_the_export_table_matches_the_typed_imports_and_the_public_list() -> None:
    assert _typed_imports() == _EXPORT_MODULES
    names = [name for group in _EXPORT_MODULES.values() for name in group]
    assert sorted([*names, '__version__']) == sorted(maivn_tools.__all__)


def test_every_exported_name_is_the_object_its_home_module_defines() -> None:
    for module, names in _EXPORT_MODULES.items():
        home = import_module(f'maivn_tools.{module}')
        for name in names:
            assert getattr(maivn_tools, name) is getattr(home, name), name


def _probe(code: str) -> str:
    """Run a fixed probe in a fresh interpreter that imports this same package."""
    environment = dict(os.environ)
    environment['PYTHONPATH'] = os.pathsep.join(
        [str(_ROOT.parent.parent), environment.get('PYTHONPATH', '')]
    )
    result = subprocess.run(  # noqa: S603 - a fixed probe run by this interpreter.
        [sys.executable, '-c', code],
        capture_output=True,
        text=True,
        check=True,
        env=environment,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    return result.stdout.strip()


def test_importing_the_package_loads_no_connector_and_no_document_library() -> None:
    loaded = _probe(
        'import sys\n'
        'import maivn_tools\n'
        "heavy = ('maivn', 'openpyxl', 'pptx', 'docx', 'reportlab', 'PIL')\n"
        "print(sorted(m for m in sys.modules if m.startswith('maivn_tools.') or m in heavy))\n"
    )
    assert loaded == "['maivn_tools.__version__']"


@pytest.mark.parametrize(
    'first',
    [
        'maivn_tools.runtime',
        'maivn_tools.runtime.http',
        'maivn_tools.auth',
        'maivn_tools.core',
        'maivn_tools.events',
        'maivn_tools.files',
        'maivn_tools.connectors.google_workspace',
        'maivn_tools.connectors.aws_s3',
    ],
)
def test_any_part_of_the_package_can_be_the_first_import(first: str) -> None:
    """No part relies on another having been imported before it.

    The package root used to import everything in one fixed order, which hid a cycle
    between ``runtime.http`` and ``auth.oauth_flow``.
    """
    assert _probe(f'import {first}\nprint("ok")\n') == 'ok'


@pytest.mark.parametrize('name', ['auth', 'connectors', 'core', 'runtime'])
def test_subpackages_stay_reachable_as_attributes(name: str) -> None:
    """``import maivn_tools`` then ``maivn_tools.runtime`` worked before and still does."""
    assert _probe(f'import maivn_tools\nprint(maivn_tools.{name}.__name__)\n') == (
        f'maivn_tools.{name}'
    )


def test_an_unknown_name_is_an_attribute_error() -> None:
    with pytest.raises(AttributeError, match='no_such_export'):
        getattr(maivn_tools, 'no_such_export')  # noqa: B009 - the lookup itself is under test.
    assert not hasattr(maivn_tools, '_no_such_private_name')


@pytest.mark.parametrize('name', ['', '.auth', 'connectors.slack', 'auth.oauth', 'a b'])
def test_a_name_that_is_not_one_plain_name_is_an_attribute_error(name: str) -> None:
    """Only a plain name can be an export or a subpackage; nothing else is imported."""
    assert not hasattr(maivn_tools, name)
    assert name not in vars(maivn_tools)


def test_a_built_in_sign_in_descriptor_is_found_before_its_connector_is_imported() -> None:
    """A host asks for a connector's sign-in facts without importing the connector first."""
    found = _probe(
        'from maivn_tools.auth import get_oauth_connector_descriptor\n'
        "print(get_oauth_connector_descriptor('gmail') is not None)\n"
        "print(get_oauth_connector_descriptor('no-such-connector') is None)\n"
    )
    assert found.split() == ['True', 'True']


def test_the_listing_offers_every_public_name() -> None:
    assert set(maivn_tools.__all__) <= set(dir(maivn_tools))

# pyright: strict
"""LocalFilesToolSet never deletes its root or escapes it (U06-D12, D13)."""

from __future__ import annotations

from pathlib import Path

import pytest

from maivn_tools.connectors.files import LocalFilesToolSet


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / 'root'
    (root / 'docs').mkdir(parents=True)
    (root / 'a.txt').write_text('alpha', encoding='utf-8')
    (root / 'docs' / 'b.txt').write_text('beta', encoding='utf-8')
    return root


# MARK: - U06-D12: move_file cannot delete the root or a directory


@pytest.mark.parametrize('destination', ['', '.', 'docs/..'])
def test_moving_onto_the_root_is_refused_and_nothing_is_deleted(
    sandbox: Path, destination: str
) -> None:
    files = LocalFilesToolSet(sandbox)

    with pytest.raises(ValueError, match='root'):
        files.move_file('a.txt', destination, overwrite=True)

    assert (sandbox / 'a.txt').read_text(encoding='utf-8') == 'alpha'
    assert (sandbox / 'docs' / 'b.txt').exists()


def test_moving_the_root_itself_is_refused(sandbox: Path) -> None:
    with pytest.raises(ValueError, match='root'):
        LocalFilesToolSet(sandbox).move_file('', 'moved', overwrite=True)

    assert (sandbox / 'a.txt').exists()


def test_overwriting_a_directory_is_refused(sandbox: Path) -> None:
    with pytest.raises(IsADirectoryError):
        LocalFilesToolSet(sandbox).move_file('a.txt', 'docs', overwrite=True)

    assert (sandbox / 'docs' / 'b.txt').exists()
    assert (sandbox / 'a.txt').exists()


def test_overwriting_a_file_still_works(sandbox: Path) -> None:
    files = LocalFilesToolSet(sandbox)

    files.move_file('a.txt', 'docs/b.txt', overwrite=True)

    assert (sandbox / 'docs' / 'b.txt').read_text(encoding='utf-8') == 'alpha'
    assert not (sandbox / 'a.txt').exists()


# MARK: - U06-D13: symlinks that resolve outside the root are never followed


@pytest.fixture
def escaping_link(sandbox: Path, tmp_path: Path) -> Path:
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret.txt').write_text('TOP-SECRET needle', encoding='utf-8')
    link = sandbox / 'link.txt'
    try:
        link.symlink_to(outside / 'secret.txt')
        (sandbox / 'linkdir').symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('creating symlinks needs a privilege this account lacks')
    return link


def test_search_text_skips_files_that_resolve_outside_the_root(
    sandbox: Path, escaping_link: Path
) -> None:
    (sandbox / 'inside.txt').write_text('needle inside', encoding='utf-8')

    hits = LocalFilesToolSet(sandbox, follow_symlinks=True).search_text('needle')

    assert [hit['path'] for hit in hits] == ['inside.txt']


def test_list_tree_skips_files_that_resolve_outside_the_root(
    sandbox: Path, escaping_link: Path
) -> None:
    entries = LocalFilesToolSet(sandbox, follow_symlinks=True).list_tree()

    assert {entry['path'] for entry in entries} == {'a.txt', 'docs/b.txt'}


def test_list_directory_does_not_describe_an_escaping_link(
    sandbox: Path, escaping_link: Path
) -> None:
    entries = LocalFilesToolSet(sandbox).list_directory()

    names = {entry.get('name') for entry in entries}
    assert 'link.txt' not in names
    assert 'linkdir' not in names

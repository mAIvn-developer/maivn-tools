# pyright: strict
"""Characterization tests for the sandboxed local-filesystem connector.

Security focus: every tool must refuse paths that escape ``root`` (``..``,
absolute paths, Windows drive letters and UNC paths, symlinks) before touching
the filesystem, and write tools must respect size and overwrite guards. Every
test works inside ``tmp_path``.
"""

from __future__ import annotations

import base64
import inspect
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from maivn_tools.connectors.files import LocalFilesToolSet, PathOutsideRootError


@pytest.fixture
def world(tmp_path: Path) -> tuple[Path, Path]:
    """Return ``(root, outside)``: the sandbox and a sibling directory with a secret."""
    root = tmp_path / 'root'
    outside = tmp_path / 'outside'
    root.mkdir()
    outside.mkdir()
    (outside / 'secret.txt').write_bytes(b'TOP-SECRET needle')
    (root / 'notes.txt').write_bytes(b'alpha\nbeta needle\ngamma\n')
    (root / 'data.bin').write_bytes(b'\x00\x01\x02binary')
    (root / 'docs').mkdir()
    (root / 'docs' / 'a.md').write_bytes(b'# A\nneedle in docs\n')
    (root / 'docs' / 'deep').mkdir()
    (root / 'docs' / 'deep' / 'b.txt').write_text('deep', encoding='utf-8')
    return root, outside


def _tool(root: Path, **kwargs: Any) -> LocalFilesToolSet:
    return LocalFilesToolSet(root, **kwargs)


def _make_symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):
        pytest.skip('symlinks are not available in this environment')


# MARK: Construction


def test_constructor_validates_limits_and_exposes_root(world: tuple[Path, Path]) -> None:
    root, _ = world
    assert _tool(root).root == root.resolve()
    with pytest.raises(ValueError, match='max_read_bytes'):
        _tool(root, max_read_bytes=0)
    with pytest.raises(ValueError, match='max_write_bytes'):
        _tool(root, max_write_bytes=0)
    with pytest.raises(NotADirectoryError):
        _tool(root / 'notes.txt')
    with pytest.raises(FileNotFoundError):
        _tool(root / 'missing')


# MARK: Root escape attempts, every tool


_ESCAPES = [
    '..',
    '../outside',
    '../outside/secret.txt',
    'docs/../../outside/secret.txt',
    'docs/deep/../../../outside',
]


def _absolute_escape(outside: Path) -> list[str]:
    paths = [str(outside), str(outside / 'secret.txt')]
    if os.name == 'nt':
        paths += [
            'C:\\Windows\\win.ini',
            '\\\\server\\share\\x.txt',
            'Z:secret.txt',
            '\\Windows\\win.ini',
        ]
    else:
        paths += ['/etc/passwd']
    return paths


READ_TOOLS: list[tuple[str, Callable[[LocalFilesToolSet, str], Any]]] = [
    ('list_directory', lambda t, p: t.list_directory(p)),
    ('read_text_file', lambda t, p: t.read_text_file(p)),
    ('read_bytes_file', lambda t, p: t.read_bytes_file(p)),
    ('search_text', lambda t, p: t.search_text('needle', path=p)),
    ('list_tree', lambda t, p: t.list_tree(p)),
    ('file_exists', lambda t, p: t.file_exists(p)),
    ('get_file_info', lambda t, p: t.get_file_info(p)),
]

WRITE_TOOLS: list[tuple[str, Callable[[LocalFilesToolSet, str], Any]]] = [
    (
        'write_text_file',
        lambda t, p: t.write_text_file(p, 'x', overwrite=True, create_parents=True),
    ),
    (
        'write_bytes_file',
        lambda t, p: t.write_bytes_file(p, 'eA==', overwrite=True, create_parents=True),
    ),
    ('append_text_file', lambda t, p: t.append_text_file(p, 'x')),
    ('make_directory', lambda t, p: t.make_directory(p)),
    ('copy_file source', lambda t, p: t.copy_file(p, 'copy.txt')),
    ('copy_file destination', lambda t, p: t.copy_file('notes.txt', p, overwrite=True)),
    ('move_file source', lambda t, p: t.move_file(p, 'moved.txt')),
    ('move_file destination', lambda t, p: t.move_file('notes.txt', p, overwrite=True)),
    ('delete_file', lambda t, p: t.delete_file(p)),
    ('remove_directory', lambda t, p: t.remove_directory(p, recursive=True)),
]


@pytest.mark.parametrize(
    ('name', 'call'), READ_TOOLS + WRITE_TOOLS, ids=lambda v: v if isinstance(v, str) else ''
)
@pytest.mark.parametrize('escape', _ESCAPES)
def test_every_tool_refuses_relative_traversal(
    world: tuple[Path, Path], name: str, call: Callable[[LocalFilesToolSet, str], Any], escape: str
) -> None:
    root, outside = world
    with pytest.raises(PathOutsideRootError, match='escapes the connector root'):
        call(_tool(root), escape)
    assert (outside / 'secret.txt').read_text(encoding='utf-8') == 'TOP-SECRET needle'
    assert sorted(p.name for p in outside.iterdir()) == ['secret.txt']
    assert sorted(p.name for p in root.iterdir()) == ['data.bin', 'docs', 'notes.txt']


@pytest.mark.parametrize(
    ('name', 'call'), READ_TOOLS + WRITE_TOOLS, ids=lambda v: v if isinstance(v, str) else ''
)
def test_every_tool_refuses_absolute_and_drive_paths(
    world: tuple[Path, Path], name: str, call: Callable[[LocalFilesToolSet, str], Any]
) -> None:
    root, outside = world
    tool = _tool(root)
    for escape in _absolute_escape(outside):
        with pytest.raises(PathOutsideRootError):
            call(tool, escape)
    assert (outside / 'secret.txt').read_text(encoding='utf-8') == 'TOP-SECRET needle'
    assert sorted(p.name for p in outside.iterdir()) == ['secret.txt']


def test_sibling_directory_sharing_the_root_prefix_is_outside(tmp_path: Path) -> None:
    root = tmp_path / 'data'
    sibling = tmp_path / 'data-private'
    root.mkdir()
    sibling.mkdir()
    (sibling / 'x.txt').write_text('private', encoding='utf-8')
    with pytest.raises(PathOutsideRootError):
        _tool(root).read_text_file('../data-private/x.txt')


def test_dotdot_that_stays_inside_the_root_is_allowed(world: tuple[Path, Path]) -> None:
    root, _ = world
    result = _tool(root).read_text_file('docs/deep/../a.md')
    assert result['path'] == 'docs/a.md'
    assert 'needle' in result['content']


def test_tilde_is_not_expanded_to_the_home_directory(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    assert tool.file_exists('~') == {
        'path': '~',
        'exists': False,
        'is_dir': False,
        'is_file': False,
    }
    assert not any(p.name == '~' for p in Path.home().iterdir() if p.name == '~')


def test_symlink_pointing_outside_is_refused_by_direct_tools(world: tuple[Path, Path]) -> None:
    root, outside = world
    _make_symlink(root / 'link.txt', outside / 'secret.txt')
    _make_symlink(root / 'linkdir', outside)
    tool = _tool(root)
    for call in (
        lambda: tool.read_text_file('link.txt'),
        lambda: tool.read_bytes_file('link.txt'),
        lambda: tool.get_file_info('link.txt'),
        lambda: tool.file_exists('link.txt'),
        lambda: tool.write_text_file('link.txt', 'pwned', overwrite=True),
        lambda: tool.append_text_file('link.txt', 'pwned'),
        lambda: tool.delete_file('link.txt'),
        lambda: tool.list_directory('linkdir'),
        lambda: tool.read_text_file('linkdir/secret.txt'),
        lambda: tool.write_text_file('linkdir/new.txt', 'pwned'),
        lambda: tool.copy_file('link.txt', 'copy.txt'),
    ):
        with pytest.raises(PathOutsideRootError):
            call()
    assert (outside / 'secret.txt').read_text(encoding='utf-8') == 'TOP-SECRET needle'
    assert sorted(p.name for p in outside.iterdir()) == ['secret.txt']


def test_symlink_pointing_inside_the_root_is_followed(world: tuple[Path, Path]) -> None:
    root, _ = world
    _make_symlink(root / 'alias.md', root / 'docs' / 'a.md')
    assert 'needle in docs' in _tool(root).read_text_file('alias.md')['content']


def test_walkers_do_not_descend_into_symlinked_directories_by_default(
    world: tuple[Path, Path],
) -> None:
    root, outside = world
    _make_symlink(root / 'linkdir', outside)
    tool = _tool(root)
    assert all(not m['path'].startswith('linkdir') for m in tool.search_text('needle'))
    assert all(not e['path'].startswith('linkdir') for e in tool.list_tree())


# MARK: Path argument shapes


def test_path_argument_accepts_strings_dicts_and_lists(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    assert tool.read_text_file('notes.txt')['path'] == 'notes.txt'
    for shape in (
        {'path': 'notes.txt'},
        {'file_path': 'notes.txt'},
        {'destination': 'notes.txt'},
        {'source': 'notes.txt'},
        [{'nothing': 1}, {'path': 'notes.txt'}],
        ({'path': 'notes.txt'},),
        ['notes.txt'],
    ):
        assert tool.read_text_file(shape)['path'] == 'notes.txt'


def test_path_argument_rejects_unusable_shapes(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    with pytest.raises(ValueError, match='dict candidate has no path'):
        tool.read_text_file({'name': 'notes.txt'})
    with pytest.raises(ValueError, match='no usable path'):
        tool.read_text_file([{'x': 1}, 5])
    with pytest.raises(ValueError, match='no usable path'):
        tool.read_text_file([])
    with pytest.raises(ValueError, match='string or a file dict'):
        tool.read_text_file(42)
    with pytest.raises(ValueError, match='string or a file dict'):
        tool.list_directory(42)
    with pytest.raises(ValueError, match='string or a file dict'):
        tool.search_text('x', path=42)
    with pytest.raises(ValueError, match='string or a file dict'):
        tool.list_tree(42)


def test_list_directory_accepts_a_folder_dict_from_a_previous_listing(
    world: tuple[Path, Path],
) -> None:
    root, _ = world
    tool = _tool(root)
    folder = next(e for e in tool.list_directory() if e['name'] == 'docs')
    assert [e['name'] for e in tool.list_directory(folder)] == ['a.md', 'deep']


# MARK: Reads


def test_list_directory_summaries_sorting_pattern_and_limits(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    entries = tool.list_directory()
    assert [(e['name'], e['kind']) for e in entries] == [
        ('data.bin', 'file'),
        ('docs', 'folder'),
        ('notes.txt', 'file'),
    ]
    assert [k for k in entries[0] if k.endswith('_ref')] == ['file_ref']
    assert entries[0]['file_ref'] == 'file_1'
    assert entries[1]['folder_ref'] == 'folder_2'
    assert entries[1]['size'] is None
    assert entries[2]['size'] == len('alpha\nbeta needle\ngamma\n')
    assert entries[2]['mime_hint'] == 'text/plain'
    assert entries[2]['modified_at'] is not None
    assert [e['name'] for e in tool.list_directory('', '*.txt')] == ['notes.txt']
    assert [e['name'] for e in tool.list_directory(max_results=2)] == ['data.bin', 'docs']
    assert tool.list_directory(include_ids=True) == entries


def test_list_directory_raw_shape_and_validation(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    raw = tool.list_directory('docs', include_metadata=False)
    assert raw == [
        {
            'path': 'docs/a.md',
            'is_dir': False,
            'size': len('# A\nneedle in docs\n'),
            'mime_hint': raw[0]['mime_hint'],
        },
        {'path': 'docs/deep', 'is_dir': True, 'size': None, 'mime_hint': None},
    ]
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        tool.list_directory(max_results=0)
    with pytest.raises(NotADirectoryError, match=r'notes\.txt'):
        tool.list_directory('notes.txt')


def test_read_text_file_decoding_truncation_and_errors(world: tuple[Path, Path]) -> None:
    root, _ = world
    (root / 'latin.txt').write_bytes('caf\xe9'.encode('latin-1'))
    tool = _tool(root, max_read_bytes=10)
    short = tool.read_text_file('notes.txt')
    assert short['content'] == 'alpha\nbeta'
    assert short['truncated'] is True
    assert short['size'] == len('alpha\nbeta needle\ngamma\n')
    exact = _tool(root, max_read_bytes=len('alpha\nbeta needle\ngamma\n')).read_text_file(
        'notes.txt'
    )
    assert exact['truncated'] is False
    assert _tool(root).read_text_file('latin.txt')['content'] == 'caf\ufffd'
    assert _tool(root).read_text_file('latin.txt', encoding='latin-1')['content'] == 'caf\xe9'
    assert _tool(root).read_text_file('latin.txt', encoding='latin-1')['encoding'] == 'latin-1'
    with pytest.raises(FileNotFoundError, match=r'nope\.txt'):
        tool.read_text_file('nope.txt')
    with pytest.raises(FileNotFoundError, match='docs'):
        tool.read_text_file('docs')


def test_read_bytes_file_truncation_and_errors(world: tuple[Path, Path]) -> None:
    root, _ = world
    result = _tool(root).read_bytes_file('data.bin')
    assert base64.b64decode(result['content_base64']) == b'\x00\x01\x02binary'
    assert result['truncated'] is False
    clipped = _tool(root, max_read_bytes=3).read_bytes_file({'path': 'data.bin'})
    assert base64.b64decode(clipped['content_base64']) == b'\x00\x01\x02'
    assert clipped['truncated'] is True
    assert clipped['size'] == 9
    with pytest.raises(FileNotFoundError):
        _tool(root).read_bytes_file('docs')


def test_search_text_finds_first_match_per_file_with_line_and_snippet(
    world: tuple[Path, Path],
) -> None:
    root, _ = world
    (root / 'unterminated.txt').write_bytes(b'one\ntwo needle')
    (root / 'binary.bin').write_bytes(b'\xff\xfeneedle\xff')
    tool = _tool(root)
    results = tool.search_text('needle')
    by_path = {r['path']: r for r in results}
    assert by_path['notes.txt']['line'] == 2
    assert by_path['notes.txt']['snippet'] == 'beta needle'
    assert by_path['docs/a.md']['line'] == 2
    assert by_path['unterminated.txt']['snippet'] == 'two needle'
    assert by_path['unterminated.txt']['line'] == 2
    assert 'needle' in by_path['binary.bin']['snippet']
    assert [r['match_ref'] for r in results] == [f'match_{i}' for i in range(1, len(results) + 1)]
    assert [r['path'] for r in tool.search_text('needle', path='docs')] == ['docs/a.md']
    assert [r['path'] for r in tool.search_text('needle', pattern='*.md')] == ['docs/a.md']
    assert len(tool.search_text('needle', max_results=1)) == 1
    assert tool.search_text('absent') == []


def test_search_text_validation(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        tool.search_text('')
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        tool.search_text('x', max_results=0)
    with pytest.raises(NotADirectoryError):
        tool.search_text('x', path='notes.txt')


def test_list_tree_depth_pattern_and_limits(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    full = tool.list_tree()
    assert [e['path'] for e in full] == ['data.bin', 'notes.txt', 'docs/a.md', 'docs/deep/b.txt']
    assert all(set(e) == {'path', 'is_dir', 'size', 'mime_hint'} for e in full)
    assert all(e['is_dir'] is False for e in full)
    assert [e['path'] for e in tool.list_tree(max_depth=0)] == ['data.bin', 'notes.txt']
    assert [e['path'] for e in tool.list_tree(max_depth=1)] == [
        'data.bin',
        'notes.txt',
        'docs/a.md',
    ]
    assert [e['path'] for e in tool.list_tree(pattern='*.md')] == ['docs/a.md']
    assert [e['path'] for e in tool.list_tree('docs')] == ['docs/a.md', 'docs/deep/b.txt']
    assert len(tool.list_tree(max_results=2)) == 2
    with pytest.raises(ValueError, match='max_depth'):
        tool.list_tree(max_depth=-1)
    with pytest.raises(ValueError, match='max_results'):
        tool.list_tree(max_results=0)
    with pytest.raises(NotADirectoryError):
        tool.list_tree('notes.txt')


def test_file_exists_and_get_file_info(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    assert tool.file_exists('notes.txt') == {
        'path': 'notes.txt',
        'exists': True,
        'is_dir': False,
        'is_file': True,
    }
    assert tool.file_exists('docs')['is_dir'] is True
    assert tool.file_exists('docs')['is_file'] is False
    assert tool.file_exists('') == {'path': '.', 'exists': True, 'is_dir': True, 'is_file': False}
    assert tool.file_exists('ghost')['exists'] is False
    info = tool.get_file_info('notes.txt')
    assert info['size'] == len('alpha\nbeta needle\ngamma\n')
    assert info['is_file'] is True
    assert info['modified_at'].endswith('+00:00')
    assert tool.get_file_info('docs')['is_dir'] is True
    with pytest.raises(FileNotFoundError, match='ghost'):
        tool.get_file_info('ghost')


# MARK: Writes


def test_write_text_file_overwrite_parents_and_size_limit(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root, max_write_bytes=10)
    result = tool.write_text_file('new.txt', 'hello')
    assert result == {'path': 'new.txt', 'bytes_written': 5, 'size': 5}
    with pytest.raises(FileExistsError, match=r'new\.txt'):
        tool.write_text_file('new.txt', 'again')
    assert tool.write_text_file('new.txt', 'again!', overwrite=True)['size'] == 6
    with pytest.raises(FileNotFoundError, match='sub'):
        tool.write_text_file('sub/x.txt', 'x')
    assert tool.write_text_file('sub/x.txt', 'x', create_parents=True)['path'] == 'sub/x.txt'
    with pytest.raises(ValueError, match='max_write_bytes'):
        tool.write_text_file('big.txt', 'x' * 11)
    assert not (root / 'big.txt').exists()
    assert tool.write_text_file('exact.txt', 'x' * 10)['bytes_written'] == 10
    assert tool.write_text_file('enc.txt', 'caf\xe9', encoding='latin-1')['bytes_written'] == 4
    assert (root / 'enc.txt').read_bytes() == b'caf\xe9'
    with pytest.raises(IsADirectoryError):
        tool.write_text_file('', 'x', overwrite=True)


def test_write_bytes_file_validates_base64_and_limits(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root, max_write_bytes=4)
    assert tool.write_bytes_file({'path': 'b.bin'}, base64.b64encode(b'abcd').decode())['size'] == 4
    assert (root / 'b.bin').read_bytes() == b'abcd'
    with pytest.raises(ValueError, match='valid base64'):
        tool.write_bytes_file(
            'c.bin', 'QUJD!'
        )  # decodes cleanly only if the stray '!' is discarded
    with pytest.raises(ValueError, match='max_write_bytes'):
        tool.write_bytes_file('c.bin', base64.b64encode(b'abcde').decode())
    with pytest.raises(FileExistsError):
        tool.write_bytes_file('b.bin', 'AAAA')
    assert tool.write_bytes_file('deep/x.bin', 'AAAA', create_parents=True)['path'] == 'deep/x.bin'
    assert not (root / 'c.bin').exists()


def test_append_text_file_creates_appends_and_enforces_total_size(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root, max_write_bytes=8)
    assert tool.append_text_file('log.txt', 'abc') == {
        'path': 'log.txt',
        'appended_bytes': 3,
        'size': 3,
    }
    assert tool.append_text_file({'path': 'log.txt'}, 'def') == {
        'path': 'log.txt',
        'appended_bytes': 3,
        'size': 6,
    }
    with pytest.raises(ValueError, match='append would exceed max_write_bytes'):
        tool.append_text_file('log.txt', 'ghi')
    assert (root / 'log.txt').read_text(encoding='utf-8') == 'abcdef'
    assert tool.append_text_file('nested/dir/new.txt', 'x')['path'] == 'nested/dir/new.txt'
    assert tool.append_text_file('log.txt', 'gh')['size'] == 8


def test_make_directory_options_and_root_guard(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    assert tool.make_directory('a/b/c') == {'path': 'a/b/c', 'created': True}
    assert tool.make_directory('a/b/c')['created'] is True
    with pytest.raises(FileExistsError):
        tool.make_directory('a/b/c', exist_ok=False)
    with pytest.raises(FileNotFoundError):
        tool.make_directory('x/y/z', parents=False)
    with pytest.raises(ValueError, match='Refusing to recreate the connector root'):
        tool.make_directory('')
    with pytest.raises(ValueError, match='Refusing to recreate the connector root'):
        tool.make_directory('docs/..')


def test_copy_file_guards_and_metadata(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    result = tool.copy_file('notes.txt', 'copies/notes2.txt')
    assert result == {
        'source': 'notes.txt',
        'destination': 'copies/notes2.txt',
        'size': len('alpha\nbeta needle\ngamma\n'),
    }
    assert (root / 'notes.txt').exists()
    with pytest.raises(FileExistsError, match=r'copies/notes2\.txt'):
        tool.copy_file('notes.txt', 'copies/notes2.txt')
    (root / 'docs' / 'a.md').write_text('new', encoding='utf-8')
    tool.copy_file('docs/a.md', 'copies/notes2.txt', overwrite=True)
    assert (root / 'copies' / 'notes2.txt').read_text(encoding='utf-8') == 'new'
    with pytest.raises(FileNotFoundError):
        tool.copy_file('ghost.txt', 'x.txt')
    with pytest.raises(FileNotFoundError):
        tool.copy_file('docs', 'x.txt')


def test_move_file_guards_and_effects(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    assert tool.move_file('notes.txt', 'archive/notes.txt') == {
        'source': 'notes.txt',
        'destination': 'archive/notes.txt',
    }
    assert not (root / 'notes.txt').exists()
    assert (root / 'archive' / 'notes.txt').exists()
    (root / 'again.txt').write_text('again', encoding='utf-8')
    with pytest.raises(FileExistsError, match=r'archive/notes\.txt'):
        tool.move_file('again.txt', 'archive/notes.txt')
    assert (root / 'again.txt').exists()
    tool.move_file('again.txt', 'archive/notes.txt', overwrite=True)
    assert (root / 'archive' / 'notes.txt').read_text(encoding='utf-8') == 'again'
    with pytest.raises(FileNotFoundError):
        tool.move_file('ghost.txt', 'x.txt')


def test_move_file_can_rename_directories(world: tuple[Path, Path]) -> None:
    root, _ = world
    _tool(root).move_file('docs', 'documents')
    assert (root / 'documents' / 'a.md').exists()
    assert not (root / 'docs').exists()


def test_delete_file_and_remove_directory_guards(world: tuple[Path, Path]) -> None:
    root, _ = world
    tool = _tool(root)
    assert tool.delete_file('notes.txt') == {'path': 'notes.txt', 'deleted': True}
    assert not (root / 'notes.txt').exists()
    with pytest.raises(FileNotFoundError):
        tool.delete_file('notes.txt')
    with pytest.raises(IsADirectoryError):
        tool.delete_file('docs')
    with pytest.raises(ValueError, match='Refusing to delete the connector root'):
        tool.delete_file('')
    with pytest.raises(ValueError, match='Refusing to remove the connector root'):
        tool.remove_directory('', recursive=True)
    with pytest.raises(NotADirectoryError):
        tool.remove_directory('data.bin')
    with pytest.raises(OSError):  # noqa: PT011 - non-empty directory without recursive
        tool.remove_directory('docs')
    assert (root / 'docs' / 'a.md').exists()
    assert tool.remove_directory('docs', recursive=True) == {'path': 'docs', 'removed': True}
    assert not (root / 'docs').exists()
    tool.make_directory('empty')
    assert tool.remove_directory({'path': 'empty'})['removed'] is True


def test_describe_tolerates_unstatable_entries(
    world: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = world
    real_stat = Path.stat

    def flaky_stat(self: Path, *args: Any, **kwargs: Any) -> os.stat_result:
        # Fail only the metadata stat _describe makes itself (not is_dir's probe).
        frame = inspect.currentframe()
        caller = frame.f_back if frame is not None else None
        if self.name == 'notes.txt' and caller is not None and caller.f_code.co_name == '_describe':
            msg = 'denied'
            raise PermissionError(msg)
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'stat', flaky_stat)
    entry = next(e for e in _tool(root).list_directory() if e['name'] == 'notes.txt')
    assert entry['size'] is None
    assert entry['modified_at'] is None
    assert entry['mime_hint'] == 'text/plain'


def test_search_text_skips_files_that_cannot_be_read(
    world: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = world
    real_read = Path.read_bytes

    def flaky_read(self: Path) -> bytes:
        if self.name == 'notes.txt':
            msg = 'denied'
            raise PermissionError(msg)
        return real_read(self)

    monkeypatch.setattr(Path, 'read_bytes', flaky_read)
    assert [m['path'] for m in _tool(root).search_text('needle')] == ['docs/a.md']

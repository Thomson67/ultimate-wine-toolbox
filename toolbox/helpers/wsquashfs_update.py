#!/usr/bin/env python3
"""Prepare a game update; preserve launch directives and commit safely."""
import argparse
import errno
import fnmatch
import hashlib
import stat
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from attached_operation import cancellation_signals, defer_cancellation
from mergerfs_move import MoveRecoveryRequired, rename_in_branches
from windows_games import ARCHIVES, DIRECTORIES, archive_owners, game_paths, scan, valid_rom_path
from rom_links import binding, check as check_binding, linked_below, wine_tree


def game_name(name):
    for suffix in ('.wsquashfs', '.wine', '.pc'):
        if name.casefold().endswith(suffix):
            name = name[:-len(suffix)]
            break
    name = re.sub(r'(?:\s*\[[^\[\]]*\])+\s*$', '', name)
    return ' '.join(name.split()).casefold()


def update_listing(directory, kind, preferred='', exclude=''):
    """Rank archives by title. Keep collection folders out of movable sources."""
    directory = Path(directory)
    ignored = {'media', 'medias', 'médias', 'image', 'images', 'video', 'videos', 'vidéos',
               'manual', 'manuals', 'music', 'musiques', 'marquee', 'marquees', 'thumbnail',
               'thumbnails', 'screenshot', 'screenshots', 'fanart', 'fanarts', 'boxart',
               'boxarts', 'boxback', 'boxbacks', 'wheel', 'wheels', 'mix', 'mixes',
               'titleshot', 'titleshots', 'cover', 'covers', 'snap', 'snaps',
               'downloaded_images', 'downloaded_videos'}
    folders, archives, collections = [], [], set()
    for parent, children, games in scan(directory, inventory=True):
        if games:
            # Ancestors of games are categories, not game data to move.
            current = parent
            while current != directory and current not in collections:
                collections.add(current)
                current = current.parent
        if parent == directory or games:
            folders.extend(p for p in children if p.name.casefold() not in ignored)
        # Inventory includes offline aliases so a category is never offered as a game.
        games = [p for p in games if not p.is_symlink() or valid_rom_path(p)]
        folders.extend(p for p in games if p.suffix.casefold() in DIRECTORIES)
        archives.extend(p for p in games if p.suffix.casefold() == '.wsquashfs')
    folders = [p for p in folders if p not in collections]
    names = {game_name(p.name) for p in folders}
    candidates = folders if kind == 'sources' else archives
    if kind == 'bases':
        candidates += [p for p in folders if p.suffix.casefold() == '.wine'
                       and (p / 'system.reg').is_file() and (p / 'drive_c').is_dir()
                       and (not p.is_symlink() or wine_tree(p))]
    if exclude:
        excluded = Path(exclude).resolve()
        candidates = [p for p in candidates if p.resolve() != excluded]
    reference_names = {game_name(preferred)} if kind == 'sources' else names
    reference_names.discard('')
    candidate_names = {game_name(entry.name) for entry in candidates}
    # An exact match only suppresses suggestions for that reference game.
    # Unrelated exact matches must not hide other games' update folders.
    fallback_prefixes = set()
    for name in reference_names - candidate_names:
        words = name.split()
        fallback_prefixes.update(tuple(words[:length]) for length in range(1, len(words) + 1))

    def similarity(entry):
        words = game_name(entry.name).split()
        score = 0
        for length in range(1, len(words) + 1):
            if tuple(words[:length]) not in fallback_prefixes:
                break
            score = length
        return score

    def rank(entry):
        name = game_name(entry.name)
        if name and name in reference_names:
            return 0
        if similarity(entry):
            return 1
        return 2

    # Break ties in favour of the selected archive's own category.
    sibling = Path(exclude).parent if exclude and kind == 'sources' else None
    candidates.sort(key=lambda entry: (rank(entry), -similarity(entry) if rank(entry) == 1 else 0,
                                       sibling is not None and entry.parent != sibling,
                                       entry.name.casefold(), str(entry)))
    return [(str(entry), rank(entry) < 2) for entry in candidates]


def ensure_root_alias(prefix):
    root = prefix.resolve(strict=True)
    users = root / 'drive_c/users'
    if not users.resolve().is_relative_to(root):
        raise ValueError('Wine users directory escapes the prefix')
    users.mkdir(parents=True, exist_ok=True)
    steam = users / 'steamuser'
    alias = users / 'root'
    if steam.is_symlink():
        # Older prefixes use the opposite alias. Move the real profile without
        # copying or following its save links, then recreate the canonical alias.
        if (alias.is_symlink() or not alias.is_dir()
                or steam.resolve() != alias.resolve()):
            raise ValueError('steamuser must be an internal real directory or a link to the root profile')
        original = os.readlink(steam)
        steam.unlink()
        try:
            alias.rename(steam)
        except OSError:
            steam.symlink_to(original, target_is_directory=True)
            raise
        alias.symlink_to('steamuser', target_is_directory=True)
        return
    if steam.exists() and not steam.is_dir():
        raise ValueError('steamuser must be an internal real directory')
    if alias.is_symlink() and alias.resolve() == steam.resolve():
        steam.mkdir(exist_ok=True)
        return
    if not steam.exists() and alias.is_dir() and not alias.is_symlink():
        alias.rename(steam)  # No copy is needed if only root exists.
    else:
        steam.mkdir(exist_ok=True)
        if alias.is_symlink() or alias.is_file():
            alias.unlink()
        elif alias.exists():
            shutil.rmtree(alias)  # Do not follow save links inside the old profile.
    alias.symlink_to('steamuser', target_is_directory=True)


def signature(path):
    st = path.stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def load_manifest(manifest):
    data = json.loads(manifest.read_text())
    if data.get('prefix_binding') and not data.get('committed'):
        check_binding(data['prefix_binding'], data['prefix'])
    return data


def save_json(path, data):
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def directives(prefix):
    path = prefix / 'autorun.cmd'
    if path.is_symlink():
        raise ValueError('autorun.cmd must be an internal regular file')
    text = path.read_text(encoding='utf-8', errors='surrogateescape') if path.exists() else ''
    values = {}
    for line in text.splitlines():
        if '=' in line and not line.lstrip().startswith(('#', ';')):
            key, value = line.split('=', 1)
            values[key.strip().upper()] = value.strip()
    return text, values


def relative_path(value):
    value = value.strip().strip('"').replace('\\', '/').rstrip('/') or '.'
    path = Path(value)
    if path.is_absolute() or '..' in path.parts or any(c in value for c in '\t\n\r'):
        raise ValueError('save path must stay inside the prefix')
    return path


def validate_source(source, prefix, replaceable_links=()):
    source = source.resolve(strict=True)
    prefix = prefix.resolve(strict=True)
    if not source.is_dir() or source == Path('/'):
        raise ValueError('choose a game-content directory')
    if source.is_relative_to(prefix) or prefix.is_relative_to(source):
        raise ValueError('source and working prefix must not overlap')
    if (source / 'drive_c').is_dir() and (source / 'system.reg').exists():
        raise ValueError('choose drive_c/game rather than a full Wine prefix')
    if not any(source.iterdir()):
        raise ValueError('the replacement directory is empty')
    for root, dirs, files in os.walk(source, followlinks=False):
        if any(name.casefold().endswith(DIRECTORIES) for name in dirs):
            raise ValueError(f'game-content directory contains a game folder: {root}')
        if any(name.casefold().endswith(ARCHIVES) for name in files):
            raise ValueError(f'game-content directory contains a game archive: {root}')
        for name in dirs + files:
            path = Path(root) / name
            if (path.is_symlink() and path.relative_to(source).as_posix() not in replaceable_links
                    and (Path(os.readlink(path)).is_absolute() or not path.resolve().is_relative_to(source))):
                raise ValueError(f'game-content link escapes the source: {path}')
    return source


def source_save_links(prefix, source, save_root):
    """Offer only source symlinks at save locations already known by the prefix.

    Do not follow source links or read/copy their targets, including stale test saves.
    All other external links still fail validation before any move takes place.
    """
    prefix = prefix.resolve(strict=True)
    source = source.resolve(strict=True)
    game = game_directory(prefix)
    result = []
    for link in save_links(prefix, save_root):
        location = prefix / link['path']
        if not location.is_relative_to(game) or location == game:
            continue
        relative = location.relative_to(game)
        candidate = source / relative
        if (candidate.parent.resolve().is_relative_to(source) and candidate.is_symlink()):
            result.append(dict(path=relative.as_posix(), original=os.readlink(candidate),
                               target=link['original']))
    validate_source(source, prefix, {link['path'] for link in result})
    return result


def launch_executable(prefix):
    """Resolve the existing CMD without evaluating shell/batch commands."""
    _, values = directives(prefix)
    cmd = values.get('CMD', '').strip()
    match = re.match(r'^"([^"\n]+)"', cmd)
    if match:
        executable = match.group(1)
    else:
        match = re.match(r'^(.+?\.(?:exe|bat|cmd))(?:\s|$)', cmd, re.I)
        if not match:
            return ''
        executable = match.group(1)
    directory_value = values.get('DIR', '.').strip().strip('"').replace('\\', '/')
    directory = Path('drive_c') / directory_value[3:] if directory_value.lower().startswith('c:/') else relative_path(directory_value)
    executable = executable.replace('\\', '/')
    if executable.lower().startswith('c:/'):
        path = Path('drive_c') / executable[3:]
    else:
        path = directory / relative_path(executable)
    absolute = prefix / path
    if absolute.is_file() and absolute.resolve().is_relative_to(prefix.resolve()) and absolute.name.casefold() != 'autorun.cmd':
        return path.as_posix()
    return ''


def validate_executable_selection(prefix, selection):
    prefix = prefix.absolute()
    if not selection.is_absolute():
        raise ValueError('select a file inside the working prefix')
    relative = selection.relative_to(prefix)
    executable = relative.as_posix()
    if (selection.suffix.casefold() not in ('.exe', '.bat', '.cmd')
            or selection.name.casefold() == 'autorun.cmd'
            or '"' in executable
            or relative_path(executable) != relative
            or not selection.is_file()
            or not selection.resolve().is_relative_to(prefix.resolve())):
        raise ValueError('select an executable or launch script inside the working prefix')
    return executable


def game_directory(prefix):
    """Keep the archive's existing layout rather than forcing drive_c/game."""
    _, values = directives(prefix)
    value = values.get('DIR', '').strip().strip('"').replace('\\', '/')
    directory = Path('drive_c') / value[3:] if value.lower().startswith('c:/') else relative_path(value)
    if directory.parts and directory.parts[0] == 'drive_c' and len(directory.parts) > 1:
        if directory.parts[1].casefold() not in ('windows', 'users', 'programdata', 'program files', 'program files (x86)'):
            candidate = prefix / Path(*directory.parts[:2])
            if candidate.is_dir() and not candidate.is_symlink():
                return candidate
    candidate = prefix / 'drive_c/game'
    if candidate.is_dir() and not candidate.is_symlink():
        return candidate
    raise ValueError('cannot identify a dedicated game directory from autorun.cmd')


def unfinished_preparations(directory):
    """Check all working prefixes in one process, including nested updates."""
    for prefix in game_paths(directory):
        if prefix.suffix.casefold() != '.wine':
            continue
        embedded = prefix / '.uwt-update-embedded-save'
        if embedded.exists() or embedded.is_symlink():
            yield embedded
        try:
            game = game_directory(prefix)
        except (OSError, ValueError):
            continue
        backup = game.with_name(game.name + '.bak')
        if backup.exists() or backup.is_symlink():
            yield backup


def save_links(prefix, save_root):
    result = []
    base = save_root.resolve()
    for root, dirs, files in os.walk(prefix, followlinks=False):
        # dosdevices maps Windows drives, not an individual game's save rules.
        dirs[:] = [name for name in dirs if not (Path(root) == prefix and name == 'dosdevices')]
        for name in dirs + files:
            path = Path(root) / name
            if not path.is_symlink():
                continue
            target = path.resolve()
            if target.is_relative_to(base):
                result.append(dict(path=path.relative_to(prefix).as_posix(), target=str(target),
                                   original=os.readlink(path), directory=not target.is_file()))
    return result


def reject_temporary_save_links(links, prefix, save_root, test_save=None):
    """Fail before mutation rather than guess which save copy should win."""
    base = Path(save_root).resolve()
    temporary = Path(test_save).absolute() if test_save is not None else None
    invalid = []
    for link in links:
        path = Path(prefix) / link['path']
        original = Path(link['original'])
        lexical = Path(os.path.abspath(original if original.is_absolute() else path.parent / original))
        for target in (lexical, Path(link['target'])):
            under_test = temporary is not None and target.is_relative_to(temporary)
            reserved = target.is_relative_to(base) and any(
                part.startswith('.uwt-test-') or part in ('.legacy-shared', '.legacy-publish')
                for part in target.relative_to(base).parts)
            if under_test or reserved:
                invalid.append(f"{link['path']} -> {link['original']}")
                break
    if invalid:
        raise ValueError('Temporary save links cannot be retained or published. '
                         'Compare the save copies and repair these links to their permanent '
                         'destinations before retrying; no save data was deleted:\n' + '\n'.join(invalid))


def validate_archive_save_links(manifest):
    data = load_manifest(manifest)
    prefix = Path(data['prefix'])
    links = []
    for root, dirs, files in os.walk(prefix, followlinks=False):
        for name in dirs + files:
            path = Path(root) / name
            if path.is_symlink():
                links.append(dict(path=path.relative_to(prefix).as_posix(),
                                  original=os.readlink(path), target=str(path.resolve())))
    reject_temporary_save_links(links, prefix, data['save_root'],
                                None if data.get('preserve_save_links') else data['test_save'])
    if data.get('preserve_save_links'):
        for link in data['save_links']:
            path = prefix / relative_path(link['path'])
            if (not path.parent.resolve().is_relative_to(prefix.resolve())
                    or not path.is_symlink() or os.readlink(path) != link['original']):
                raise ValueError(f"original save link is missing or changed: {link['path']}")


def custom_links(data):
    savedir = relative_path(data['savedir']) if data.get('savedir') else None
    if savedir is not None:
        prefix = Path(data['prefix']).resolve()
        profile = prefix / 'drive_c/users/root'
        if profile.is_symlink() and profile.resolve() == prefix / 'drive_c/users/steamuser':
            parts = savedir.parts
            if parts[:3] == ('drive_c', 'users', 'root'):
                savedir = Path('drive_c/users/steamuser', *parts[3:])
    patterns = data.get('savefiles', '').split(';')
    result = []
    for link in data.get('save_links', []):
        path = Path(link['path'])
        standard = False
        if savedir is not None and path.is_relative_to(savedir):
            relative = path.relative_to(savedir).as_posix()
            standard = (not data.get('savefiles') or any(fnmatch.fnmatchcase(relative, pattern) for pattern in patterns))
        if not standard:
            result.append(link)
    return result


def restore_legacy(prefix, manifest, restore_links=True, links_override=None):
    data = load_manifest(manifest)
    links = links_override if links_override is not None else (
        custom_links(data) if restore_links == 'custom' else data.get('save_links', []))
    if restore_links:
        reject_temporary_save_links(links, prefix, data['save_root'],
                                    None if data.get('preserve_save_links') else data['test_save'])
    for link in links if restore_links else []:
        path = prefix / link['path']
        if not path.parent.resolve().is_relative_to(prefix.resolve()):
            raise ValueError('save link parent escapes the working prefix')
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            if os.readlink(path) == link['original']:
                continue
            with tempfile.TemporaryDirectory(prefix='.uwt-save-link-', dir=path.parent) as tmp:
                replacement = Path(tmp) / 'link'
                replacement.symlink_to(link['original'])
                os.replace(replacement, path)
            continue
        elif path.is_dir():
            path.rmdir()  # Only remove an empty placeholder, never game data.
        elif path.exists():
            raise ValueError(f'save link was replaced by game data: {path}')
        path.symlink_to(link['original'], target_is_directory=link['directory'])
    for name in data.get('test_scripts', []):
        path = prefix / name
        if path.is_file() and not path.is_symlink():
            text = path.read_text(encoding='utf-8', errors='surrogateescape')
            for original, replacement in data['script_replacements']:
                text = text.replace(replacement, original)
            path.write_text(text, encoding='utf-8', errors='surrogateescape')


def stage_legacy(manifest):
    """Merge only save locations used by this test, never copy the whole root."""
    data = load_manifest(manifest)
    if data.get('preserve_save_links'):
        return
    reject_temporary_save_links(data.get('save_links', []), data['prefix'],
                                data['save_root'], data['test_save'])
    shared = Path(data['test_save']) / '.legacy-shared'
    base = Path(data['save_root'])
    stage = Path(data['test_save']) / '.legacy-publish'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir()
    entries = []
    for child in sorted(shared.iterdir()) if shared.exists() else []:
        target = base / child.name
        prepared = stage / child.name
        if target.is_symlink():
            raise ValueError('external save destination must not be a symlink')
        if child.is_dir():
            if target.exists():
                shutil.copytree(target, prepared, symlinks=False)
            shutil.copytree(child, prepared, symlinks=False, dirs_exist_ok=True)
        elif child.is_file():
            shutil.copy2(child, prepared)
        else:
            raise ValueError('unsupported external save entry')
        entries.append(dict(target=str(target), prepared=str(prepared)))
    data['legacy_publish'] = entries
    save_json(manifest, data)


def cleanup_runtime_bottles(root, archive_name, *, windows_root=None, folder=None):
    """Remove every cached Wine overlay for one WSquashFS without following symlinks."""
    if (not archive_name or Path(archive_name).name != archive_name or
            "/" in archive_name or "\\" in archive_name or
            not archive_name.casefold().endswith(".wsquashfs")):
        raise ValueError("expected a WSquashFS filename, not a path")
    if windows_root is not None:
        owners = archive_owners(windows_root, archive_name)
        if not owners or len(owners) != 1 or owners[0].parent != folder or owners[0].is_symlink():
            print(f'Keeping Wine bottles for {archive_name}: no unique local owner', file=sys.stderr)
            return None
    root = Path(root)
    if root.is_symlink():
        raise ValueError("Wine bottle root must not be a symlink")
    if not root.exists():
        return []
    if not root.is_dir():
        raise ValueError("Wine bottle root is not a directory")
    root = root.resolve()
    target_name = (archive_name + ".wine").casefold()
    removed = []
    for current, directories, _ in os.walk(root, topdown=True, followlinks=False):
        for name in list(directories):
            candidate = Path(current) / name
            if name.casefold() != target_name:
                if candidate.is_symlink() or name.casefold().endswith(".wine"):
                    directories.remove(name)
                continue
            if candidate.is_symlink():
                candidate.unlink()
            elif candidate.is_dir():
                if not candidate.parent.resolve().is_relative_to(root):
                    raise ValueError("Wine bottle path escapes the configured root")
                shutil.rmtree(candidate)
            else:
                continue
            removed.append(str(candidate))
            directories.remove(name)
    return removed


def cleanup_test_saves(manifest):
    data = load_manifest(manifest)
    if not data.get('committed'):
        raise ValueError('test saves must be retained until the update is committed')
    if data.get('preserve_save_links'):
        return
    base = Path(data['save_root']).resolve()
    test = Path(data['test_save'])
    expected = '.uwt-test-' + manifest.stem if data.get('same_rom_name') else Path(data['prefix']).stem
    if test.parent.resolve() != base or test.name != expected or test.is_symlink():
        raise ValueError('invalid test-save cleanup location')
    if test.resolve() == Path(data['original_save']).resolve():
        raise ValueError('cannot remove original saves')
    if test.exists():
        shutil.rmtree(test)


def prepare(prefix, source, archive, save_root, manifest, reuse_prefix=False,
            replace_source_save_links=False, windows_root=None):
    copy_source = (linked_below(windows_root, source) if windows_root else
                   source.resolve(strict=True) != source.absolute())
    new_archive = reuse_prefix and not archive.exists() and not archive.is_symlink()
    if not new_archive and not archive.is_file():
        raise ValueError('archive must be a regular file')
    if not prefix.is_dir() or (prefix.is_symlink() and (not reuse_prefix or not wine_tree(prefix))):
        raise ValueError('working prefix must be a real directory or a validated Wine link')
    archive_ref = binding(archive) if not new_archive else None
    prefix_ref = binding(prefix)
    source_ref = binding(source)
    root = prefix.resolve()
    if archive.resolve().is_relative_to(root):
        raise ValueError('archive destination inside the working prefix')
    if reuse_prefix and (prefix.suffix.casefold() != '.wine' or not (root / 'system.reg').is_file()
                         or not (root / 'drive_c').is_dir() or (root / 'drive_c').is_symlink()):
        raise ValueError('reusing a prefix requires a .wine directory with system.reg and drive_c')
    # A physical root profile may have save links of its own. Normalizing it
    # could move those links or discard them when steamuser already exists.
    root_profile = Path('drive_c/users/root')
    if not any(Path(link['path']).is_relative_to(root_profile)
               for link in save_links(root, save_root)):
        ensure_root_alias(root)
    game = game_directory(root)
    if (root / 'drive_c').is_symlink() or not game.is_dir() or game.is_symlink():
        raise ValueError('archive must contain an internal game directory')
    replacements = source_save_links(root, source, save_root) if replace_source_save_links else []
    source = validate_source(source, root, {link['path'] for link in replacements})
    text, values = directives(root)
    links = save_links(root, save_root)
    reject_temporary_save_links(links, root, save_root)
    savedir = relative_path(values.get('SAVEDIR', '')) if values.get('SAVEDIR') else None
    if savedir is not None and savedir != Path('.') and not (root / savedir).parent.resolve().is_relative_to(root):
        raise ValueError('save-directory parent escapes the prefix')
    original_save = save_root / archive.stem
    same_rom_name = prefix.stem == archive.stem
    test_save = save_root / ('.uwt-test-' + manifest.stem) if same_rom_name else save_root / prefix.stem
    if original_save.is_symlink() or (original_save.exists() and not original_save.is_dir()):
        raise ValueError('original save directory must be a real directory')
    if savedir is not None and not links:
        location = root / savedir
        if (location.is_symlink()
                and not location.resolve().is_relative_to(original_save.resolve())
                and not (values.get('SAVEFILES') and location.resolve().is_relative_to(root))):
            raise ValueError('existing save link does not point to this game save directory')
    old_game = game.with_name(game.name + '.bak')
    embedded = root / '.uwt-update-embedded-save'
    leftovers = [p for p in (old_game, embedded) if p.exists() or p.is_symlink()]
    if leftovers:
        paths = ', '.join(str(p) for p in leftovers)
        raise ValueError('unfinished preparation artifacts already present: ' + paths)
    if source.stat().st_dev != game.parent.stat().st_dev:
        raise ValueError('game source and prefix must be on the same filesystem for a move without copying')
    game_relative = game.relative_to(root)
    for link in links:
        relative = Path(link['path'])
        if not relative.is_relative_to(game_relative):
            continue
        replacement = source / relative.relative_to(game_relative)
        if not replacement.parent.resolve().is_relative_to(source):
            raise ValueError(f'replacement game redirects the save-link parent: {replacement}')
        if replacement.is_symlink() or not replacement.exists():
            continue
        if not replacement.is_dir() or any(replacement.iterdir()):
            raise ValueError(f'replacement contains data at old save-link location: {replacement}')
    existing_launch = launch_executable(root)
    data = {'archive': str(archive), 'archive_signature': None if new_archive else signature(archive),
            'reuse_prefix': reuse_prefix, 'replaced_source_save_links': replacements,
            'archive_binding': archive_ref, 'prefix_binding': prefix_ref,
            'copy_source': copy_source,
            'prefix': str(prefix), 'source': str(source), 'game_dir': game.relative_to(root).as_posix(), 'game_backup': str(old_game),
            'original_save': str(original_save), 'test_save': str(test_save),
            'autorun': text, 'savedir': values.get('SAVEDIR', ''),
            'savefiles': values.get('SAVEFILES', ''), 'save_root': str(save_root),
            'save_links': links, 'test_scripts': [], 'same_rom_name': same_rom_name,
            'preserve_save_links': True, 'managed_saves': bool(links or savedir)}
    save_json(manifest, data)
    targets = {original_save.resolve()}
    base = save_root.resolve()
    for link in links:
        target = Path(link['target'])
        if target != base:
            targets.add(base / target.relative_to(base).parts[0])
    for target in sorted(targets):
        copy_save_backup(manifest, target)
    data = load_manifest(manifest)
    if savedir is not None and savedir != Path('.'):
        location = root / savedir
        if location.is_relative_to(game) and location != game and location.is_dir() and not location.is_symlink():
            shutil.copytree(location, embedded, symlinks=True)
    check_binding(prefix_ref, prefix)
    check_binding(source_ref)
    if archive_ref:
        check_binding(archive_ref, archive)
    with defer_cancellation():
        game.rename(old_game)
        try:
            try:
                if copy_source:
                    # Build beside the final directory. Never consume a linked
                    # update source or traverse any of its internal links.
                    with tempfile.TemporaryDirectory(dir=game.parent, prefix='.uwt-copy-') as work:
                        copied = Path(work) / 'game'
                        shutil.copytree(source, copied, symlinks=True)
                        copied.rename(game)
                else:
                    source.rename(game)
            except OSError as exc:
                if copy_source or exc.errno != errno.EXDEV:
                    raise
                print('Direct rename returned EXDEV; checking mergerfs physical branches (no copy).', flush=True)
                def record_moves(plan):
                    data['physical_moves'] = plan
                    save_json(manifest, data)
                try:
                    rename_in_branches(source, game, record_moves)
                except (OSError, ValueError) as physical_error:
                    raise OSError(errno.EXDEV, f'Cannot move without copying: {physical_error}') from exc
        except MoveRecoveryRequired:
            raise  # Partial new game must not be mixed with the old .bak.
        except Exception:
            old_game.rename(game)
            raise
        if links:
            restore_legacy(root, manifest)
    # Original start.bat scripts take precedence, even if the new game supplies
    # another start.bat. Keep each one at its original relative location.
    launchers = []
    for directory, _, files in os.walk(old_game, followlinks=False):
        for filename in files:
            old_path = Path(directory) / filename
            if filename.casefold() == 'start.bat' and not old_path.is_symlink():
                launchers.append(old_path.relative_to(old_game))
    if existing_launch:
        launch = root / existing_launch
        if launch.suffix.casefold() in ('.bat', '.cmd') and launch.is_relative_to(game):
            relative = launch.relative_to(game)
            if relative not in launchers:
                launchers.append(relative)
    for relative in launchers:
        old_path = old_game / relative
        if not old_path.is_file() or old_path.is_symlink():
            continue
        replacement = game / relative
        if not replacement.parent.resolve().is_relative_to(game.resolve()) or replacement.is_symlink():
            raise ValueError('replacement redirects an original batch launcher')
        replacement.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(old_path, replacement)
    if embedded.exists():
        location = root / savedir
        if location.is_symlink() or not location.parent.resolve().is_relative_to(root):
            raise ValueError('replacement game redirects the savedir outside the prefix')
        def skip_restored_links(directory, names):
            target_dir = location / Path(directory).relative_to(embedded)
            return [name for name in names
                    if (Path(directory) / name).is_symlink() and (target_dir / name).is_symlink()
                    and os.readlink(Path(directory) / name) == os.readlink(target_dir / name)]
        shutil.copytree(embedded, location, symlinks=True, dirs_exist_ok=True,
                        ignore=skip_restored_links)
    if embedded.exists():
        shutil.rmtree(embedded)
    prepare_live_save_rules(manifest)
    restore_live_save_rules(manifest, load_manifest(manifest))


def recover_original_saves(manifest):
    """Restore journaled permanent paths and retain interrupted test copies."""
    data = load_manifest(manifest)
    root = Path(data['prefix'])
    base = Path(data['save_root']).resolve(strict=True)
    original = Path(data['original_save'])
    test = Path(data['test_save'])
    expected = '.uwt-test-' + manifest.stem if data.get('same_rom_name') else root.stem
    if (data.get('committed') or (root.is_symlink() and not data.get('prefix_binding')) or not root.is_dir()
            or original.parent.resolve() != base or original.name != Path(data['archive']).stem
            or original.is_symlink()
            or test.parent.resolve() != base or test.name != expected or test.is_symlink()
            or test.resolve() == original.resolve()):
        raise ValueError('invalid interrupted update; automatic link recovery refused')
    root = root.resolve()
    desired = list(data.get('save_links', []))
    native_records = list(data.get('native_test_links', []))

    def identity(path):
        return path.parent.resolve() / path.name

    known = {identity(root / link['path']) for link in desired}
    if data.get('savedir'):
        location = root / relative_path(data['savedir'])
        if data.get('savefiles'):
            paths = []
            for pattern in data['savefiles'].split(';'):
                if pattern.strip():
                    paths.extend(location.glob(str(relative_path(pattern))))
        else:
            paths = [location]
        for path in paths:
            if (path.is_symlink() and path.resolve().is_relative_to(test)
                    and identity(path) not in known):
                target = original / path.relative_to(location) if data.get('savefiles') else original
                desired.append(dict(path=path.relative_to(root).as_posix(), original=str(target),
                                    target=str(target.resolve()), directory=not data.get('savefiles')))
                known.add(identity(path))
                record = dict(path=path.relative_to(root).as_posix(), target=str(target),
                              directory=not data.get('savefiles'))
                if not any(item['path'] == record['path'] for item in native_records):
                    native_records.append(record)
    reject_temporary_save_links(desired, root, base, test)
    for link in save_links(root, base):
        target = Path(link['target'])
        temporary = target.is_relative_to(test) or any(
            part.startswith('.uwt-test-') or part in ('.legacy-shared', '.legacy-publish')
            for part in target.relative_to(base).parts)
        if temporary and identity(root / link['path']) not in known:
            raise ValueError(f"no original destination recorded for {link['path']}; keep all copies")
    for link in desired:
        path = root / relative_path(link['path'])
        if not path.parent.resolve().is_relative_to(root):
            raise ValueError('original save-link parent escapes the prefix')
        if path.exists() and not path.is_symlink() and (
                not path.is_dir() or any(path.iterdir())):
            raise ValueError(f'save location contains local data; automatic recovery refused: {path}')
    data.update(preserve_save_links=True, managed_saves=bool(desired or data.get('savedir')),
                native_test_links=native_records, legacy_publish=[], recovered_test_save=str(test))
    save_json(manifest, data)
    targets = {original.resolve()}
    for link in desired:
        target = Path(link['target'])
        if target != base:
            targets.add(base / target.relative_to(base).parts[0])
    for target in sorted(targets):
        copy_save_backup(manifest, target)
    restore_legacy(root, manifest, links_override=desired)
    rewrite_save_rules(root, data.get('savedir', ''), data.get('savefiles', ''))
    prepare_live_save_rules(manifest)
    restore_live_save_rules(manifest, load_manifest(manifest))
    validate_archive_save_links(manifest)
    print(f'Original save destinations restored. Interrupted test copy retained at {test}', flush=True)


def prepare_live_save_rules(manifest):
    # Use permanent targets for native save rules during a linked-prefix test.
    from v41_savedir import check_tree, seed

    data = load_manifest(manifest)
    if data.get('committed') or not data.get('savedir'):
        return
    root = Path(data['prefix']).resolve()
    base = Path(data['save_root']).resolve()
    destination = base / Path(data['original_save']).name
    location = root / relative_path(data['savedir'])
    if destination.is_symlink() or (location != root and not location.parent.resolve().is_relative_to(root)):
        raise ValueError('invalid live save destination')
    keep_rule = False
    native_link = location.is_symlink() and not (
        data.get('savefiles') and location.resolve().is_relative_to(root))
    runtime_destination = base / Path(data['prefix']).stem
    if native_link:
        keep_rule = not data.get('savefiles') and location.resolve() == runtime_destination.resolve()
    else:
        location = location.resolve()
        if data.get('savefiles'):
            paths = set()
            for pattern in data['savefiles'].split(';'):
                if not pattern.strip():
                    continue
                relative = relative_path(pattern)
                if any(char in pattern for char in '*?['):
                    paths.update(path.relative_to(location) for path in location.glob(str(relative)))
                    paths.update(path.relative_to(destination) for path in destination.glob(str(relative)))
                else:
                    paths.add(relative)
            pairs = [(location / path, destination / path) for path in sorted(paths)]
        else:
            if location == root or (root / data['game_dir']).resolve().is_relative_to(location):
                raise ValueError('SAVEDIR cannot redirect the whole prefix or game')
            # Native SAVEDIR would otherwise replace this directory and all the
            # existing save links below it. Keep its mixed layout instead.
            if any((root / link['path']).is_relative_to(location) for link in data['save_links']):
                pairs = []
            else:
                pairs = [(location, destination)]
                keep_rule = destination.resolve() == runtime_destination.resolve()
        for source, target in pairs:
            if not source.parent.resolve().is_relative_to(root):
                raise ValueError('save file parent escapes the working prefix')
            if source.is_symlink():
                continue
            if target.is_symlink() or not target.resolve().is_relative_to(base):
                raise ValueError('live save target escapes the save root')
            if data.get('savefiles') and any(path.exists() and not path.is_file() for path in (source, target)):
                raise ValueError(f'SAVEFILES requires a regular file: {source}')
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.exists():
                # Validate before copying or replacing anything at this location.
                check_tree(source, target, base)
                seed(source, target, base)
            elif not data.get('savefiles'):
                target.mkdir(parents=True, exist_ok=True)
            source.parent.mkdir(parents=True, exist_ok=True)
            records = data.setdefault('native_test_links', [])
            relative = source.relative_to(root).as_posix()
            if not any(record['path'] == relative for record in records):
                records.append(dict(path=relative, target=str(target),
                                    directory=not data.get('savefiles')))
                save_json(manifest, data)
            with tempfile.TemporaryDirectory(prefix='.uwt-save-link-', dir=source.parent) as tmp:
                replacement = Path(tmp) / 'link'
                replacement.symlink_to(target, target_is_directory=not data.get('savefiles'))
                with defer_cancellation():
                    previous = Path(tmp) / 'previous'
                    if source.is_dir():
                        source.rename(previous)
                    try:
                        os.replace(replacement, source)
                    except OSError:
                        if previous.exists():
                            previous.rename(source)
                        raise
    # Batocera rewrites SAVEFILES links and replaces a real SAVEDIR directory.
    # Suppress only rules that would change the links during the test launch.
    if not keep_rule:
        suspend_live_save_rules(manifest, data)


def suspend_live_save_rules(manifest, data):
    root = Path(data['prefix'])
    directives(root)  # Reject an autorun.cmd symlink before reading it.
    if not (root / 'autorun.cmd').exists():
        return
    text = (root / 'autorun.cmd').read_bytes().decode('utf-8', errors='surrogateescape')
    rules = []
    lines = []
    for index, line in enumerate(text.splitlines(keepends=True)):
        if line.split('=', 1)[0].strip().upper() in ('SAVEDIR', 'SAVEFILES'):
            rules.append([index, line])
        else:
            lines.append(line)
    if rules:
        with defer_cancellation():
            data['live_rules_suspended'] = rules
            save_json(manifest, data)
            write_save_config(root, ''.join(lines))


def detach_generated_native_saves(manifest):
    """Restore portable native paths while retaining all original save links."""
    data = load_manifest(manifest)
    if not data.get('preserve_save_links'):
        return
    root = Path(data['prefix']).resolve()
    original = {(root / link['path']).parent.resolve() / Path(link['path']).name
                for link in data['save_links']}
    for record in data.get('native_test_links', []):
        path = root / relative_path(record['path'])
        identity = path.parent.resolve() / path.name
        if identity in original or not path.is_symlink():
            continue
        if not path.parent.resolve().is_relative_to(root) or os.readlink(path) != record['target']:
            raise ValueError(f'native save link changed; keep it for inspection: {path}')
        with tempfile.TemporaryDirectory(prefix='.uwt-native-archive-', dir=path.parent) as tmp:
            replacement = Path(tmp) / 'save'
            if record['directory']:
                replacement.mkdir()
                with defer_cancellation():
                    path.unlink()
                    try:
                        replacement.rename(path)
                    except OSError:
                        path.symlink_to(record['target'], target_is_directory=True)
                        raise
            else:
                shutil.copy2(path, replacement)
                os.replace(replacement, path)


def restore_live_save_rules(manifest, data):
    rules = data.get('live_rules_suspended', [])
    if not rules:
        return
    root = Path(data['prefix'])
    _, current = directives(root)
    text = (root / 'autorun.cmd').read_bytes().decode('utf-8', errors='surrogateescape')
    lines = text.splitlines(keepends=True)
    missing = [(index, rule) for index, rule in rules
               if rule.split('=', 1)[0].strip().upper() not in current]
    for index, rule in missing:
        position = min(index, len(lines))
        if position and not lines[position - 1].endswith(('\n', '\r')):
            lines[position - 1] += '\n'
        if position < len(lines) and not rule.endswith(('\n', '\r')):
            rule += '\n'
        lines.insert(position, rule)
    if missing:
        write_save_config(root, ''.join(lines))
    data.pop('live_rules_suspended')
    save_json(manifest, data)


def existing_save_locations(manifest):
    """Read-only locations; a shared-root link requires choosing a child folder."""
    data = load_manifest(manifest)
    base = Path(data['save_root']).resolve()
    excluded = {base / (Path(data['prefix']).stem + '.validated')}
    if not data.get('preserve_save_links'):
        excluded.add(Path(data['test_save']).resolve())
    candidates = [Path(data['original_save'])]
    for link in data.get('save_links', []):
        target = Path(link['target'])
        if target.resolve() == base:
            candidates.extend(base.iterdir())
        else:
            candidates.append(target if link['directory'] else target.parent)
    locations = set()
    for path in candidates:
        real = path.resolve()
        if (not path.is_symlink() and path.is_dir() and real != base
                and real.is_relative_to(base) and real not in excluded
                and not path.name.startswith('.uwt-')
                and not re.search(r'\.backup-[0-9]{8}-[0-9]{6}-[0-9]{6}$', path.name)):
            locations.add(real)
    return sorted(locations, key=lambda path: str(path).casefold())


def prepare_unmanaged_retest(manifest, data, prepared):
    from v41_savedir import check_tree, seed

    root = Path(data['prefix']).resolve()
    _, rules = directives(root)
    if not rules.get('SAVEDIR'):
        return
    location = root / relative_path(rules['SAVEDIR'])
    if (not location.resolve().is_relative_to(root)
            or (location.is_symlink() and not rules.get('SAVEFILES'))
            or (location.resolve() == root and not rules.get('SAVEFILES'))):
        raise ValueError('new save location must stay inside the working prefix')
    location = location.resolve()
    if prepared is not None:
        base = Path(data['save_root']).resolve()
        if (prepared.is_symlink() or prepared.parent.resolve() != base
                or prepared.name != Path(data['prefix']).stem + '.validated'):
            raise ValueError('invalid prepared save copy')
        if prepared.is_dir():
            if rules.get('SAVEFILES'):
                paths = set()
                for pattern in rules['SAVEFILES'].split(';'):
                    if pattern.strip():
                        pattern_path = relative_path(pattern)
                        paths.update(path.relative_to(prepared)
                                     for path in prepared.glob(str(pattern_path)) if path.is_file())
                pairs = [(prepared / path, location / path) for path in sorted(paths)]
            else:
                pairs = [(prepared, location)]
            # Validate all entries first, then seed only missing local data.
            for source, target in pairs:
                check_tree(source, target, root)
            for source, target in pairs:
                target.parent.mkdir(parents=True, exist_ok=True)
                seed(source, target, root)
    suspend_live_save_rules(manifest, data)


def prepare_retest(manifest, prepared=None):
    """Rebind a prepared prefix to test saves before another game launch."""
    from wsquashfs_builder import safe_save_dir
    data = load_manifest(manifest)
    root = Path(data['prefix']).resolve()
    base = Path(data['save_root']).resolve()
    if data.get('preserve_save_links'):
        if data.get('committed'):
            raise ValueError('cannot relaunch a committed update')
        restore_legacy(root, manifest)
        if data.get('savedir') or data.get('save_links'):
            prepare_live_save_rules(manifest)
        else:
            prepare_unmanaged_retest(manifest, data, prepared)
        return
    test = Path(data['test_save'])
    expected = '.uwt-test-' + manifest.stem if data.get('same_rom_name') else Path(data['prefix']).stem
    if (data.get('committed') or test.is_symlink() or test.parent.resolve() != base
            or test.name != expected or not test.is_dir()):
        raise ValueError('invalid test-save location for relaunch')
    if prepared is not None:
        if (prepared.is_symlink() or prepared.parent.resolve() != base
                or prepared.name != Path(data['prefix']).stem + '.validated'):
            raise ValueError('invalid prepared save copy')
        if prepared.is_dir():
            shutil.copytree(prepared, test, symlinks=False, dirs_exist_ok=True)
    _, rules = directives(root)
    savedir, savefiles = rules.get('SAVEDIR', ''), rules.get('SAVEFILES', '')
    if savedir:
        relative = relative_path(savedir)
        location = root / relative
        if savefiles:
            if not location.resolve().is_relative_to(root):
                raise ValueError('SAVEFILES parent escapes the prefix')
            for pattern in savefiles.split(';'):
                if not pattern.strip(): continue
                relative_path(pattern)
                for entry in location.glob(pattern):
                    if not entry.is_file(): continue
                    target = test / entry.relative_to(location)
                    if entry.resolve() != target.resolve():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(entry, target)
                        entry.unlink()
                        entry.symlink_to(target)
        else:
            safe_save_dir(root, str(relative), save_root=base)
            if location.is_symlink():
                location.unlink()
            else:
                shutil.copytree(location, test, symlinks=False, dirs_exist_ok=True)
                shutil.rmtree(location)
            location.symlink_to(test, target_is_directory=True)
        if data.get('same_rom_name'):
            rewrite_save_rules(root, '', '')
    for link in custom_links(data):
        path = root / relative_path(link['path'])
        target = Path(link['target']).resolve()
        if not target.is_relative_to(base) or not path.parent.resolve().is_relative_to(root):
            raise ValueError('invalid legacy test-save link')
        replacement = base if target == base else test / '.legacy-shared' / target.relative_to(base)
        if target != base and not replacement.exists() and target.exists():
            replacement.parent.mkdir(parents=True, exist_ok=True)
            if target.is_dir(): shutil.copytree(target, replacement, symlinks=False)
            else: shutil.copy2(target, replacement)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink(): path.unlink()
        elif path.is_dir(): path.rmdir()
        elif path.exists():
            raise ValueError('legacy save link contains unexpected data')
        path.symlink_to(replacement, target_is_directory=link['directory'])
    for name in data.get('test_scripts', []):
        path = root / relative_path(name)
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('test script escapes the working prefix')
        if path.is_file():
            text = path.read_text(encoding='utf-8', errors='surrogateescape')
            for original, replacement in data['script_replacements']:
                text = text.replace(original, replacement)
            path.write_text(text, encoding='utf-8', errors='surrogateescape')


def finish_game(manifest):
    data = load_manifest(manifest)
    if data.get('game_backup_removed'):
        return
    root = Path(data['prefix']).resolve()
    game = root / relative_path(data['game_dir'])
    expected = game.with_name(game.name + '.bak')
    backup = Path(data.get('game_backup', expected))
    if backup != expected or not backup.parent.resolve().is_relative_to(root) or backup.is_symlink():
        raise ValueError('invalid old-game backup directory')
    if backup.exists():
        shutil.rmtree(backup)
    data['game_backup_removed'] = True
    save_json(manifest, data)


def rewrite_save_rules(prefix, savedir, savefiles):
    text, _ = directives(prefix)
    lines = [line for line in text.splitlines() if line.split('=', 1)[0].strip().upper() not in ('SAVEDIR', 'SAVEFILES')]
    if savedir: lines.append('SAVEDIR=' + savedir)
    if savefiles: lines.append('SAVEFILES=' + savefiles)
    write_save_config(prefix, '\n'.join(lines) + '\n')


def write_save_config(prefix, text):
    with tempfile.TemporaryDirectory(prefix='.uwt-save-rules-', dir=prefix) as tmp:
        path = Path(tmp) / 'autorun.cmd'
        current = prefix / 'autorun.cmd'
        path.write_text(text, encoding='utf-8', errors='surrogateescape')
        if current.exists():
            shutil.copymode(current, path)
        os.replace(path, current)


def write_autorun(prefix, exe, savedir=None, savefiles=None):
    root = prefix.resolve()
    path = root / relative_path(exe)
    if not path.is_file() or not path.resolve().is_relative_to(root) or path.name.casefold() == 'autorun.cmd':
        raise ValueError('selected executable must be an internal game file')
    if '"' in path.name:
        raise ValueError('executable name contains a quote')
    text, values = directives(root)
    old_cmd = values.get('CMD', '')
    match = re.match(r'^"[^"]*"(.*)$', old_cmd)
    unquoted = re.match(r'^.+?\.(?:exe|bat|cmd)(\s.*)?$', old_cmd, re.I)
    suffix = match.group(1) if match else ((unquoted.group(1) or '') if unquoted else '')
    if suffix and not suffix.startswith(' '):
        suffix = ' ' + suffix
    changes = {'DIR': path.parent.relative_to(root).as_posix(), 'CMD': f'"{path.name}"' + suffix}
    if savedir is not None:
        changes.update(SAVEDIR=savedir, SAVEFILES=savefiles or '')
    # Preserve ENV, arguments, language and every unrelated directive/comment.
    lines = [line for line in text.splitlines()
             if line.split('=', 1)[0].strip().upper() not in changes]
    lines += [f'{key}={value}' for key, value in changes.items() if value]
    tmp = root / 'autorun.cmd.uwt-update'
    tmp.write_text('\n'.join(lines) + '\n', encoding='utf-8', errors='surrogateescape')
    os.replace(tmp, root / 'autorun.cmd')


def detach_saves(prefix, save):
    """Make archive paths portable; do not change the external save copy."""
    save = save.resolve()
    for root, dirs, files in os.walk(prefix, followlinks=False):
        for name in dirs + files:
            path = Path(root) / name
            if not path.is_symlink():
                continue
            target = path.resolve()
            if not target.is_relative_to(save):
                continue
            if target.is_dir():
                path.unlink()
                path.mkdir()
            elif target.is_file():
                tmp = path.with_name(path.name + '.uwt-copy')
                shutil.copy2(target, tmp)
                path.unlink()
                os.replace(tmp, path)
            else:
                raise ValueError(f'unresolved save link: {path}')


def copy_config(conf, source, dest, backup_dir=None, preserve_existing=False):
    if any(c in source + dest for c in '\n\r=#"'):
        raise ValueError('unsupported ROM name in configuration')
    if not conf.exists():
        return '__SYSTEM__'
    lines = conf.read_text(encoding='utf-8', errors='surrogateescape').splitlines(keepends=True)
    old = f'windows["{source}"].'
    new = f'windows["{dest}"].'
    selected = [line.strip()[len(old):] for line in lines if line.lstrip().startswith(old)]
    if preserve_existing and not selected:
        selected = [line.strip()[len(new):] for line in lines if line.lstrip().startswith(new)]
    if backup_dir:
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / ('batocera.conf.update-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        shutil.copy2(conf, backup)
    lines = [line for line in lines if not line.lstrip().startswith(new)]
    if lines and not lines[-1].endswith('\n'):
        lines[-1] += '\n'
    lines += [new + value + '\n' for value in selected]
    tmp = conf.with_name(conf.name + '.uwt-update')
    tmp.write_text(''.join(lines), encoding='utf-8', errors='surrogateescape')
    os.chmod(tmp, conf.stat().st_mode & 0o777)
    os.replace(tmp, conf)
    runners = [value.split('=', 1)[1] for value in selected if value.startswith('wine-runner=')]
    return runners[-1] if runners else '__SYSTEM__'


def backup_tree_signature(path):
    """Identify backup contents without following links or reading save data."""
    rows, pending = [], [Path(path)]
    while pending:
        node = pending.pop()
        info = node.lstat()
        rows.append([str(node.relative_to(path)), info.st_dev, info.st_ino,
                     info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
                     os.readlink(node) if stat.S_ISLNK(info.st_mode) else ''])
        if stat.S_ISDIR(info.st_mode):
            pending.extend(sorted(node.iterdir(), reverse=True))
    return hashlib.sha256(json.dumps(rows, ensure_ascii=True).encode()).hexdigest()


def copy_save_backup(manifest, target):
    data = load_manifest(manifest)
    base = Path(data['save_root']).resolve()
    if (not data.get('preserve_save_links') or data.get('committed')
            or target.parent != base or target.is_symlink()):
        raise ValueError('invalid save backup source')
    backups = data.setdefault('save_backups', [])
    if any(record['target'] == str(target) for record in backups) or not target.exists():
        return
    active = target.stat()
    backup = target.with_name(target.name + '.backup-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    with tempfile.TemporaryDirectory(prefix='.uwt-save-copy-', dir=base) as tmp:
        copy = Path(tmp) / 'save'
        if target.is_dir():
            shutil.copytree(target, copy, symlinks=True)
        elif target.is_file():
            shutil.copy2(target, copy)
        else:
            raise ValueError('unsupported save backup source')
        with defer_cancellation():
            copy.rename(backup)
            backups.append(dict(path=str(backup), target=str(target),
                                target_identity=[active.st_dev, active.st_ino],
                                signature=backup_tree_signature(backup)))
            save_json(manifest, data)
    print(backup, flush=True)


def save_backup_records(data):
    if not data.get('committed'):
        raise ValueError('Save backups must be retained until the update is committed')
    base = Path(data['save_root']).resolve()
    allowed = {str(Path(data['original_save']))}
    allowed.update(change['target'] for change in data.get('legacy_publish', []))
    if data.get('preserve_save_links'):
        allowed.add(str(Path(data['original_save']).resolve()))
        for link in data.get('save_links', []):
            target = Path(link['target'])
            if target != base and target.is_relative_to(base):
                allowed.add(str(base / target.relative_to(base).parts[0]))
        allowed.update(data.get('shared_backup_targets', []))
    found, seen = [], set()
    records = data.get('save_backups', [])
    if not isinstance(records, list):
        raise ValueError('Invalid save-backup records')
    for record in records:
        if (not isinstance(record, dict) or not all(isinstance(record.get(key), str)
                and record[key] for key in ('target', 'path', 'signature'))
                or not isinstance(record.get('target_identity'), list)
                or len(record['target_identity']) != 2):
            raise ValueError('Invalid save-backup record')
        target, backup = Path(record['target']), Path(record['path'])
        if (str(target) not in allowed or target.parent.resolve() != base
                or backup.parent.resolve() != base or target == backup
                or not re.fullmatch(re.escape(target.name)+r'\.backup-[0-9]{8}-[0-9]{6}-[0-9]{6}', backup.name)
                or str(backup) in seen or backup.is_symlink()):
            raise ValueError('Invalid save-backup cleanup path')
        seen.add(str(backup))
        if not backup.exists():
            continue  # Already removed; never search for other backup names.
        if target.is_symlink() or not target.exists():
            raise ValueError('Active saves are missing or redirected; keep the backup')
        current = target.stat()
        if [current.st_dev, current.st_ino] != record['target_identity']:
            raise ValueError('Active save destination changed; keep the backup')
        if backup_tree_signature(backup) != record['signature']:
            raise ValueError('Save backup changed; automatic cleanup refused')
        found.append(backup)
    return found


def manage_save_backups(manifest, remove=False, keep=False):
    data = load_manifest(manifest)
    if keep:
        if not data.get('committed'):
            raise ValueError('Save backups must be retained until the update is committed')
        data['save_backup_choice'] = 'keep'
        save_json(manifest, data)
        return []  # Keeping copies must remain possible even if they were edited.
    backups = save_backup_records(data)  # Validate every entry before deletion.
    if remove:
        for path in backups:
            if path.is_dir(): shutil.rmtree(path)
            else: path.unlink()
        data['save_backup_choice'] = 'deleted'
        save_json(manifest, data)
    return backups


def commit(manifest, staged, prepared_save=None, keep_archive_backup=True):
    data = load_manifest(manifest)
    archive = Path(data['archive'])
    new_archive = data.get('reuse_prefix') and data.get('archive_signature') is None
    if new_archive:
        if archive.exists() or archive.is_symlink():
            raise ValueError('new archive destination appeared since preparation; creation refused')
    archive_missing = not archive.exists() and not archive.is_symlink()
    create_archive = new_archive or archive_missing
    logical = archive
    ref = data.get('archive_binding')
    if ref and archive_missing and ref['parent'] != signature(logical.parent)[:2]:
        raise ValueError('original archive folder changed since preparation')
    if ref and (ref['link'] or not archive_missing):
        try:
            physical = check_binding(ref, logical)
            if ref['link']:
                archive = physical
        except (OSError, ValueError, RuntimeError) as exc:
            raise ValueError('original archive changed since preparation; replacement refused') from exc
    if not create_archive and (archive.is_symlink() or signature(archive) != data['archive_signature']):
        raise ValueError('original archive changed since preparation; replacement refused')
    if staged.is_symlink() or not staged.is_file() or staged.parent.resolve() != archive.parent.resolve() or staged.resolve() == archive.resolve():
        raise ValueError('validated replacement must be a distinct adjacent file')
    backup = None
    if archive_missing and not new_archive:
        print('update_original_archive_missing=1; publishing the validated replacement without an archive backup',
              file=sys.stderr, flush=True)
    if keep_archive_backup and not create_archive:
        backup = archive.with_name(archive.stem + '.backup-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + archive.suffix)
        print(f'update_phase=backup time={datetime.now().isoformat(timespec="seconds")}', file=sys.stderr, flush=True)
        try:
            os.link(archive, backup)
        except OSError:
            print('update_backup_method=full_copy', file=sys.stderr, flush=True)
            try:
                shutil.copy2(archive, backup)
            except BaseException:
                backup.unlink(missing_ok=True)
                raise
    original_save = Path(data['original_save'])
    changes = list(data.get('legacy_publish', []))
    if (data.get('preserve_save_links') and (data.get('save_links') or data.get('savedir'))
            and (changes or prepared_save is not None)):
        raise ValueError('cannot replace live linked saves with a staged copy')
    if prepared_save is not None:
        if prepared_save.is_symlink() or not prepared_save.is_dir() or prepared_save.parent.resolve() != original_save.parent.resolve() or prepared_save == original_save:
            raise ValueError('prepared saves must be a distinct adjacent directory')
        changes.append(dict(target=str(original_save), prepared=str(prepared_save)))
    swapped = []
    save_backups = list(data.get('save_backups', []))
    save_backup = None
    print(f'update_phase=publication time={datetime.now().isoformat(timespec="seconds")}', file=sys.stderr, flush=True)
    with defer_cancellation():
        try:
            for change in changes:
                target = Path(change['target']); prepared = Path(change['prepared'])
                if target.is_symlink() or prepared.is_symlink() or not prepared.exists():
                    raise ValueError('invalid save transaction path')
                if target.parent.resolve() != Path(data.get('save_root', original_save.parent)).resolve():
                    raise ValueError('save transaction escapes the save root')
                backup_path = None
                if target.exists():
                    backup_path = target.with_name(target.name + '.backup-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
                    target.rename(backup_path)
                swapped.append((target, prepared, backup_path))
                prepared.rename(target)
                save_backup = backup_path or save_backup
                if backup_path is not None:
                    active = target.stat()
                    previous = backup_path.stat()
                    for record in save_backups:
                        if (record['target'] == str(target) and
                                record['target_identity'] == [previous.st_dev, previous.st_ino]):
                            record['target_identity'] = [active.st_dev, active.st_ino]
                    save_backups.append(dict(path=str(backup_path), target=str(target),
                        target_identity=[active.st_dev, active.st_ino],
                        signature=backup_tree_signature(backup_path)))
            if not create_archive and ref:
                check_binding(ref, logical)
                if signature(archive) != data['archive_signature']:
                    raise ValueError('original archive changed during publication')
            if create_archive:
                os.link(staged, archive)  # Atomic no-clobber publication of a new archive.
            else:
                os.replace(staged, archive)
        except Exception:
            for target, prepared, backup_path in reversed(swapped):
                if target.exists():
                    target.rename(prepared)
                if backup_path is not None:
                    backup_path.rename(target)
            raise
        if data.get('prefix_binding'):
            data['cleanup_source'] = json.dumps(data['prefix_binding'])
            data['cleanup_output'] = json.dumps(binding(logical))
        data.update(committed=True, archive_backup=str(backup or ''), save_backup=str(save_backup or ''),
                    save_backups=save_backups)
        save_json(manifest, data)
    if create_archive:
        try:
            staged.unlink()
        except OSError as exc:
            print(f'New archive committed; temporary hardlink retained: {exc}', file=sys.stderr)
    return backup or ''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sp = p.add_subparsers(dest='action', required=True)
    sp.add_parser('unfinished').add_argument('directory', type=Path)
    a = sp.add_parser('listing')
    a.add_argument('directory', type=Path); a.add_argument('kind', choices=('archives', 'sources', 'bases')); a.add_argument('--preferred', default=''); a.add_argument('--exclude', default='')
    a = sp.add_parser('prepare')
    for name in ('prefix', 'source', 'archive', 'save_root', 'manifest'):
        a.add_argument(name, type=Path)
    a.add_argument('--windows-root', type=Path)
    a.add_argument('--reuse-prefix', action='store_true')
    a.add_argument('--replace-source-save-links', action='store_true')
    a = sp.add_parser('source-save-links')
    for name in ('prefix', 'source', 'save_root'):
        a.add_argument(name, type=Path)
    a = sp.add_parser('autorun')
    a.add_argument('prefix', type=Path); a.add_argument('exe')
    a.add_argument('--savedir'); a.add_argument('--savefiles')
    a = sp.add_parser('validate-executable')
    a.add_argument('prefix', type=Path); a.add_argument('selection', type=Path)
    a = sp.add_parser('detach')
    a.add_argument('prefix', type=Path); a.add_argument('save', type=Path)
    a = sp.add_parser('retest')
    a.add_argument('manifest', type=Path); a.add_argument('--prepared-save', type=Path)
    a = sp.add_parser('save-locations')
    a.add_argument('manifest', type=Path)
    a = sp.add_parser('config')
    a.add_argument('conf', type=Path); a.add_argument('source'); a.add_argument('dest')
    a.add_argument('--backup-dir', type=Path); a.add_argument('--preserve-existing', action='store_true')
    a = sp.add_parser('commit')
    a.add_argument('manifest', type=Path); a.add_argument('staged', type=Path); a.add_argument('--prepared-save', type=Path); a.add_argument('--replace', action='store_true')
    a = sp.add_parser('cleanup-bottles')
    a.add_argument('root', type=Path); a.add_argument('archive_name')
    a.add_argument('--windows-root', type=Path, required=True)
    a.add_argument('--folder', type=Path, required=True)
    for action in ('restore-native-saves', 'detach-native-saves', 'recover-original-saves', 'validate-save-links', 'save-backups', 'cleanup-save-backups', 'keep-save-backups', 'cleanup-test', 'profiles', 'restore-save-rules', 'finish-game', 'restore-legacy', 'restore-custom', 'restore-scripts', 'stage-legacy', 'legacy-summary', 'exe', 'game-dir'):
        a = sp.add_parser(action)
        a.add_argument('prefix' if action in ('exe', 'game-dir', 'profiles') else 'manifest', type=Path)
    a = sp.add_parser('root-link')
    a.add_argument('manifest', type=Path)
    a = sp.add_parser('backup-shared-save')
    a.add_argument('manifest', type=Path); a.add_argument('source', type=Path)
    a = sp.add_parser('copy-test')
    a.add_argument('manifest', type=Path); a.add_argument('destination', type=Path)
    a = sp.add_parser('value')
    a.add_argument('manifest', type=Path); a.add_argument('key')
    a = p.parse_args()
    try:
        if a.action == 'unfinished':
            for path in unfinished_preparations(a.directory):
                print(path)
        elif a.action == 'listing':
            for path, matched in update_listing(a.directory, a.kind, a.preferred, a.exclude): print(f'{path}\t{int(matched)}')
        elif a.action == 'prepare': prepare(a.prefix, a.source, a.archive, a.save_root, a.manifest,
                                          a.reuse_prefix, a.replace_source_save_links, a.windows_root)
        elif a.action == 'source-save-links':
            for link in source_save_links(a.prefix, a.source, a.save_root):
                print(link['path'] + '\n  ' + link['original'] + '\n  -> ' + link['target'])
        elif a.action == 'autorun': write_autorun(a.prefix, a.exe, a.savedir, a.savefiles)
        elif a.action == 'validate-executable': print(validate_executable_selection(a.prefix, a.selection))
        elif a.action == 'detach': detach_saves(a.prefix, a.save)
        elif a.action == 'config': print(copy_config(a.conf, a.source, a.dest, a.backup_dir, a.preserve_existing))
        elif a.action == 'commit': print(commit(a.manifest, a.staged, a.prepared_save, not a.replace))
        elif a.action == 'game-dir': print(game_directory(a.prefix).relative_to(a.prefix).as_posix())
        elif a.action in ('save-backups', 'cleanup-save-backups', 'keep-save-backups'):
            for path in manage_save_backups(a.manifest,
                    remove=a.action == 'cleanup-save-backups', keep=a.action == 'keep-save-backups'):
                print(path)
        elif a.action == 'restore-native-saves':
            prepare_live_save_rules(a.manifest)
            restore_live_save_rules(a.manifest, load_manifest(a.manifest))
        elif a.action == 'detach-native-saves': detach_generated_native_saves(a.manifest)
        elif a.action == 'recover-original-saves': recover_original_saves(a.manifest)
        elif a.action == 'cleanup-test': cleanup_test_saves(a.manifest)
        elif a.action == 'cleanup-bottles':
            removed = cleanup_runtime_bottles(a.root, a.archive_name, windows_root=a.windows_root, folder=a.folder)
            if removed is not None:
                print('\n'.join(removed) if removed else f'No runtime bottle found for {a.archive_name}')
        elif a.action == 'profiles': ensure_root_alias(a.prefix)
        elif a.action == 'retest': prepare_retest(a.manifest, a.prepared_save)
        elif a.action == 'save-locations':
            for path in existing_save_locations(a.manifest):
                sys.stdout.write(str(path) + '\0')
        elif a.action == 'exe': print(launch_executable(a.prefix))
        elif a.action == 'root-link':
            data = load_manifest(a.manifest)
            print(any(Path(link['target']) == Path(data['save_root']).resolve() for link in data.get('save_links', [])))
        elif a.action == 'backup-shared-save':
            data = load_manifest(a.manifest)
            base = Path(data['save_root']).resolve()
            source = a.source.resolve(strict=True)
            if (source.parent != base or a.source.is_symlink() or not source.is_dir()
                    or source not in existing_save_locations(a.manifest)):
                raise ValueError('choose this game folder directly inside the saves/windows root')
            if not any(Path(link['target']) == base for link in data['save_links']):
                raise ValueError('no shared save-root link in this update')
            targets = data.setdefault('shared_backup_targets', [])
            if str(source) not in targets:
                targets.append(str(source))
                save_json(a.manifest, data)
            copy_save_backup(a.manifest, source)
        elif a.action == 'copy-test':
            data = load_manifest(a.manifest)
            for child in Path(data['test_save']).iterdir():
                if child.name in ('.legacy-shared', '.legacy-publish'): continue
                target = a.destination / child.name
                if child.is_dir(): shutil.copytree(child, target, symlinks=False, dirs_exist_ok=True)
                else: shutil.copy2(child, target)
        elif a.action == 'restore-save-rules':
            data = load_manifest(a.manifest)
            if data.get('preserve_save_links'):
                restore_live_save_rules(a.manifest, data)
                return
            if data.get('same_rom_name'):
                root = Path(data['prefix'])
                location = root / relative_path(data.get('savedir', '.'))
                test = Path(data['test_save'])
                for pattern in data.get('savefiles', '').split(';'):
                    if not pattern.strip(): continue
                    relative_path(pattern)
                    for entry in location.glob(pattern):
                        if not entry.is_file(): continue
                        target = test / entry.relative_to(location)
                        if entry.resolve() != target.resolve():
                            target.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(entry, target)
            rewrite_save_rules(Path(data['prefix']), data.get('savedir', ''), data.get('savefiles', ''))
        elif a.action == 'finish-game': finish_game(a.manifest)
        elif a.action == 'restore-custom':
            data = load_manifest(a.manifest); restore_legacy(Path(data['prefix']), a.manifest, 'custom')
        elif a.action == 'restore-scripts':
            data = load_manifest(a.manifest); restore_legacy(Path(data['prefix']), a.manifest, False)
        elif a.action == 'restore-legacy':
            data = load_manifest(a.manifest); restore_legacy(Path(data['prefix']), a.manifest)
        elif a.action == 'stage-legacy': stage_legacy(a.manifest)
        elif a.action == 'validate-save-links': validate_archive_save_links(a.manifest)
        elif a.action == 'legacy-summary':
            data = load_manifest(a.manifest)
            print('\n'.join(link['path'] + ' -> ' + link['target'] for link in data.get('save_links', [])))
        elif a.action == 'value': print(load_manifest(a.manifest).get(a.key, ''))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    with cancellation_signals():
        main()

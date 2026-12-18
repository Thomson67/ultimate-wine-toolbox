"""Pin a logical Batocera path to its target across prompts and transactions."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys

from windows_games import ARCHIVES, DIRECTORIES, category, game_paths, visible


def identity(st):
    return [st.st_dev, st.st_ino]


def binding(path):
    path = Path(path).absolute()
    leaf = path.lstat()
    target = path.resolve(strict=True)
    st = target.stat()
    if (not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode))
            or not target.name or any(ord(c) < 32 or ord(c) == 127 for c in str(target))):
        raise ValueError(f'Invalid ROM target: {path}')
    link = stat.S_ISLNK(leaf.st_mode)
    return dict(path=str(path), target=str(target), parent=identity(path.parent.stat()),
                leaf=identity(leaf), link=link, id=identity(st),
                file=[st.st_size, st.st_mtime_ns] if stat.S_ISREG(st.st_mode) else None,
                link_ctime=leaf.st_ctime_ns if link else None)


def check(record, path=None):
    if not record or record != binding(path or record['path']):
        raise ValueError('ROM path has changed since selection. Operation cancelled.')
    return Path(record['target'])


def linked_below(root, path):
    """The library root itself may always be a link."""
    root, path = Path(root).absolute(), Path(path).absolute()
    try:
        relative = path.relative_to(root)
    except ValueError:
        return path.resolve(strict=True) != path
    return path.resolve(strict=True) != root.resolve(strict=True) / relative or path.is_symlink()


def wine_tree(path):
    """A linked .wine must not redirect its registry or Windows tree."""
    return ((path / 'system.reg').is_file() and (path / 'drive_c/windows').is_dir()
            and not any((path / part).is_symlink()
                        for part in ('system.reg', 'drive_c', 'drive_c/windows')))


def check_removal_target(root, path, target, archive):
    if (not wine_tree(target) or target.is_mount()
            or root.resolve(strict=True).is_relative_to(target)
            or path.parent.resolve(strict=True).is_relative_to(target)
            or archive.resolve(strict=True).is_relative_to(target)):
        raise ValueError('Not a removable standalone Wine prefix')
    # Never descend into mounted saves or other mounted storage during rmtree.
    with open('/proc/self/mountinfo', encoding='utf-8', errors='surrogateescape') as mounts:
        for line in mounts:
            mount = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), line.split()[4])
            if Path(mount).is_relative_to(target):
                raise ValueError(f'Mounted tree under Wine prefix: {mount}')
    errors = []
    for other in game_paths(root, errors=errors):
        if other == path:
            continue
        physical = other.resolve(strict=True)
        if (physical.is_relative_to(target) or
                (other.suffix.casefold() in DIRECTORIES and
                 (other.samefile(target) or target.is_relative_to(physical)))):
            raise ValueError(f'Another game uses this prefix: {other}')
    if errors:
        raise ValueError('Incomplete library inventory')


def remove(root, path, record, mode, archive_record=None):
    """Unlink the alias only. Removing its target needs a separate explicit mode."""
    root, path = Path(root).absolute(), Path(path).absolute()
    parts = path.relative_to(root).parts
    if (not parts or not visible(parts[-1]) or not all(category(p) for p in parts[:-1])
            or path.suffix.casefold() not in DIRECTORIES + ARCHIVES):
        raise ValueError('Invalid game path')
    target = check(record, path)
    if archive_record and not check(archive_record).is_file():
        raise ValueError('Missing completed archive')
    if mode == 'both':
        if not record['link'] or path.suffix.casefold() != '.wine' or not archive_record:
            raise ValueError('Missing source or completed archive')
        check_removal_target(root, path, target, Path(archive_record['target']))
        check(archive_record)
        check(record, path)
    elif mode == 'unlink':
        if not record['link']:
            raise ValueError('Expected a game link')
    elif mode != 'local' or record['link']:
        raise ValueError('Unexpected removal mode')

    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    parent = os.open(path.parent.resolve(strict=True), flags)
    try:
        if identity(os.fstat(parent)) != record['parent']:
            raise ValueError('Game folder changed')
        check(record, path)
        leaf = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if identity(leaf) != record['leaf']:
            raise ValueError('Game changed')
        if mode == 'both':
            actual = os.open(target.parent, flags)
            try:
                check(archive_record)
                check(record, path)
                st = os.stat(target.name, dir_fd=actual, follow_symlinks=False)
                if not stat.S_ISDIR(st.st_mode) or identity(st) != record['id']:
                    raise ValueError('Target changed')
                shutil.rmtree(target.name, dir_fd=actual)
            finally:
                os.close(actual)
            if identity(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) != record['leaf']:
                raise ValueError('Link changed during cleanup')
        if record['link'] and stat.S_ISLNK(leaf.st_mode):
            os.unlink(path.name, dir_fd=parent)
        elif path.suffix.casefold() in ARCHIVES and stat.S_ISREG(leaf.st_mode):
            os.unlink(path.name, dir_fd=parent)
        elif path.suffix.casefold() in DIRECTORIES and stat.S_ISDIR(leaf.st_mode):
            shutil.rmtree(path.name, dir_fd=parent)
        else:
            raise ValueError('Unexpected game type')
    finally:
        os.close(parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['pin', 'check', 'wine', 'linked', 'local', 'both', 'unlink'])
    parser.add_argument('path', type=Path)
    parser.add_argument('record', nargs='?')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--archive')
    args = parser.parse_args()
    if args.action == 'pin':
        print(json.dumps(binding(args.path), separators=(',', ':')))
    elif args.action == 'linked':
        return 0 if linked_below(args.root, args.path) else 1
    else:
        record = json.loads(args.record)
        target = check(record, None if args.action == 'check' and str(args.path) == '-' else args.path)
        if args.action in ('check', 'wine'):
            if args.action == 'wine' and (not target.is_dir() or (record['link'] and not wine_tree(target))):
                raise ValueError('Invalid Wine prefix target')
            print(target)
        else:
            remove(args.root, args.path, record, args.action, json.loads(args.archive) if args.archive else None)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'ROM: {exc}', file=sys.stderr)
        raise SystemExit(2)

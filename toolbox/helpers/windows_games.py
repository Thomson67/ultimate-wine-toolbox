"""Discover Windows ROMs without entering games, staging areas or linked folders."""
import argparse
import os
from pathlib import Path
import shutil
import stat

DIRECTORIES = ('.pc', '.wine')
ARCHIVES = ('.wsquashfs', '.wtgz')
ROM_SUFFIXES = DIRECTORIES + ARCHIVES + ('.exe',)
SKIP_DIRS = {'media', '@eadir', '#recycle', '$recycle.bin', 'lost+found'}


def visible(name):
    return not name.startswith('.') and not any(ord(c) < 32 or ord(c) == 127 for c in name)


def category(name):
    lower = name.casefold()
    return visible(name) and lower not in SKIP_DIRS and not lower.endswith(DIRECTORIES + ARCHIVES)


def scan(root, *, inventory=False, errors=None):
    """Yield each library folder, its ordinary subfolders and its game paths.

    The root itself can be a symlink. Keep its original spelling for hooks.
    Inventory records linked game names without inspecting their targets.
    This protects associated bottles even when a link is broken.
    """
    root = Path(root)
    pending = [root]
    while pending:
        folder = pending.pop()
        children, games = [], []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    name = entry.name
                    if not visible(name):
                        continue
                    lower = name.casefold()
                    if entry.is_symlink():
                        if inventory and lower.endswith(ROM_SUFFIXES):
                            games.append(folder / name)
                    elif entry.is_dir(follow_symlinks=False):
                        if lower.endswith(DIRECTORIES):
                            games.append(folder / name)
                        elif category(name):
                            children.append(folder / name)
                    elif lower.endswith(ARCHIVES) or (inventory and folder == root and lower.endswith('.exe')):
                        if entry.is_file(follow_symlinks=False):
                            games.append(folder / name)
        except OSError as exc:
            if errors is not None:
                errors.append(exc)
        yield folder, children, games
        pending.extend(children)


def game_paths(root, **options):
    for _, _, games in scan(root, **options):
        yield from games


def sorted_games(root):
    return sorted(game_paths(root), key=lambda p: (str(p).casefold(), str(p)))


def archive_owners(root, name):
    """Batocera identifies runtime bottles by filename, regardless of category."""
    errors = []
    owners = [p for p in game_paths(root, inventory=True, errors=errors)
              if p.name.casefold() == name.casefold()]
    return None if errors else owners


def is_collection(root):
    """A plain update source must never move a collection of games."""
    errors = []
    return any(path.suffix.casefold() != '.exe'
               for path in game_paths(root, inventory=True, errors=errors)) or bool(errors)


def delete_game(root, path, *, wine_only=False):
    """Anchor removal to the ROM root, refusing links at every subsequent level."""
    # Creation can hand back the physical path when the library root is a link.
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = path.relative_to(root.resolve(strict=True))
    if (not relative.parts or not visible(relative.name)
            or not all(category(part) for part in relative.parts[:-1])):
        raise ValueError('Invalid game path')
    suffix = path.suffix.casefold()
    allowed = ('.wine',) if wine_only else DIRECTORIES + ARCHIVES
    if suffix not in allowed:
        raise ValueError('Unsupported game type')
    flags = os.O_DIRECTORY | os.O_RDONLY
    parent = os.open(root, flags)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, flags | os.O_NOFOLLOW, dir_fd=parent)
            os.close(parent)
            parent = child
        mode = os.stat(path.name, dir_fd=parent, follow_symlinks=False).st_mode
        if suffix in ARCHIVES and stat.S_ISREG(mode):
            os.unlink(path.name, dir_fd=parent)
        elif suffix in DIRECTORIES and stat.S_ISDIR(mode):
            shutil.rmtree(path.name, dir_fd=parent)
        else:
            raise ValueError('Refusing to remove a link or unexpected game type')
    finally:
        os.close(parent)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('kind', choices=('games', 'wine', 'archives', 'source', 'shared'))
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    if args.kind == 'source':
        raise SystemExit(1 if args.root.is_symlink() or is_collection(args.root) else 0)
    if args.kind == 'shared':
        if not args.archive:
            parser.error('shared requires --archive')
        owners = archive_owners(args.root, args.archive.name)
        raise SystemExit(0 if owners and any(p != args.archive for p in owners) else 1)
    suffixes = {'games': DIRECTORIES + ARCHIVES, 'wine': ('.wine',),
                'archives': ('.wsquashfs',)}
    for path in sorted_games(args.root):
        if path.suffix.casefold() in suffixes[args.kind]:
            print(path)

"""Keep Batocera ROM paths logical, even on linked drives and categories."""
import argparse
import errno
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


def valid_rom_path(path):
    """Match the type of the *logical* name. Never accept FIFOs or dangling links."""
    path = Path(path)
    if not visible(path.name) or any(ord(c) < 32 or ord(c) == 127 for c in str(path)):
        return False
    try:
        mode = path.stat().st_mode
        if stat.S_ISDIR(mode) and path.is_symlink():
            target = path.resolve(strict=True)
            if not target.name or path.parent.resolve(strict=True).is_relative_to(target):
                return False
    except (OSError, RuntimeError):
        return False
    suffix = path.suffix.casefold()
    return ((suffix in DIRECTORIES and stat.S_ISDIR(mode))
            or (suffix in ARCHIVES and stat.S_ISREG(mode)))


def scan(root, *, inventory=False, errors=None):
    """Walk categories, pruning cycles by inode *per path*, not per library.

    Distinct aliases can have different ES options and Pad2Key profiles.
    Inventory also protects bottles for unavailable ROM links. If a category
    is offline, flag an incomplete scan so no orphan cleanup can run.
    """
    root = Path(root)
    pending = [(root, frozenset())]
    while pending:
        folder, ancestors = pending.pop()
        children, games = [], []
        try:
            st = folder.stat()
            key = st.st_dev, st.st_ino
            if key in ancestors:
                continue
            ancestors = ancestors | {key}
            with os.scandir(folder) as entries:
                for entry in entries:
                    name = entry.name
                    if not visible(name):
                        continue
                    lower = name.casefold()
                    path = folder / name
                    try:
                        if inventory and lower.endswith(ROM_SUFFIXES) and entry.is_symlink():
                            games.append(path)
                            continue
                        if lower.endswith(DIRECTORIES):
                            if entry.is_dir() and (not entry.is_symlink() or valid_rom_path(path)):
                                games.append(path)
                        elif lower.endswith(ARCHIVES) or lower.endswith('.exe'):
                            if (not lower.endswith('.exe') or (inventory and folder == root)) and entry.is_file():
                                games.append(path)
                        elif category(name):
                            if entry.is_symlink():
                                # Do not re-enter a game through a category alias,
                                # scan a parent of the library, or walk the system root.
                                dest = path.resolve(strict=True)
                                st = dest.stat()
                                if ((st.st_dev, st.st_ino) in ancestors
                                        or not stat.S_ISDIR(st.st_mode) or not category(dest.name)
                                        or folder.resolve().is_relative_to(dest)
                                        or root.resolve().is_relative_to(dest)
                                        or (dest / 'system.reg').is_file() and (dest / 'drive_c').is_dir()):
                                    continue
                            elif not entry.is_dir(follow_symlinks=False):
                                continue
                            children.append(path)
                    except (OSError, RuntimeError) as exc:
                        if errors is not None and not isinstance(exc, RuntimeError) and exc.errno != errno.ELOOP:
                            errors.append(exc)
        except OSError as exc:
            if errors is not None:
                errors.append(exc)
        yield folder, children, games
        pending.extend((child, ancestors) for child in children)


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
        raise SystemExit(1 if not args.root.is_dir() or is_collection(args.root) else 0)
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

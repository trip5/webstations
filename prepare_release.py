#!/usr/bin/env python3
"""
Prepare release assets — stage ASCII-named copies of the converted playlists.

The repository keeps its natural (possibly non-ASCII) playlist filenames, but
GitHub strips non-ASCII characters from release asset names, so a playlist named
"kle7rx-Аудиокниги, Радиотеатр, Юмор.csv" gets published as "kle7rx-.csv" and any
index entry pointing at the original name returns a 404.

This script copies playlists-output/*.{csv,json} into release-output/ under
transliterated ASCII names, then writes release-output/index.json referencing
those ASCII filenames while keeping the original name for display.

Usage:
    python prepare_release.py [INPUT_DIR] [OUTPUT_DIR]

Defaults: playlists-output -> release-output
"""

import hashlib
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import Dict, List, Tuple

# Cyrillic -> Latin (case preserving), plus the common Ukrainian/Belarusian and
# Balkan letters. Anything else either folds to ASCII (NFKD) or falls back to a
# short deterministic hash.
TRANSLIT = {
    'А': 'A', 'Б': 'B', 'В': 'V', 'Г': 'G', 'Д': 'D', 'Е': 'E', 'Ё': 'E',
    'Ж': 'Zh', 'З': 'Z', 'И': 'I', 'Й': 'Y', 'К': 'K', 'Л': 'L', 'М': 'M',
    'Н': 'N', 'О': 'O', 'П': 'P', 'Р': 'R', 'С': 'S', 'Т': 'T', 'У': 'U',
    'Ф': 'F', 'Х': 'Kh', 'Ц': 'Ts', 'Ч': 'Ch', 'Ш': 'Sh', 'Щ': 'Shch',
    'Ъ': '', 'Ы': 'Y', 'Ь': '', 'Э': 'E', 'Ю': 'Yu', 'Я': 'Ya',
    'Є': 'Ye', 'І': 'I', 'Ї': 'Yi', 'Ґ': 'G', 'Ў': 'U',
    'Ђ': 'Dj', 'Ј': 'J', 'Љ': 'Lj', 'Њ': 'Nj', 'Ћ': 'C', 'Џ': 'Dz',
    'Ѓ': 'Gj', 'Ќ': 'Kj', 'Ѕ': 'Dz',
}
TRANSLIT.update({key.lower(): value.lower() for key, value in list(TRANSLIT.items())})

MAX_SLUG_LENGTH = 100


def _short_hash(text: str) -> str:
    """Stable 8-character hash used to keep slugs unique and deterministic."""
    return hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]


def transliterate(text: str) -> Tuple[str, int]:
    """Return (folded text, number of characters that could not be mapped)."""
    out: List[str] = []
    unresolved = 0
    for ch in text:
        if ch in TRANSLIT:
            out.append(TRANSLIT[ch])
        elif ord(ch) < 128:
            out.append(ch)
        else:
            folded = unicodedata.normalize('NFKD', ch).encode('ascii', 'ignore').decode('ascii')
            if folded:
                out.append(folded)
            else:
                unresolved += 1
                out.append('-')
    return ''.join(out), unresolved


def slugify(stem: str) -> Tuple[str, bool]:
    """ASCII-safe slug for a playlist stem. Returns (slug, needs_hash_suffix)."""
    converted, unresolved = transliterate(stem)
    slug = re.sub(r'[^A-Za-z0-9._-]+', '-', converted)
    slug = re.sub(r'-{2,}', '-', slug)
    slug = slug.strip('-._')
    needs_hash_suffix = unresolved > 0 or not slug
    if not slug:
        slug = 'playlist'
    return slug, needs_hash_suffix


def build_slug_map(stems: List[str]) -> Dict[str, str]:
    """Map every original stem to a unique, ASCII, deterministic slug."""
    mapping: Dict[str, str] = {}
    used = set()
    for stem in stems:
        slug, needs_hash_suffix = slugify(stem)
        if needs_hash_suffix:
            slug = f'{slug}-{_short_hash(stem)}'
        if len(slug) > MAX_SLUG_LENGTH:
            slug = f'{slug[:MAX_SLUG_LENGTH].rstrip("-._")}-{_short_hash(stem)}'
        candidate = slug
        counter = 2
        while candidate.lower() in used:
            candidate = f'{slug}-{_short_hash(stem)}' if counter == 2 else f'{slug}-{counter}'
            counter += 1
        used.add(candidate.lower())
        mapping[stem] = candidate
    return mapping


def count_stations(csv_path: Path) -> int:
    with open(csv_path, 'r', encoding='utf-8') as handle:
        return sum(1 for line in handle if line.strip())


def prepare_release(input_dir: Path, output_dir: Path) -> bool:
    """Stage release assets and their index. Returns True on success."""
    if not input_dir.exists():
        print(f"Error: input directory '{input_dir}' not found")
        return False

    # Always rebuild from scratch so removed playlists cannot leave stale assets.
    shutil.rmtree(output_dir, ignore_errors=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    stems: List[str] = []
    for path in sorted(input_dir.glob('*')):
        if path.is_file() and path.suffix.lower() in ('.csv', '.json'):
            if path.stem not in stems:
                stems.append(path.stem)

    # A playlist is published only when both formats exist (same rule as index).
    publishable = [
        stem for stem in stems
        if (input_dir / f'{stem}.csv').exists() and (input_dir / f'{stem}.json').exists()
    ]

    slug_map = build_slug_map(publishable)

    index_entries = []
    staged = 0
    for stem in sorted(publishable):
        slug = slug_map[stem]
        if not slug.isascii():
            print(f"ERROR: non-ASCII slug generated for '{stem}': {slug}")
            return False
        for ext in ('csv', 'json'):
            shutil.copyfile(input_dir / f'{stem}.{ext}', output_dir / f'{slug}.{ext}')
            staged += 1
        index_entries.append({
            'name': stem.replace('_', ' '),
            'csv': f'{slug}.csv',
            'json': f'{slug}.json',
            'total': str(count_stations(input_dir / f'{stem}.csv')),
        })

    index_path = output_dir / 'index.json'
    with open(index_path, 'w', encoding='utf-8') as handle:
        json.dump(index_entries, handle, separators=(',', ':'), ensure_ascii=False)

    for stem in sorted(publishable):
        slug = slug_map[stem]
        if slug != stem:
            print(f"  transliterated: {stem} -> {slug}")

    print(f"[OK] Staged {staged} files and {index_path.name} "
          f"({len(index_entries)} playlists) in {output_dir}")
    return True


def main() -> int:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('playlists-output')
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else Path('release-output')
    print('Preparing release assets...')
    print(f'  source: {source}')
    print(f'  output: {output}')
    return 0 if prepare_release(source, output) else 1


if __name__ == '__main__':
    sys.exit(main())

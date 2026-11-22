"""
Reading the Sunday folder.

This module has no OpenLP or Qt imports, so it can be tested on its own. It only decides *which files* to use;
turning them into OpenLP service items happens in ``openlp_items.py``.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg'}
PDF_SUFFIXES = {'.pdf'}
# Files we can't show directly but want to warn about, so nobody is surprised on Sunday morning.
SLIDESHOW_SUFFIXES = {'.ppt', '.pptx', '.key', '.odp'}

# A sermon PDF older than this is probably last week's.
STALE_AFTER = timedelta(days=6)


def _is_usable(path: Path) -> bool:
    """Skip folders, hidden files (.DS_Store), Office lock files (~$...) and files still being synced."""
    name = path.name
    if not path.is_file():
        return False
    if name.startswith('.') or name.startswith('~$'):
        return False
    if name.endswith(('.tmp', '.part', '.download', '.crdownload')):
        return False
    return True


def _natural_key(path: Path):
    """Sort '2 Youth.png' before '10 Picnic.png' (plain sorting would do the opposite)."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', path.name)]


def list_files(folder: Path, suffixes) -> List[Path]:
    """All usable files in ``folder`` with one of ``suffixes``, in natural name order. Missing folder -> []."""
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir() if _is_usable(p) and p.suffix.lower() in suffixes), key=_natural_key)


def find_images(folder: Path) -> List[Path]:
    """Images for a loop, in name order. Number the files (1, 2, 3...) to control the order."""
    return list_files(folder, IMAGE_SUFFIXES)


@dataclass
class SermonPick:
    """What to use for the sermon slot."""
    pdf: Optional[Path] = None
    images: List[Path] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return self.pdf is not None or bool(self.images)


def _modified(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime)


def find_sermon(folder: Path, now: Optional[datetime] = None) -> SermonPick:
    """
    Pick the sermon slides: the newest PDF, or if there is no PDF, the images in name order.

    Adds plain-English warnings for the things that usually go wrong: a PowerPoint/Keynote file instead of a PDF,
    several PDFs, or a PDF that looks like last week's.
    """
    now = now or datetime.now()
    pick = SermonPick()
    pdfs = list_files(folder, PDF_SUFFIXES)
    slideshows = list_files(folder, SLIDESHOW_SUFFIXES)

    if pdfs:
        pick.pdf = max(pdfs, key=_modified)
        if len(pdfs) > 1:
            pick.warnings.append(f'There are {len(pdfs)} PDFs in the Sermon folder; using the newest, '
                                 f'"{pick.pdf.name}". Move old ones out to avoid mix-ups.')
        if now - _modified(pick.pdf) > STALE_AFTER:
            pick.warnings.append(f'"{pick.pdf.name}" was last changed on {_modified(pick.pdf):%A %d %B}. '
                                 f'Is this this week\'s sermon?')
    else:
        pick.images = find_images(folder)

    newest_used = _modified(pick.pdf) if pick.pdf else None
    for show in slideshows:
        if newest_used is None or _modified(show) > newest_used:
            pick.warnings.append(f'"{show.name}" is a PowerPoint/Keynote file. Please ask for it to be exported '
                                 f'as a PDF (File > Export > PDF) and put the PDF in the Sermon folder.')
    return pick

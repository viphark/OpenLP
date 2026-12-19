"""
Reading the Sunday folder.

This module has no OpenLP or Qt imports, so it can be tested on its own. It only decides *which files* to use;
turning them into OpenLP service items happens in ``openlp_items.py``.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional

IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg'}
PDF_SUFFIXES = {'.pdf'}
VIDEO_SUFFIXES = {'.mp4', '.m4v', '.mov'}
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


# ----- dates: preparing weeks ahead ------------------------------------------------------------------------------
#
# * A sub-folder named with a date ("29 November 2026", "29 Nov 2026", "2026-11-29", "29-11-2026") is used only on
#   that Sunday, e.g. Communion/29 November 2026/communion.png.
# * A file with "until" and a date in its name ("Youth camp until 6 December 2026.png") is shown up to and including
#   that date, then left out automatically.
# * Everything else is used every week.

_MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
           'november', 'december']
_MONTH_WORD = r'(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|' \
              r'oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)'
_DATE_FORMS = [
    (re.compile(r'(?<!\d)(\d{4})[-_.](\d{1,2})[-_.](\d{1,2})(?!\d)'), lambda m: (m[1], m[2], m[3])),
    (re.compile(r'(?<!\d)(\d{1,2})[-_.](\d{1,2})[-_.](\d{4})(?!\d)'), lambda m: (m[3], m[2], m[1])),
    (re.compile(r'(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[\s,_-]*' + _MONTH_WORD + r'\.?[\s,_-]*(\d{4})(?!\d)',
                re.IGNORECASE), lambda m: (m[3], _month_number(m[2]), m[1])),
    (re.compile(_MONTH_WORD + r'\.?[\s_-]*(\d{1,2})(?:st|nd|rd|th)?[\s,_-]*(\d{4})(?!\d)', re.IGNORECASE),
     lambda m: (m[3], _month_number(m[1]), m[2])),
]
_UNTIL = re.compile(r'\buntil\b(.*)$', re.IGNORECASE)


def _month_number(word: str) -> int:
    word = word.lower()[:3]
    return next(i for i, name in enumerate(_MONTHS, 1) if name.startswith(word))


def find_date(text: str) -> Optional[date]:
    """The first date written in ``text`` (several common formats), or None."""
    for pattern, parts in _DATE_FORMS:
        for match in pattern.finditer(text):
            try:
                year, month, day = (int(x) for x in parts(match))
                return date(year, month, day)
            except ValueError:
                continue
    return None


def upcoming_sunday(today: Optional[date] = None) -> date:
    """The Sunday being prepared: today if it is Sunday, otherwise the next one."""
    today = today or date.today()
    return today + timedelta(days=(6 - today.weekday()) % 7)


def until_date(path: Path) -> Optional[date]:
    match = _UNTIL.search(path.stem)
    return find_date(match.group(1)) if match else None


def is_expired(path: Path, sunday: date) -> bool:
    until = until_date(path)
    return until is not None and until < sunday


def dated_folder(folder: Path, sunday: date) -> Optional[Path]:
    """The sub-folder of ``folder`` named with this Sunday's date, if there is one."""
    if not folder.is_dir():
        return None
    for sub in sorted(folder.iterdir()):
        if sub.is_dir() and not sub.name.startswith('.') and find_date(sub.name) == sunday:
            return sub
    return None


def service_folder(folder: Path, service: Optional[str]) -> Optional[Path]:
    """The sub-folder of ``folder`` named after the service (e.g. "Morning"), if there is one."""
    if not service or not folder.is_dir():
        return None
    for sub in folder.iterdir():
        if sub.is_dir() and sub.name.strip().lower() == service.strip().lower():
            return sub
    return None


def _image_folders(folder: Path, sunday: date, service: Optional[str]) -> List[Path]:
    """
    Where a loop's images come from, for this Sunday and this service:
    the folder itself, its dated sub-folder, the service's sub-folder and that one's dated sub-folder.
    Other services' sub-folders are never looked in.
    """
    folders = [folder]
    week = dated_folder(folder, sunday)
    if week:
        folders.append(week)
    own = service_folder(folder, service)
    if own:
        folders.append(own)
        own_week = dated_folder(own, sunday)
        if own_week:
            folders.append(own_week)
    return folders


def find_images(folder: Path, sunday: Optional[date] = None, service: Optional[str] = None) -> List[Path]:
    """
    Images for a loop, in name order (number the files 1, 2, 3... to control the order): see ``_image_folders``,
    minus any past their "until" date.
    """
    sunday = sunday or upcoming_sunday()
    images = [image for where in _image_folders(folder, sunday, service) for image in list_files(where, IMAGE_SUFFIXES)]
    return sorted((p for p in images if not is_expired(p, sunday)), key=_natural_key)


def find_videos(folder: Path, sunday: Optional[date] = None, service: Optional[str] = None) -> List[Path]:
    """Videos in play order, from the same places as ``find_images`` (shared, dated, per service)."""
    sunday = sunday or upcoming_sunday()
    videos = [video for where in _image_folders(folder, sunday, service) for video in list_files(where, VIDEO_SUFFIXES)]
    return sorted((p for p in videos if not is_expired(p, sunday)), key=_natural_key)


def count_expired(folder: Path, sunday: Optional[date] = None, service: Optional[str] = None) -> int:
    sunday = sunday or upcoming_sunday()
    return sum(1 for where in _image_folders(folder, sunday, service)
               for p in list_files(where, IMAGE_SUFFIXES) if is_expired(p, sunday))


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


def find_sermon(folder: Path, now: Optional[datetime] = None, service: Optional[str] = None) -> SermonPick:
    """
    Pick the sermon slides: the newest PDF, or if there is no PDF, the images in name order.

    Adds plain-English warnings for the things that usually go wrong: a PowerPoint/Keynote file instead of a PDF,
    several PDFs, or a PDF that looks like last week's.
    """
    now = now or datetime.now()
    sunday = upcoming_sunday(now.date())
    own = service_folder(folder, service)
    # Most specific first: this service's folder for this Sunday, this service's folder, this Sunday's folder, then
    # the Sermon folder itself.
    candidates = [(dated_folder(own, sunday), True), (own, False)] if own else []
    candidates += [(dated_folder(folder, sunday), True), (folder, False)]
    from_week = False
    for where, dated in candidates:
        if where and (list_files(where, PDF_SUFFIXES) or list_files(where, IMAGE_SUFFIXES)):
            folder, from_week = where, dated
            break
    pick = SermonPick()
    pdfs = list_files(folder, PDF_SUFFIXES)
    slideshows = list_files(folder, SLIDESHOW_SUFFIXES)

    if pdfs:
        pick.pdf = max(pdfs, key=_modified)
        if len(pdfs) > 1:
            pick.warnings.append(f'There are {len(pdfs)} PDFs in the Sermon folder; using the newest, '
                                 f'"{pick.pdf.name}". Move old ones out to avoid mix-ups.')
        if not from_week and now - _modified(pick.pdf) > STALE_AFTER:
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

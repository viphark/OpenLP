"""
Putting the Sunday folder's contents into the open service.

The builder is given the service manager and two small "item factory" functions (see ``openlp_items.py``). That
keeps all the decisions here, where they can be tested without running OpenLP.

Items this plugin creates have titles starting with ``TITLE_PREFIX``. Next week, the plugin finds them by that title
and replaces their contents *in the same position*, so once the operator has dragged an item to the right place and
saved the template, it stays there.
"""
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .folders import count_expired, find_date, find_images, find_sermon, find_videos, upcoming_sunday

TITLE_PREFIX = 'Sunday Prep: '

# Where a brand-new item goes the first time (before it exists in the template).
AT_START = 'start'
AT_END = 'end'
BEFORE_LAST = 'before_last'
BEFORE_MATCH = 'before_match'  # before the template's own item with a matching title (e.g. "Communion")
GIVING_WORDS = ('tithe', 'offering', 'giving', 'building fund')


@dataclass
class Section:
    folder: str  # sub-folder of the Sunday folder
    label: str   # shown in the service, after TITLE_PREFIX
    first_time_position: str
    loop: bool
    optional: bool = False  # optional sections are skipped quietly when their folder is missing or empty
    old_folder: str = ''    # folder name used by earlier versions, still read if the new one is empty
    old_label: str = ''     # item title used by earlier versions; such items are updated and renamed
    match_words: Tuple[str, ...] = ()  # for BEFORE_MATCH: words to look for in the template's item titles

    @property
    def title(self) -> str:
        return TITLE_PREFIX + self.label


# Version 1.2 briefly called this the "Opening loop" with an "Opening" folder; both are still recognised.
ANNOUNCEMENTS = Section('Announcements', 'Announcements', AT_START, loop=True, old_folder='Opening',
                        old_label='Opening loop')
SERMON = Section('Sermon', 'Sermon', BEFORE_LAST, loop=False)
GIVING = Section('Giving', 'Giving loop', BEFORE_MATCH, loop=True, optional=True, match_words=GIVING_WORDS)
CLOSING = Section('Closing', 'Closing loop', AT_END, loop=True, optional=True)
# One item per video (e.g. Khmer worship karaoke songs), in file-name order. The whole block is replaced each week.
VIDEOS = Section('Worship videos', 'Worship video', BEFORE_LAST, loop=False, optional=True)
# Order matters for first-time placement: the sermon goes in before the last template item *before* the closing
# loop is added to the end.
SECTIONS = [SERMON, ANNOUNCEMENTS, VIDEOS, GIVING, CLOSING]

SUB_FOLDERS = [ANNOUNCEMENTS.folder, SERMON.folder, VIDEOS.folder, GIVING.folder, CLOSING.folder]
# Folders that are not slides: never turned into a loop of their own
NOT_SLIDES = {'new songs', 'imported', 'opening', 'templates', 'services', 'morning', 'afternoon', 'evening'}


def own_sections(root: Path) -> List[Section]:
    """
    Any other folder in the Sunday folder (e.g. "Communion") becomes its own item, titled after the folder and placed
    before the template item with the same name the first time.
    """
    known = {name.lower() for name in SUB_FOLDERS} | NOT_SLIDES
    sections = []
    for sub in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        name = sub.name
        if name.startswith('.') or name.lower() in known or find_date(name):
            continue
        sections.append(Section(name, name, BEFORE_MATCH, loop=True, optional=True, match_words=(name.lower(),)))
    return sections


@dataclass
class Report:
    done: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    placed_new: bool = False

    @property
    def text(self) -> str:
        lines = [f'✔ {line}' for line in self.done]
        if self.warnings:
            lines += [''] + [f'⚠ {line}' for line in self.warnings]
        if self.placed_new:
            lines += ['', 'New items were added to this service. Drag them to where they belong, then save over '
                          'your template so they stay there every week.']
        return '\n'.join(lines) if lines else 'Nothing to do.'


def find_existing(service_items, section: Section) -> int:
    """Index of this section's item in the service, or -1."""
    titles = [section.title] + ([TITLE_PREFIX + section.old_label] if section.old_label else [])
    for index, entry in enumerate(service_items):
        title = getattr(entry['service_item'], 'title', '') or ''
        if any(title.startswith(t) for t in titles):
            return index
    return -1


def first_time_position(where: str, count: int, titles=(), match_words=()) -> int:
    """Insert position for a brand-new item; -1 means append at the end."""
    if where == AT_START:
        return 0
    if where == BEFORE_MATCH:
        for index, title in enumerate(titles):
            if not title.startswith(TITLE_PREFIX) and any(word in title.lower() for word in match_words):
                return index
        where = BEFORE_LAST
    if where == BEFORE_LAST and count >= 2:
        return count - 1
    return -1


class SundayPrepBuilder:
    def __init__(self, service_manager, make_image_item: Callable, make_pdf_item: Callable,
                 make_video_item: Optional[Callable] = None):
        """
        :param service_manager: OpenLP's ServiceManager (needs ``service_items`` and ``add_service_item``)
        :param make_image_item: ``(paths, title, loop, delay) -> ServiceItem``
        :param make_pdf_item: ``(path, title) -> ServiceItem``
        :param make_video_item: ``(path, title) -> ServiceItem``
        """
        self.service_manager = service_manager
        self.make_image_item = make_image_item
        self.make_pdf_item = make_pdf_item
        self.make_video_item = make_video_item

    def run(self, root: Path, loop_delay: int, sunday: Optional[date] = None, service: Optional[str] = None) -> Report:
        report = Report()
        self.sunday = sunday or upcoming_sunday()
        self.service = service
        if not root.is_dir():
            report.warnings.append(f'The Sunday folder "{root}" could not be found. Choose it again from '
                                   f'Tools > Sunday Prep > Choose Sunday folder.')
            return report
        sections = SECTIONS[:-1] + own_sections(root) + SECTIONS[-1:]  # closing loop last
        for section in sections:
            try:
                self._run_section(root, section, loop_delay, report)
            except Exception as error:  # never let one section stop the others
                report.warnings.append(f'{section.label}: could not be prepared ({error}). '
                                       f'Add it by hand this week.')
        return report

    def _run_section(self, root: Path, section: Section, delay: int, report: Report):
        folder = root / section.folder
        if section is VIDEOS:
            return self._run_videos(folder, report)
        existing = find_existing(self.service_manager.service_items, section)

        if section is SERMON:
            pick = find_sermon(folder, now=_now_for(self.sunday), service=self.service)
            report.warnings.extend(pick.warnings)
            if pick.pdf:
                item = self.make_pdf_item(pick.pdf, f'{section.title} ({pick.pdf.name})')
                summary = f'{section.label}: "{pick.pdf.name}"'
            elif pick.images:
                item = self.make_image_item(pick.images, f'{section.title} ({len(pick.images)} slides)', False,
                                            delay)
                summary = f'{section.label}: {len(pick.images)} image slides'
            else:
                self._report_missing(section, existing, report)
                return
        else:
            images = find_images(folder, self.sunday, self.service)
            if not images and section.old_folder and find_images(root / section.old_folder, self.sunday, self.service):
                folder = root / section.old_folder
                images = find_images(folder, self.sunday, self.service)
                report.warnings.append(f'{section.label}: used the old "{section.old_folder}" folder. Move its '
                                       f'images into the "{section.folder}" folder (or rename the folder).')
            if not images:
                self._report_missing(section, existing, report)
                return
            item = self.make_image_item(images, section.title, section.loop, delay)
            summary = f'{section.label}: {len(images)} image{"s" if len(images) != 1 else ""}'
            if section.loop and len(images) > 1:
                summary += f', looping every {delay} seconds'
            expired = count_expired(folder, self.sunday, self.service)
            if expired:
                summary += f' ({expired} past its "until" date left out)'

        if existing >= 0:
            self.service_manager.add_service_item(item, replace=existing)
            report.done.append(summary + ' (updated)')
        else:
            titles = [getattr(e['service_item'], 'title', '') or '' for e in self.service_manager.service_items]
            position = first_time_position(section.first_time_position, len(titles), titles, section.match_words)
            self.service_manager.add_service_item(item, position=position)
            report.done.append(summary + ' (added)')
            report.placed_new = True

    def _run_videos(self, folder: Path, report: Report):
        """Replace last week's block of video items with this week's, in the same place."""
        items = self.service_manager.service_items
        existing = [i for i, e in enumerate(items)
                    if (getattr(e['service_item'], 'title', '') or '').startswith(VIDEOS.title)]
        videos = find_videos(folder, self.sunday, self.service)
        if not videos:
            if existing:
                report.warnings.append(f'Worship videos: no videos found in the "{VIDEOS.folder}" folder for this '
                                       f'service. Last week\'s {len(existing)} video(s) were left in. Check them.')
            return
        if self.make_video_item is None:
            raise RuntimeError('videos are not supported here')
        # Build all new items first, so a broken video doesn't leave the service half-changed
        new_items = [self.make_video_item(path, f'{VIDEOS.title} {n} - {path.stem}')
                     for n, path in enumerate(videos, 1)]
        if existing:
            position = existing[0]
            for index in reversed(existing):
                del items[index]
            repaint = getattr(self.service_manager, 'repaint_service_list', None)
            if callable(repaint):
                repaint(-1, -1)
        else:
            titles = [getattr(e['service_item'], 'title', '') or '' for e in items]
            position = first_time_position(VIDEOS.first_time_position, len(titles), titles)
            report.placed_new = True
        for offset, item in enumerate(new_items):
            self.service_manager.add_service_item(item, position=-1 if position == -1 else position + offset)
        what = 'updated' if existing else 'added'
        report.done.append(f'Worship videos: {len(videos)} video{"s" if len(videos) != 1 else ""} ({what})')

    @staticmethod
    def _report_missing(section: Section, existing: int, report: Report):
        if section.optional and existing < 0:
            return
        what = 'no PDF or images' if section is SERMON else 'no images'
        message = f'{section.label}: {what} found in the "{section.folder}" folder.'
        if existing >= 0:
            message += ' The item already in the service was left as it was. Check it is current.'
        report.warnings.append(message)


def _now_for(sunday: date):
    """'Now' for the sermon checks: today, unless preparing for a Sunday that isn't the coming one (tests)."""
    from datetime import datetime, timedelta
    now = datetime.now()
    if upcoming_sunday(now.date()) != sunday:
        now = datetime.combine(sunday - timedelta(days=1), now.time())
    return now

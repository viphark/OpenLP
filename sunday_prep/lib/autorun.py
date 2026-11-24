"""
Automatic preparing and saving when a template is opened.

Any service file whose name ends with "Template" counts as a template:

    "Morning Service Template.osz"    ->  service "Morning"    ->  saved as "Morning, 29 November 2026.osz"
    "Afternoon Service Template.osz"  ->  service "Afternoon"  ->  saved as "Afternoon, 29 November 2026.osz"

The weekly file is saved next to the template, so the template itself is never changed.
No OpenLP or Qt imports, so it can be tested on its own.
"""
import re
from datetime import date
from pathlib import Path
from typing import Optional

_TEMPLATE = re.compile(r'^(?P<label>.*?)(?:\s+service)?\s+template$', re.IGNORECASE)


def service_label(path: Optional[Path]) -> Optional[str]:
    """'Morning' for 'Morning Service Template.osz'; None if the file isn't a template."""
    if not path:
        return None
    match = _TEMPLATE.match(Path(path).stem.strip())
    if not match or not match.group('label').strip():
        return None
    return match.group('label').strip()


def weekly_path(template: Path, sunday: date) -> Path:
    """Where this week's service is saved: next to the template, e.g. 'Morning, 29 November 2026.osz'."""
    label = service_label(template)
    return Path(template).with_name(f'{label}, {sunday:%d %B %Y}{Path(template).suffix or ".osz"}')


def service_name(path: Optional[Path]) -> Optional[str]:
    """
    Which service a file is for: "Morning" for "Morning Service Template.osz" and for the weekly
    "Morning, 29 November 2026.osz". None for anything else.
    """
    if not path:
        return None
    label = service_label(path)
    if label:
        return label
    stem = Path(path).stem
    if ',' in stem:
        name, rest = stem.split(',', 1)
        from .folders import find_date
        if name.strip() and find_date(rest):
            return name.strip()
    return None

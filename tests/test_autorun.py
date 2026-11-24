from datetime import date
from pathlib import Path

from sunday_prep.lib.autorun import service_label, weekly_path


def test_templates_are_recognised():
    assert service_label(Path('/x/Morning Service Template.osz')) == 'Morning'
    assert service_label(Path('/x/Afternoon Service Template.osz')) == 'Afternoon'
    assert service_label(Path('/x/afternoon service template.oszl')) == 'afternoon'
    assert service_label(Path('/x/Youth Template.osz')) == 'Youth'
    assert service_label(Path('/x/Morning, 29 November 2026.osz')) is None
    assert service_label(Path('/x/Template.osz')) is None
    assert service_label(Path('/x/Templates for later.osz')) is None
    assert service_label(None) is None


def test_weekly_file_name():
    sunday = date(2026, 11, 29)
    assert weekly_path(Path('/x/Morning Service Template.osz'), sunday) == Path('/x/Morning, 29 November 2026.osz')
    assert weekly_path(Path('/x/Afternoon Service Template.osz'), date(2026, 12, 6)).name == \
        'Afternoon, 06 December 2026.osz'
    # The weekly file is never a template itself, so opening it doesn't trigger preparing again
    assert service_label(weekly_path(Path('/x/Morning Service Template.osz'), sunday)) is None


def test_service_name_from_template_and_weekly_files():
    from sunday_prep.lib.autorun import service_name
    assert service_name(Path('/x/Morning Service Template.osz')) == 'Morning'
    assert service_name(Path('/x/Afternoon, 29 November 2026.osz')) == 'Afternoon'
    assert service_name(Path('/x/Christmas, carols.osz')) is None
    assert service_name(Path('/x/Untitled.osz')) is None
    assert service_name(None) is None

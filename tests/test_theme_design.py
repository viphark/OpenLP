import json

import pytest

from sunday_prep.lib import claude, theme_design

FONTS = {'everywhere': ['Inter'], 'khmer': ['Kantumruy Pro', 'Hanuman'], 'installed': ['Georgia']}


def test_motion_is_kept_in_range():
    motion = theme_design.clean_motion({
        'colors': ['#112233', 'red', '#445566'], 'angle': 900, 'seconds': 500, 'vignette': 'x',
        'layers': [{'kind': 'glow', 'opacity': 400, 'count': 9999, 'speed': 2.4}, {'kind': 'explosion'}, 'rubbish']})
    assert motion['colors'] == ['#112233', '#445566']
    assert (motion['angle'], motion['seconds'], motion['vignette']) == (360, 30, 30)
    assert len(motion['layers']) == 1
    assert (motion['layers'][0]['opacity'], motion['layers'][0]['count'], motion['layers'][0]['speed']) == (100, 120, 2)
    assert theme_design.clean_motion(json.dumps(motion)) == motion  # as it is kept in the theme's file
    for nothing in (None, '', 'not json', []):
        assert theme_design.clean_motion(nothing) is None


@pytest.mark.parametrize('bad', [
    '<svg><script>alert(1)</script></svg>', '<svg onload="x()"></svg>', '<svg><image href="http://x/y.png"/></svg>',
    '<svg><a href="https://x"/></svg>', '<svg><path fill="url(http://x)"/></svg>', '<svg><foreignObject/></svg>',
    '<html></html>', '<svg>' + 'x' * 50000 + '</svg>', '<svg><style>@import "x"</style></svg>'])
def test_drawings_that_run_or_load_anything_are_left_out(bad):
    assert theme_design.clean_art(bad) == ''


def test_plain_drawing_with_a_gradient_is_kept():
    art = theme_design.clean_art('<svg viewBox="0 0 1920 1080"><defs><linearGradient id="a"/></defs>'
                                 '<path fill="url(#a)" d="M0 0"/></svg>')
    assert 'url(#a)' in art and 'xmlns="http://www.w3.org/2000/svg"' in art


def test_area_and_fonts():
    assert theme_design.clean_area({'x': 0, 'y': 0, 'w': 100, 'h': 90}) is None  # the whole screen, as usual
    assert theme_design.clean_area({'x': 50, 'y': 60, 'w': 90, 'h': 90}) == {'x': 50, 'y': 60, 'w': 50, 'h': 40}
    assert theme_design.join_fonts('Inter', 'Hanuman') == 'Inter, Hanuman'
    assert theme_design.join_fonts('Inter', '"; x') == 'Inter'
    assert theme_design.split_fonts('Inter, Hanuman') == ('Inter', 'Hanuman')
    assert theme_design.split_fonts('Arial') == ('Arial', '')


def test_design_needs_a_known_background():
    with pytest.raises(ValueError):
        theme_design.clean_design({'background': 'hologram'})
    clean = theme_design.clean_design({'background': 'solid', 'font': 'Arial', 'khmer_font': 'Hanuman', 'dim': 500,
                                       'motion': {'colors': ['#112233']}})
    assert clean['fields']['font'] == 'Arial, Hanuman' and clean['dim'] == 90 and clean['motion'] is None


@pytest.mark.parametrize('name', ['', '  ', '..', '/', '-1'])
def test_names_that_cannot_be_folders(name):
    with pytest.raises(ValueError):
        theme_design.clean_name(name)


def test_name_is_made_safe():
    assert theme_design.clean_name(' ../Easter: "Dawn" ') == 'Easter Dawn'


def test_claude_answer_is_never_taken_at_its_word():
    out = theme_design.tidy_answer({'name': 'X' * 200, 'font': 'Missing', 'khmer_font': 'Missing', 'color': 'gold',
                                    'size': 4000, 'align': 'left', 'valign': 'bottom', 'background': 'motion',
                                    'area': {'x': 5, 'y': 50, 'w': 90, 'h': 50}, 'motion': None}, FONTS)
    assert (out['font'], out['khmer_font'], out['color'], out['size']) == ('Inter', 'Kantumruy Pro', '#FFFFFF', 140)
    assert (out['align'], out['valign'], len(out['name'])) == (0, 2, 60)
    assert out['area'] == {'x': 5, 'y': 50, 'w': 90, 'h': 40}  # clear of the song credits
    assert out['motion']['style'] == 'custom'
    assert theme_design.tidy_answer({'background': 'motion'}, FONTS, own='video')['background'] == 'video'


def test_asking_claude(monkeypatch):
    seen = {}

    def call(key, system, content, **more):
        seen.update(system=system, content=content, **more)
        return {'designs': [{'name': str(n)} for n in range(5)]}
    monkeypatch.setattr(claude, 'call', call)
    assert len(theme_design.ask_claude('k', 'calm blue', font_list=FONTS)) == 3
    assert 'moving background' in seen['system'] and len(seen['content']) == 1
    still = 'data:image/jpeg;base64,/9j/'
    assert len(theme_design.ask_claude('k', 'warmer', {'name': 'A', 'secret': 1}, 'image', still, FONTS)) == 1
    assert seen['content'][0]['type'] == 'image' and 'secret' not in seen['content'][1]['text']
    with pytest.raises(claude.ClaudeError):
        theme_design.ask_claude('k', ' ', font_list=FONTS)

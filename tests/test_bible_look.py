"""The Bible look: short version names, safe looks, and the slide text OpenLP keeps (no OpenLP needed)."""
from sunday_prep.lib import bible_look as b
from sunday_prep.lib.live_api import bible_reference


def test_known_versions_shortened():
    assert b.guess_abbreviation('ESV', 'English Standard Version, Public Domain') == 'ESV'
    assert b.guess_abbreviation('Khmer Standard Version') == 'KSV'
    assert b.guess_abbreviation('Khmer Christian Bible') == 'KCB'
    assert b.guess_abbreviation('New International Version (NIV)') == 'NIV'
    assert b.guess_abbreviation('World English Bible') == 'WEB'


def test_unknown_versions_get_initials():
    assert b.guess_abbreviation('Biblia Reina Valera 1960') == 'BRV1960'
    assert b.guess_abbreviation('KJV') == 'KJV'


def test_look_is_cleaned():
    look = b.clean_look({'size': '999', 'align': 'sideways', 'en_font': "x';}<b>", 'color': 'red', 'caps': 1,
                         'unknown': 5})
    assert look['size'] == 120
    assert look['align'] == 'center'
    assert look['en_font'] == 'Inter'
    assert look['color'] == '#ffffff'
    assert look['caps'] is True
    assert 'unknown' not in look


def test_slide_text_tags_and_khmer_digits():
    look = b.clean_look({})
    slide = {'blocks': [{'lang': 'en', 'text': '[[12]] So <b>{x}</b> [[13]] No'},
                        {'lang': 'km', 'text': '[[12]] ដូច្នេះ'}]}
    text = b.slide_text(slide, 'side', '1 Cor 10:12', look)
    assert text.startswith('{albs}{alen}{aln}12{/aln} So &lt;b&gt;(x)&lt;/b&gt;')
    assert '{alkm}{aln}១២{/aln} ដូច្នេះ {/alkm}' in text
    assert text.endswith('{alref}1 Cor 10:12{/alref}{/albs}')
    assert b.slide_text(slide, 'stacked', None, look).startswith('{alb}')


def test_tags_carry_the_fonts():
    tags = b.tag_html(b.clean_look({'km_font': 'Hanuman', 'caps': True}))
    assert "'Inter'" in tags['alen'][0] and 'uppercase' in tags['alen'][0]
    assert "'Hanuman'" in tags['alkm'][0]
    assert 'display:flex' in tags['albs'][0]


def test_khmer_text_detected():
    assert b.is_khmer('ព្រះបន្ទូលសាកល្បងរបស់ John 1:1.')
    assert not b.is_khmer('In the beginning was the Word')


def test_reference():
    assert bible_reference('1 Corinthians', 10, [12, 13, 14, 16]) == '1 Corinthians 10:12–14, 16'


def test_edited_slides_cleaned():
    slides = b.clean_slides([{'blocks': [{'lang': 'km', 'text': ' x '}, {'lang': 'fr', 'text': 'y'}, {'text': ''}]},
                             {'blocks': []}])
    assert slides == [{'blocks': [{'lang': 'km', 'text': 'x'}, {'lang': 'en', 'text': 'y'}]}]

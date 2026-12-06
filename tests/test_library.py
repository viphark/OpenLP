from sunday_prep.lib import library


def test_song_folder_path_nests_with_separator():
    assert library.song_folder_path('', 'Christmas') == 'Christmas'
    assert library.song_folder_path('Christmas', 'Carols') == 'Christmas / Carols'
    assert library.song_folder_path('Christmas / Carols', ' Khmer   2026 ') == 'Christmas / Carols / Khmer 2026'


def test_song_folder_name_cannot_smuggle_a_separator():
    assert library.song_folder_path('', 'A / B') == 'A B'
    assert library.song_folder_path('', '   ') == ''


def test_clean_name_limits_length_and_slashes():
    assert library.clean_name('a\\b/c') == 'a b c'
    assert len(library.clean_name('x' * 300)) == library.MAX_NAME

import pytest

from pdf2rows.profile import (
    DEFAULT_PROFILE,
    Profile,
    ProfileError,
    find_profile,
    list_profiles,
    load_profile,
    profile_to_toml,
    save_profile,
)


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_default_profile_is_generic():
    assert DEFAULT_PROFILE.name == "default"
    assert DEFAULT_PROFILE.subject == "技術書"
    assert DEFAULT_PROFILE.extra_rules == () and DEFAULT_PROFILE.glossary_path is None


def test_retired_settings_in_an_old_profile_file_are_ignored(tmp_path):
    # 以前の版の `profile new` が書いた項目。同梱の用語集・お手本は外したので、読み飛ばす
    path = write(tmp_path / "old.toml", 'title = "Old"\nuse_default_glossary = true\nuse_examples = false\n')
    assert load_profile(path).title == "Old"


def test_a_profile_file_only_needs_the_values_that_differ_from_the_default(tmp_path):
    path = write(tmp_path / "sicp.toml", 'title = "SICP"\nheading_font = "Times-Bold"\n')

    profile = load_profile(path)

    assert profile.name == "sicp"  # 名前を省略したらファイル名
    assert profile.title == "SICP"
    assert profile.heading_font == "Times-Bold"
    assert profile.code_min_x0 == DEFAULT_PROFILE.code_min_x0


def test_a_misspelled_key_is_an_error_rather_than_silently_ignored(tmp_path):
    path = write(tmp_path / "x.toml", 'title = "X"\nheading_fnot = "Times-Bold"\n')

    with pytest.raises(ProfileError, match="heading_fnot"):
        load_profile(path)


def test_a_value_of_the_wrong_type_is_an_error(tmp_path):
    path = write(tmp_path / "x.toml", 'title = "X"\ncode_min_x0 = "広い"\n')

    with pytest.raises(ProfileError, match="code_min_x0"):
        load_profile(path)


def test_an_invalid_regular_expression_is_an_error(tmp_path):
    path = write(tmp_path / "x.toml", 'title = "X"\nboilerplate = ["(unclosed"]\n')

    with pytest.raises(ProfileError, match="boilerplate"):
        load_profile(path)


def test_glossary_path_is_relative_to_the_profile_file(tmp_path):
    path = write(tmp_path / "x.toml", 'title = "X"\nglossary = "x_terms.txt"\n')

    assert load_profile(path).glossary_path == tmp_path / "x_terms.txt"


def test_saved_profile_loads_back_identically(tmp_path):
    original = Profile(name="b", title='A "quoted" 本', mono_font_keywords=("Mono", "Code"),
                       boilerplate=(r"^©\s*\d{4}",), subject="数学書", extra_rules=("式は残す",))

    path = save_profile(original, tmp_path)

    assert path == tmp_path / "b.toml"
    assert load_profile(path) == original


def test_toml_text_has_every_setting_so_the_user_can_edit_it():
    text = profile_to_toml(DEFAULT_PROFILE)
    for key in ("title", "furniture_font", "furniture_max_size", "heading_font", "mono_font_keywords",
                "code_min_x0", "marker_max_size", "boilerplate", "paragraph_gap_ratio", "subject", "code_result_marker"):
        assert key in text


def test_profile_is_found_by_name_then_by_title_ignoring_case(tmp_path):
    save_profile(Profile(name="tpl", title="Types and Programming Languages"), tmp_path)
    save_profile(Profile(name="sicp", title="Structure and Interpretation of Computer Programs"), tmp_path)

    assert find_profile("sicp", [tmp_path]).name == "sicp"
    assert find_profile("types and programming languages", [tmp_path]).name == "tpl"
    assert find_profile("interpretation", [tmp_path]).name == "sicp"  # タイトルの一部でもよい


def test_profile_is_found_by_file_path(tmp_path):
    path = save_profile(Profile(name="sicp", title="SICP"), tmp_path)

    assert find_profile(str(path), []).name == "sicp"


def test_earlier_directory_wins_so_the_users_profile_overrides_the_bundled_one(tmp_path):
    mine, bundled = tmp_path / "mine", tmp_path / "bundled"
    mine.mkdir(), bundled.mkdir()
    save_profile(Profile(name="pcl", title="PCL (自分用)"), mine)
    save_profile(Profile(name="pcl", title="PCL (同梱)"), bundled)

    assert find_profile("pcl", [mine, bundled]).title == "PCL (自分用)"


def test_unknown_or_ambiguous_names_list_what_exists(tmp_path):
    save_profile(Profile(name="a", title="Lisp Book One"), tmp_path)
    save_profile(Profile(name="b", title="Lisp Book Two"), tmp_path)

    with pytest.raises(ProfileError, match="見つかりません") as e:
        find_profile("rust", [tmp_path])
    assert "Lisp Book One" in str(e.value)
    with pytest.raises(ProfileError, match="複数"):
        find_profile("lisp book", [tmp_path])


def test_list_profiles_skips_a_broken_file_but_reports_it(tmp_path):
    save_profile(Profile(name="ok", title="OK"), tmp_path)
    write(tmp_path / "broken.toml", "title = ")

    found, broken = list_profiles([tmp_path])

    assert [p.name for p in found] == ["ok"]
    assert [path.name for path, _ in broken] == ["broken.toml"]


def test_footnotes_per_page_is_off_by_default_and_can_be_turned_on_in_the_file(tmp_path):
    assert DEFAULT_PROFILE.footnotes_per_page is False
    path = tmp_path / "b.toml"
    write(path, 'title = "B"\nfootnotes_per_page = true\n')
    assert load_profile(path).footnotes_per_page is True
    assert "footnotes_per_page" in profile_to_toml(DEFAULT_PROFILE)


def test_code_result_marker_is_empty_unless_the_book_sets_one(tmp_path):
    assert DEFAULT_PROFILE.code_result_marker == ""
    path = tmp_path / "b.toml"
    write(path, 'title = "B"\n')
    assert load_profile(path).code_result_marker == ""
    write(path, 'title = "B"\ncode_result_marker = "=>"\n')
    assert load_profile(path).code_result_marker == "=>"


def test_a_name_that_differs_from_the_file_name_is_an_error_because_lookup_would_fail(tmp_path):
    path = tmp_path / "sicp2.toml"
    write(path, 'title = "S"\nname = "sicp"\n')
    with pytest.raises(ProfileError, match="sicp2"):
        load_profile(path)

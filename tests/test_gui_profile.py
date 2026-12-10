"""GUIの「本の設定」タブの中身(入力欄 ⇔ 設定)のテスト。窓は出さない。"""
from dataclasses import replace

import pytest

from pdf2rows.gui_commands import FormError, build_inspect_args
from pdf2rows.gui_profile import (
    FIELDS, blank_fields, fields_to_profile, profile_to_fields, save_fields,
)
from pdf2rows.profile import DEFAULT_PROFILE, Profile, load_profile


def filled(**changes):
    fields = blank_fields()
    fields.update(name="sicp", title="SICP")
    fields.update(changes)
    return fields


def test_every_setting_of_a_profile_has_an_input_field():
    keys = {f.key for f in FIELDS}
    assert keys == set(Profile.__dataclass_fields__)


def test_blank_fields_start_from_the_default_values_with_an_empty_name():
    fields = blank_fields()
    assert fields["name"] == "" and fields["title"] == ""
    assert fields["heading_font"] == DEFAULT_PROFILE.heading_font
    assert fields["mono_font_keywords"] == "Gothic, Mono, Courier"
    assert fields["footnotes_per_page"] is False


def test_fields_become_a_profile(tmp_path):
    profile = fields_to_profile(filled(
        heading_font="Times-Bold", code_min_x0="60", mono_font_keywords="Mono, , Code ",
        boilerplate="^©\n\n^All rights", extra_rules="式は残す。\n", footnotes_per_page=True,
        subject="計算機科学の教科書", code_result_marker="=>"), tmp_path)
    assert profile.heading_font == "Times-Bold"
    assert profile.code_min_x0 == 60.0
    assert profile.mono_font_keywords == ("Mono", "Code")  # 空の項目は捨てる
    assert profile.boilerplate == ("^©", "^All rights")
    assert profile.extra_rules == ("式は残す。",)
    assert profile.footnotes_per_page is True
    assert profile.glossary_path is None


def test_empty_title_falls_back_to_the_name(tmp_path):
    assert fields_to_profile(filled(title=" "), tmp_path).title == "sicp"


@pytest.mark.parametrize("changes,word", [
    ({"name": ""}, "名前"),
    ({"name": "a/b"}, "名前"),
    ({"code_min_x0": "abc"}, "コードの左端"),
    ({"furniture_max_size": "-1"}, "ヘッダー"),
    ({"boilerplate": "([unclosed"}, "正規表現"),
    ({"glossary_path": "ない.txt"}, "用語集"),
])
def test_bad_input_is_explained(tmp_path, changes, word):
    with pytest.raises(FormError, match=word):
        fields_to_profile(filled(**changes), tmp_path)


def test_save_writes_a_file_that_loads_back(tmp_path):
    (tmp_path / "terms.txt").write_text("theorem = 定理\n", encoding="utf-8")
    path = save_fields(filled(glossary_path="terms.txt", subject="数学書"), tmp_path)
    loaded = load_profile(path)
    assert path == tmp_path / "sicp.toml"
    assert loaded.subject == "数学書"
    assert loaded.glossary_path == tmp_path / "terms.txt"  # 設定ファイルからの相対パスで書く
    assert '"terms.txt"' in path.read_text(encoding="utf-8")


def test_save_refuses_to_replace_another_file_unless_allowed(tmp_path):
    save_fields(filled(title="A"), tmp_path)
    with pytest.raises(FileExistsError):
        save_fields(filled(title="B"), tmp_path)
    save_fields(filled(title="B"), tmp_path, overwrite=True)
    assert load_profile(tmp_path / "sicp.toml").title == "B"


def test_profile_round_trips_through_the_fields(tmp_path):
    (tmp_path / "terms.txt").write_text("", encoding="utf-8")
    original = replace(DEFAULT_PROFILE, name="b", title="Book", boilerplate=("^©", "^x"),
                       extra_rules=("r1", "r2"), glossary_path=tmp_path / "terms.txt", footnotes_per_page=True)
    fields = profile_to_fields(original, tmp_path)
    assert fields["glossary_path"] == "terms.txt"  # 同じフォルダの用語集は、ファイル名だけで見せる
    assert fields["boilerplate"] == "^©\n^x"
    assert fields_to_profile(fields, tmp_path) == replace(original, glossary_path=tmp_path / "terms.txt")


def test_a_glossary_elsewhere_is_shown_as_a_full_path(tmp_path):
    other = tmp_path / "elsewhere" / "g.txt"
    other.parent.mkdir()
    other.write_text("", encoding="utf-8")
    fields = profile_to_fields(replace(DEFAULT_PROFILE, glossary_path=other), tmp_path / "profiles")
    assert fields["glossary_path"] == str(other)


def test_inspect_args(tmp_path):
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"x")
    assert build_inspect_args(str(pdf)) == ["profile", "inspect", str(pdf)]
    with pytest.raises(FormError, match="PDF"):
        build_inspect_args("")


def test_a_glossary_in_the_glossaries_folder_is_written_relative_to_the_profile(tmp_path):
    # profiles/ と glossaries/ は、どちらも作業フォルダの中に並ぶ
    profiles, glossaries = tmp_path / "profiles", tmp_path / "glossaries"
    profiles.mkdir(), glossaries.mkdir()
    (glossaries / "math.txt").write_text("theorem = 定理\n", encoding="utf-8")
    path = save_fields(filled(glossary_path=str(glossaries / "math.txt")), profiles)
    assert '"../glossaries/math.txt"' in path.read_text(encoding="utf-8")  # フォルダごと移しても読める
    assert load_profile(path).glossary_path.resolve() == (glossaries / "math.txt").resolve()
    assert profile_to_fields(load_profile(path), profiles)["glossary_path"] == "../glossaries/math.txt"


def test_glossaries_folder_is_next_to_profiles(tmp_path, monkeypatch):
    from pdf2rows.profile import glossaries_dir, user_profiles_dir
    monkeypatch.chdir(tmp_path)
    assert glossaries_dir() == tmp_path / "glossaries"
    assert glossaries_dir().parent == user_profiles_dir().parent

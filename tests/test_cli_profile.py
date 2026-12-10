
import pytest

from pdf2rows import cli
from pdf2rows.export import read_profile_name, write_xlsx
from pdf2rows.model import Row
from pdf2rows.profile import Profile, load_profile, save_profile


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """作業フォルダを空の一時フォルダにする(自分用の profiles/ はここに作られる)。"""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_profile_new_creates_an_editable_file(workdir, capsys):
    assert cli.main(["profile", "new", "sicp", "--title", "Structure and Interpretation of Computer Programs"]) == 0

    saved = load_profile(workdir / "profiles" / "sicp.toml")
    assert saved.title.startswith("Structure")
    assert saved.subject == "技術書" and saved.extra_rules == ()
    assert "inspect" in capsys.readouterr().out  # 次にやることを案内する


def test_profile_new_refuses_to_overwrite_unless_forced(workdir, capsys):
    cli.main(["profile", "new", "sicp", "--title", "A"])

    assert cli.main(["profile", "new", "sicp", "--title", "B"]) == 1
    assert load_profile(workdir / "profiles" / "sicp.toml").title == "A"
    assert cli.main(["profile", "new", "sicp", "--title", "B", "--force"]) == 0
    assert load_profile(workdir / "profiles" / "sicp.toml").title == "B"


def test_profile_list_shows_own_profiles(workdir, capsys):
    cli.main(["profile", "new", "sicp", "--title", "SICP"])
    capsys.readouterr()

    assert cli.main(["profile", "list"]) == 0

    out = capsys.readouterr().out
    assert "sicp" in out and "SICP" in out


class Recorder:
    """translate に渡されたプロンプトを記録する偽のクライアント。"""
    sent: list = []

    def __init__(self, model, host, **kwargs):
        pass

    def chat(self, messages, schema):
        Recorder.sent.append(messages)
        return '{"translation": "訳です。", "notes": "注"}'


def test_translate_uses_the_profile_recorded_in_the_table(workdir, monkeypatch):
    save_profile(Profile(name="math", title="Math Book", subject="数学の教科書"), workdir / "profiles")
    src = workdir / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "A group is a set.")], [], src, profile=load_profile(workdir / "profiles" / "math.toml"))
    Recorder.sent = []
    monkeypatch.setattr(cli, "OllamaClient", Recorder)

    assert cli.main(["translate", str(src), "--model", "m", "-o", str(workdir / "o.xlsx")]) == 0

    system = Recorder.sent[0][0]["content"]
    assert "数学の教科書" in system
    assert len(Recorder.sent[0]) == 2  # 指示と訳す対象だけ


def test_translate_option_overrides_the_recorded_profile(workdir, monkeypatch):
    save_profile(Profile(name="math", title="Math Book", subject="数学の教科書"), workdir / "profiles")
    save_profile(Profile(name="chem", title="Chem Book", subject="化学の教科書"), workdir / "profiles")
    src = workdir / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "An atom.")], [], src, profile=load_profile(workdir / "profiles" / "math.toml"))
    Recorder.sent = []
    monkeypatch.setattr(cli, "OllamaClient", Recorder)

    cli.main(["translate", str(src), "--model", "m", "--profile", "chem", "-o", str(workdir / "o.xlsx")])

    assert "化学の教科書" in Recorder.sent[0][0]["content"]


def test_a_table_without_a_record_falls_back_to_the_generic_default(workdir, monkeypatch):
    src = workdir / "old.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)  # 記録なし(以前に作った表)
    Recorder.sent = []
    monkeypatch.setattr(cli, "OllamaClient", Recorder)

    assert cli.main(["translate", str(src), "--model", "m", "-o", str(workdir / "o.xlsx")]) == 0

    assert "技術書の英文" in Recorder.sent[0][0]["content"]


def test_translate_reports_a_missing_recorded_profile_with_the_way_out(workdir, monkeypatch, capsys):
    src = workdir / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "x")], [], src, profile=Profile(name="lost", title="Lost Book"))
    monkeypatch.setattr(cli, "OllamaClient", Recorder)

    assert cli.main(["translate", str(src), "--model", "m", "-o", str(workdir / "o.xlsx")]) == 1

    err = capsys.readouterr().err
    assert "lost" in err and "--profile" in err


# --- ファイル名の打ち間違い: 長いエラー(トレースバック)でなく、分かりやすい案内を出す ---
def test_translate_with_a_missing_table_explains_instead_of_crashing(workdir, capsys):
    assert cli.main(["translate", "ない.xlsx", "--model", "m"]) == 1

    err = capsys.readouterr().err
    assert "見つかりません" in err and "ない.xlsx" in err and str(workdir) in err  # 今いるフォルダも示す


def test_extract_with_a_missing_pdf_explains_instead_of_crashing(workdir, capsys):
    assert cli.main(["ない.pdf", "-o", str(workdir / "out.xlsx")]) == 1

    err = capsys.readouterr().err
    assert "見つかりません" in err and "ない.pdf" in err
    assert not (workdir / "out.xlsx").exists()

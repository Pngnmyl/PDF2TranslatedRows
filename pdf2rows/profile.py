"""本ごとの「取り込み設定」(プロフィール)。

PDFの見た目(フォント・文字サイズ・位置)と、翻訳の題材(用語集・お手本・追加の指示)は本によって違う。
それらを1つのTOMLファイルにまとめ、本のタイトルで呼び出せるようにする。

- 設定ファイルには、既定値と違う項目だけ書けばよい
- 項目名の打ち間違いは、黙って無視せずエラーにする(設定が効いていないことに気づけるように)
- 探す場所は「作業フォルダの profiles/」→「同梱の pdf2rows/profiles/」の順。自分用が同梱を上書きする
- 設定を指定しないときは、汎用の既定値(DEFAULT_PROFILE)を使う
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

try:
    import tomllib  # Python 3.11 以降は標準
except ModuleNotFoundError:  # Python 3.10 以前は同じ作者の tomli が同じ使い方で読める
    try:
        import tomli as tomllib
    except ModuleNotFoundError as e:
        raise ModuleNotFoundError(
            "設定ファイル(TOML)を読むために tomli が必要です。次を実行してください: pip install tomli") from e


class ProfileError(Exception):
    pass


@dataclass(frozen=True)
class Profile:
    name: str
    title: str
    # --- PDFの読み取り(classify.py / blocks.py が使う) ---
    furniture_font: str = "Arial"  # ヘッダー・フッターのフォント名(部分一致)
    furniture_max_size: float = 9.0  # これより小さいときだけヘッダー・フッターとみなす
    heading_font: str = "Arial-Bold"  # 見出しのフォント名(部分一致)
    mono_font_keywords: tuple[str, ...] = ("Gothic", "Mono", "Courier")  # コードの等幅フォントに含まれる語
    code_min_x0: float = 45.0  # コードとみなす左端位置の下限(本文の左端より右に置く)
    marker_max_size: float = 9.5  # 脚注番号の行とみなす文字サイズの上限
    boilerplate: tuple[str, ...] = (r"^Copyright©",)  # 表に含めない定型文の正規表現
    paragraph_gap_ratio: float = 2.0  # 行間が文字サイズのこの倍数を超えたら段落を分ける
    footnotes_per_page: bool = False  # 脚注が各ページの下にある本なら true(次のページの先頭で本文に戻る)。章末・巻末にまとまる本は false
    # --- 翻訳(prompts.py / glossary.py が使う) ---
    glossary_path: Path | None = None  # 追加の用語集ファイル(プロフィールのファイルからの相対パス)
    subject: str = "技術書"  # 「〜の英文を訳す」の題材
    extra_rules: tuple[str, ...] = ()  # プロンプトに足す指示(1項目1行)
    code_result_marker: str = ""  # コードの中で「右側が評価結果」を表す記号(例: ==>)。無い本は空


# --profile を指定せず、表にも設定の記録が無いときに使う、汎用の既定値。
# 読み取りの数値は出発点にすぎないので、本ごとに `profile new` で設定を作って合わせる
DEFAULT_PROFILE = Profile(name="default", title="汎用の既定値")

# TOMLのキー名 → (Profileの項目名, 型)
_KEYS = {
    "name": ("name", str),
    "title": ("title", str),
    "furniture_font": ("furniture_font", str),
    "furniture_max_size": ("furniture_max_size", float),
    "heading_font": ("heading_font", str),
    "mono_font_keywords": ("mono_font_keywords", list),
    "code_min_x0": ("code_min_x0", float),
    "marker_max_size": ("marker_max_size", float),
    "boilerplate": ("boilerplate", list),
    "paragraph_gap_ratio": ("paragraph_gap_ratio", float),
    "footnotes_per_page": ("footnotes_per_page", bool),
    "glossary": ("glossary_path", str),
    "subject": ("subject", str),
    "extra_rules": ("extra_rules", list),
    "code_result_marker": ("code_result_marker", str),
}

# 以前の版にあった項目。同梱の用語集とお手本は外したので、書いてあっても読み飛ばす(古い設定ファイルをそのまま使えるように)
_RETIRED_KEYS = ("use_default_glossary", "use_examples")


def load_profile(path: str | Path) -> Profile:
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ProfileError(f"プロフィールを読めません: {path} ({e})") from e

    values: dict = {}
    for key, raw in data.items():
        if key in _RETIRED_KEYS:
            continue
        if key not in _KEYS:
            raise ProfileError(f"{path.name}: 知らない項目 {key!r} があります(打ち間違いではありませんか)。使える項目: {', '.join(_KEYS)}")
        attr, kind = _KEYS[key]
        values[attr] = _check(path, key, raw, kind)

    if values.get("name", path.stem) != path.stem:
        # 表には名前が記録され、後でその名前のファイルを探す。ファイル名と違うと見つけられなくなる
        raise ProfileError(f"{path.name}: name = {values['name']!r} はファイル名({path.stem})と同じにしてください。")
    values.setdefault("name", path.stem)
    values.setdefault("title", values["name"])
    if "glossary_path" in values:
        values["glossary_path"] = path.parent / values["glossary_path"]  # 絶対パスならそのまま
    for key in ("mono_font_keywords", "boilerplate", "extra_rules"):
        if key in values:
            values[key] = tuple(values[key])
    for pattern in values.get("boilerplate", ()):
        try:
            re.compile(pattern)
        except re.error as e:
            raise ProfileError(f"{path.name}: boilerplate の正規表現が正しくありません: {pattern!r} ({e})") from e
    return Profile(**values)


def _check(path: Path, key: str, raw, kind):
    ok = (
        (kind is float and isinstance(raw, (int, float)) and not isinstance(raw, bool))
        or (kind is list and isinstance(raw, list) and all(isinstance(x, str) for x in raw))
        or (kind in (str, bool) and isinstance(raw, kind))
    )
    if not ok:
        want = {str: "文字列", float: "数値", bool: "true/false", list: "文字列のリスト"}[kind]
        raise ProfileError(f"{path.name}: {key} は{want}で書いてください(今は {raw!r})")
    return float(raw) if kind is float else raw


def profile_to_toml(profile: Profile) -> str:
    """人が編集しやすいように、全項目を説明つきで書き出す。"""
    p = profile
    lines = [
        f"title = {_s(p.title)}",
        f"name = {_s(p.name)}",
        "",
        "# --- PDFの読み取り: `python -m pdf2rows profile inspect 本.pdf` で見えるフォントと位置に合わせる ---",
        f"furniture_font = {_s(p.furniture_font)}        # ヘッダー・フッターのフォント名(部分一致)",
        f"furniture_max_size = {p.furniture_max_size}        # これより小さい文字だけをヘッダー・フッターとみなす",
        f"heading_font = {_s(p.heading_font)}        # 見出しのフォント名(部分一致)",
        f"mono_font_keywords = {_l(p.mono_font_keywords)}        # コードの等幅フォント名に含まれる語",
        f"code_min_x0 = {p.code_min_x0}        # コードの左端位置の下限(本文の左端より右)",
        f"marker_max_size = {p.marker_max_size}        # 脚注番号の行とみなす文字サイズの上限",
        f"boilerplate = {_l(p.boilerplate)}        # 表に含めない定型文(正規表現)",
        f"paragraph_gap_ratio = {p.paragraph_gap_ratio}        # 行間が文字サイズのこの倍数を超えたら段落を分ける",
        f"footnotes_per_page = {_b(p.footnotes_per_page)}        # 脚注が各ページの下にある本は true。章末・巻末にまとまる本は false",
        "",
        "# --- 翻訳 ---",
        f"subject = {_s(p.subject)}        # 「〜の英文を訳す」の題材",
        f"extra_rules = {_l(p.extra_rules)}        # プロンプトに足す指示",
        f"code_result_marker = {_s(p.code_result_marker)}        # コードで「右側が評価結果」を表す記号(例: ==>)。無ければ空のまま",
    ]
    if p.glossary_path is not None:
        lines.append(f"glossary = {_s(str(p.glossary_path))}        # この本の用語集(「英語 = 日本語」の行)")
    return "\n".join(lines) + "\n"


def _s(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)  # TOMLの基本文字列として正しい


def _l(values) -> str:
    return "[" + ", ".join(_s(v) for v in values) + "]"


def _b(value: bool) -> str:
    return "true" if value else "false"


def save_profile(profile: Profile, directory: str | Path) -> Path:
    if not profile.name or any(c in profile.name for c in '/\\:*?"<>|'):
        raise ProfileError(f"プロフィール名に使えない文字があります: {profile.name!r}")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{profile.name}.toml"
    path.write_text(profile_to_toml(profile), encoding="utf-8")
    return path


def bundled_profiles_dir() -> Path:
    return Path(__file__).with_name("profiles")


def user_profiles_dir() -> Path:
    return Path.cwd() / "profiles"


def glossaries_dir() -> Path:
    """用語集ファイルを置くフォルダ(作業フォルダの glossaries/。profiles/ と並ぶ)。"""
    return Path.cwd() / "glossaries"


def search_dirs() -> list[Path]:
    return [user_profiles_dir(), bundled_profiles_dir()]


def list_profiles(dirs: list[Path]) -> tuple[list[Profile], list[tuple[Path, str]]]:
    """(読めたプロフィール, 読めなかったファイルと理由)。同じ名前は先のフォルダのものを採る。"""
    found: dict[str, Profile] = {}
    broken: list[tuple[Path, str]] = []
    for directory in dirs:
        for path in sorted(Path(directory).glob("*.toml")):
            try:
                profile = load_profile(path)
            except ProfileError as e:
                broken.append((path, str(e)))
                continue
            found.setdefault(profile.name, profile)
    return list(found.values()), broken


def find_profile(query: str, dirs: list[Path]) -> Profile:
    """名前、ファイルパス、本のタイトル(大小文字無視・一部でも可)のどれかで探す。"""
    if query.lower().endswith(".toml"):
        return load_profile(query)
    for directory in dirs:
        candidate = Path(directory) / f"{query}.toml"
        if candidate.is_file():
            return load_profile(candidate)

    profiles, _ = list_profiles(dirs)
    needle = query.casefold()
    hits = [p for p in profiles if p.title.casefold() == needle] or [p for p in profiles if needle in p.title.casefold()]
    if len(hits) == 1:
        return hits[0]
    known = "\n".join(f"  {p.name}: {p.title}" for p in profiles) or "  (なし)"
    if hits:
        names = ", ".join(p.name for p in hits)
        raise ProfileError(f"{query!r} に当てはまるプロフィールが複数あります({names})。名前で指定してください。")
    raise ProfileError(f"プロフィール {query!r} が見つかりません。登録済み:\n{known}")

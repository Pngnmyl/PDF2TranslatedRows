"""用語集。訳語のぶれを防ぐため、その文に出てくる語だけをプロンプトに入れる。"""
import re
from pathlib import Path

from pdf2rows.profile import Profile



def parse_glossary(text: str) -> dict[str, str]:
    """「英語 = 日本語」の行を辞書にする。空行と # で始まる行は無視する。"""
    terms: dict[str, str] = {}
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        english, japanese = raw.split("=", 1)
        terms[english.strip()] = japanese.strip()
    return terms


def load_glossary(path: str | Path | None) -> dict[str, str]:
    """用語集ファイルを読む。path が None なら空。"""
    return parse_glossary(Path(path).read_text(encoding="utf-8")) if path is not None else {}


def relevant_terms(glossary: dict[str, str], text: str) -> dict[str, str]:
    """text に出てくる用語だけを取り出す。単語の途中(listener の list)には反応しない。

    語頭だけを見るので、複数形・活用(parameters, evaluated)は拾う。
    """
    found = {}
    for english, japanese in glossary.items():
        if re.search(_term_pattern(english), text, re.IGNORECASE):
            found[english] = japanese
    return found


def _term_pattern(english: str) -> str:
    """用語と、その語尾変化(s/es/d/ed/ing、e で終わる語の -ing、y で終わる語の -ies/-ied)に合う正規表現。"""
    base = re.escape(english)
    forms = [base + r"(?:s|es|d|ed|ing)?"]
    if english.endswith("e"):
        forms.append(re.escape(english[:-1]) + "ing")  # evaluate → evaluating
    if english.endswith("y") and len(english) > 1 and english[-2] not in "aeiou":
        forms.append(re.escape(english[:-1]) + "(?:ies|ied)")  # body → bodies
    return r"\b(?:" + "|".join(forms) + r")\b"


def profile_glossary(profile: Profile, extra_path: str | Path | None = None) -> dict[str, str]:
    """本の用語集を作る。同じ英語があれば、コマンドラインの --glossary がプロフィールの用語集より優先する。"""
    terms = load_glossary(profile.glossary_path)
    if extra_path is not None:
        terms.update(parse_glossary(Path(extra_path).read_text(encoding="utf-8")))
    return terms

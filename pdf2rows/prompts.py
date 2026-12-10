"""LLMに渡すプロンプトを組み立てる。

指示は短くし、区分(見出し・本文・コード)ごとに変える。
題材・追加の指示・コードの評価結果の記号は、本ごとのプロフィールから入れる。
"""
from dataclasses import dataclass

from pdf2rows.glossary import relevant_terms
from pdf2rows.profile import DEFAULT_PROFILE, Profile

REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "translation": {"type": "string"},
        "notes": {"type": "string"},
    },
    "required": ["translation", "notes"],
}

# 文脈として渡す直前の文の最大文字数(長いコードで入力が膨らむのを防ぐ)
CONTEXT_MAX_CHARS = 300
FOOTNOTE_MAX_CHARS = 600

def _common(profile: Profile) -> str:
    """どの区分にも共通する指示。題材と追加の指示は本ごとのプロフィールから入れる。"""
    extra = "".join(rule + "\n" for rule in profile.extra_rules)
    return (
        f"あなたは英日翻訳者です。{profile.subject}の英文を、学習者向けに日本語へ訳し、短い解説を付けます。\n"
        '出力は {"translation": 和訳, "notes": 解説} のJSONだけです。\n'
        + extra
        + "notes は空にしない。ただし確信が持てないことは書かず、確かな内容だけを書く。\n"
    )


_KIND_RULES = {
    "text": "- translation: 「訳す対象」の文だけを、ですます調の自然な日本語に訳す。文を省略・追加しない。"
    "「直前の文」は文脈を理解するためのもので、訳さない。\n"
    "- 「用語集」にある語は、その訳語を使う。\n"
    "- notes: 重要な語句を2〜3個選び、「語句＝意味」の形で書く(例: the bulk of＝…の大部分)。"
    "構文の取り方や代名詞が指すものは、確信があるときだけ短く加える。",
    "heading": "- translation: 見出しを簡潔な名詞句に訳す。番号はそのまま残す。\n"
    "- notes: 見出しの中の用語を1文で説明する。",
    "code": "- translation: コードは訳さず、そのコードの動作と結果をですます調で簡潔に説明する。"
    "識別子はそのまま書く。{marker_rule}\n"
    "- notes: 評価の規則や注意点を1〜2文で書く。",
}


def system_message(kind: str, profile: Profile) -> str:
    rules = _KIND_RULES[kind]
    if kind == "code":
        # 「右側が評価結果」の記号は本ごとに違う(例: ==>)。無い本では、この一文を入れない
        marker_rule = f"「{profile.code_result_marker}」の右側は評価結果。" if profile.code_result_marker else ""
        rules = rules.replace("{marker_rule}", marker_rule)
    return _common(profile) + rules


@dataclass(frozen=True)
class Task:
    """LLMに訳させる1行。context は直前の行の (英文, 和訳またはNone)。"""

    number: int
    category: str
    text: str
    footnotes: tuple[str, ...] = ()
    context: tuple[tuple[str, str | None], ...] = ()


def kind_of(category: str) -> str:
    if category == "見出し":
        return "heading"
    if category and category.endswith("コード"):  # 区分が空の行は本文として扱う
        return "code"
    return "text"


def build_messages(task: Task, glossary: dict[str, str], profile: Profile = DEFAULT_PROFILE) -> list[dict]:
    kind = kind_of(task.category)
    messages = [{"role": "system", "content": system_message(kind, profile)}]
    messages.append({
        "role": "user",
        "content": _user_content(task.category, task.text, glossary, task.context, task.footnotes),
    })
    return messages


def _user_content(category: str, text: str, glossary: dict[str, str],
                  context: tuple[tuple[str, str | None], ...], footnotes: tuple[str, ...]) -> str:
    parts = [f"区分: {category}"]

    terms = relevant_terms(glossary, text)
    if terms:
        parts.append("【用語集】\n" + "\n".join(f"{en} = {ja}" for en, ja in terms.items()))
    if context:
        lines = []
        for english, japanese in context:
            lines.append(_clip(english, CONTEXT_MAX_CHARS) + (f"\n  → {_clip(japanese, CONTEXT_MAX_CHARS)}" if japanese else ""))
        parts.append("【直前の文】\n" + "\n".join(lines))
    if footnotes:
        parts.append("【この文に付いた脚注】\n" + "\n".join(_clip(f, FOOTNOTE_MAX_CHARS) for f in footnotes))
    parts.append("【訳す対象】\n" + text)
    return "\n\n".join(parts)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…"

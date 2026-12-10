"""コマンドライン。

  python -m pdf2rows 入力.pdf [--profile 本] [-o 出力.xlsx]   PDF → 表(英文だけ)
  python -m pdf2rows profile new|list|show|inspect          本ごとの取り込み設定(プロフィール)の管理
  python -m pdf2rows translate 表.xlsx --model モデル名   表の和訳・解説をローカルLLMで埋める
  python -m pdf2rows pick 表.xlsx --rows 198,234-236        手直しした行だけを別のスプレッドシートに取り出す
  python -m pdf2rows compare 表.xlsx --models A B --rows 100-120   複数モデルの出力を並べて比べる
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

from pdf2rows.compare import read_gold, run_models, write_comparison
from pdf2rows.export import read_profile_name, write_xlsx
from pdf2rows.glossary import profile_glossary
from pdf2rows.inspect_pdf import describe_lines, format_table
from pdf2rows.llm import DEFAULT_HOST, DEFAULT_NUM_CTX, DEFAULT_TIMEOUT, LlmError, OllamaClient
from pdf2rows.extract import extract_lines
from pdf2rows.pipeline import pdf_to_rows
from pdf2rows.profile import (DEFAULT_PROFILE, Profile, ProfileError, find_profile, list_profiles, profile_to_toml,
                              save_profile, search_dirs, user_profiles_dir)
from pdf2rows.pick import pick_rows
from pdf2rows.translate import WorkbookLocked, fill_workbook, format_duration, parse_row_spec

# 6GB VRAM でも4bit量子化で載る、日本語に比較的強い7Bクラス。実際の品質は手元で比べて選ぶ
DEFAULT_MODEL = "qwen2.5:7b-instruct"

_clock = time.monotonic  # テストで差し替えられるようにしてある


def default_output_path(pdf_path: Path) -> Path:
    return pdf_path.with_name(f"{pdf_path.stem}_rows.xlsx")


def default_translated_path(xlsx_path: Path) -> Path:
    return xlsx_path.with_name(f"{xlsx_path.stem}_translated.xlsx")


def make_streams_tolerant(*streams) -> None:
    """表示できない文字(cp932にない © など)で、画面や出力ファイルへの書き出しが落ちないようにする(? に置き換える)。

    Windowsで `> 結果.txt` のように流すと、出力はコンソールではなくcp932になり、PDFから出た文字で落ちる。
    """
    for stream in streams:
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):  # 差し替えられた出力など、設定できないものはそのまま
            pass


def same_file(a: Path | None, b: Path | None) -> bool:
    """同じファイルを指すか(書き方が違っても。まだ無いファイルは、場所と名前で比べる)。"""
    return a is not None and b is not None and a.resolve() == b.resolve()


def overwrite_message(output_label: str, output: Path | None, *protected: tuple[str, Path | None]) -> str | None:
    """出力先が、守るべきファイル(入力の表・PDFなど)と同じなら、断るメッセージを返す。上書きすると、元が失われるため。"""
    for label, path in protected:
        if same_file(output, path):
            return f"エラー: {output_label}({output})が、{label}と同じファイルです。上書きすると元のファイルが失われるので、別の名前にしてください。"
    return None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    make_streams_tolerant(sys.stdout, sys.stderr)
    if argv and argv[0] == "translate":
        return translate_main(argv[1:])
    if argv and argv[0] == "compare":
        return compare_main(argv[1:])
    if argv and argv[0] == "profile":
        return profile_main(argv[1:])
    if argv and argv[0] == "pick":
        return pick_main(argv[1:])
    return extract_main(argv)


def missing_file_message(label: str, path: Path | None) -> str | None:
    """path が指定されているのに存在しないとき、直し方つきのメッセージを返す(問題なければ None)。"""
    if path is None or path.exists():
        return None
    return (f"エラー: {label}が見つかりません: {path}\n現在のフォルダ: {Path.cwd()}\n"
            "ファイルをこのフォルダに置くか、フルパスで指定してください。")


def stale_resume_message(src: Path, output: Path) -> str | None:
    """続きから再開する翻訳済みの表が、入力の表より古いとき、案内を返す。

    PDFから表を作り直すと行の番号が振り直されるので、古い翻訳済みの表に続けると、訳が別の行に入ってしまう。
    """
    if output == src or not output.exists() or src.stat().st_mtime <= output.stat().st_mtime:
        return None
    return (f"注意: 入力の表({src.name})が、続きから再開する {output.name} より新しいです。\n"
            f"表を作り直したのなら、行の番号がずれている恐れがあります。最初からやり直すなら、{output.name} を削除するか、"
            "-o で別の名前を指定してください。")


ROWS_HELP = "行の指定(番号列)。例: 198 / 198-200 / 198,234,246-250"


def parse_rows_or_message(text: str | None):
    """(行の集合, エラーメッセージ)。書き方が正しくなければメッセージを返す。"""
    try:
        return parse_row_spec(text), None
    except ValueError as e:
        return None, f"エラー: --rows の書き方が正しくありません。{e}\n例: 198 / 198-200 / 198,234,246-250"


def _pick_and_report(src: Path, dst: Path, rows: frozenset[int], sheets: tuple[str, ...]) -> int:
    result = pick_rows(src, dst, rows, sheets)
    for key, number in result.missing:
        print(f"注意: {key} に番号 {number} の行はありません", file=sys.stderr)
    if not result.counts:
        print(f"エラー: 指定した行(番号 {', '.join(str(n) for n in sorted(rows))})が表に見つからず、何も書き出していません。",
              file=sys.stderr)
        return 1
    total = sum(result.counts.values())
    print(f"手直しした行 {total} 行だけを書き出しました → {dst}")
    return 0


def pick_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pdf2rows pick", description="手直しした行だけを別のスプレッドシート(xlsx)に取り出す")
    parser.add_argument("xlsx", type=Path, help="翻訳済みの表")
    parser.add_argument("--rows", required=True, help=ROWS_HELP)
    parser.add_argument("--sheet", choices=["body", "footnotes", "all"], default="body",
                        help="取り出すシート。all は本文と脚注に同じ番号を適用する")
    parser.add_argument("-o", "--output", type=Path, help="出力xlsx(省略時は *_pick.xlsx)")
    args = parser.parse_args(argv)

    if message := missing_file_message("入力の表", args.xlsx):
        print(message, file=sys.stderr)
        return 1
    rows, error = parse_rows_or_message(args.rows)
    if error:
        print(error, file=sys.stderr)
        return 1
    sheets = ("body", "footnotes") if args.sheet == "all" else (args.sheet,)
    output = args.output or args.xlsx.with_name(f"{args.xlsx.stem}_pick.xlsx")
    if message := overwrite_message("出力", output, ("入力の表", args.xlsx)):
        print(message, file=sys.stderr)
        return 1
    return _pick_and_report(args.xlsx, output, rows, sheets)


PROFILE_HELP = "本の設定(プロフィール)。名前・タイトル(一部でも可)・.tomlのパスで指定。`profile list` で一覧"


def resolve_profile(explicit: str | None, xlsx: Path | None = None) -> Profile:
    """使うプロフィールを決める。優先順位は --profile > 表に記録された設定 > 汎用の既定値。"""
    if explicit:
        return find_profile(explicit, search_dirs())
    recorded = read_profile_name(xlsx) if xlsx is not None else None
    if recorded:
        try:
            return find_profile(recorded, search_dirs())
        except ProfileError as e:
            raise ProfileError(
                f"この表は設定「{recorded}」で作られましたが、その設定ファイルが見つかりません。\n"
                f"同じ名前のファイルを profiles フォルダに置くか、--profile で別の設定を指定してください。\n{e}") from e
    return DEFAULT_PROFILE


def profile_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pdf2rows profile", description="本ごとの取り込み設定(プロフィール)")
    sub = parser.add_subparsers(dest="action", required=True)

    new = sub.add_parser("new", help="新しい本の設定ファイルを作る")
    new.add_argument("name", help="設定の名前(ファイル名になる。例: sicp)")
    new.add_argument("--title", required=True, help="本のタイトル")
    new.add_argument("--force", action="store_true", help="同じ名前のファイルを上書きする")
    sub.add_parser("list", help="登録済みの設定を一覧する")
    show = sub.add_parser("show", help="設定の中身を表示する")
    show.add_argument("profile", help=PROFILE_HELP)
    inspect = sub.add_parser("inspect", help="PDFのフォント・文字サイズ・左端位置を一覧する(設定値を決める手がかり)")
    inspect.add_argument("pdf", type=Path)
    inspect.add_argument("--top", type=int, default=25, help="表示する行数")
    args = parser.parse_args(argv)

    try:
        if args.action == "new":
            return _profile_new(args)
        if args.action == "list":
            return _profile_list()
        if args.action == "show":
            print(profile_to_toml(find_profile(args.profile, search_dirs())), end="")
            return 0
        return _profile_inspect(args)
    except ProfileError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1


def _profile_new(args) -> int:
    path = user_profiles_dir() / f"{args.name}.toml"
    if path.exists() and not args.force:
        print(f"エラー: {path} は既にあります。上書きするなら --force を付けてください。", file=sys.stderr)
        return 1
    # 読み取りの数値は既定値を出発点にし、inspect の結果を見て本に合わせてもらう
    saved = save_profile(Profile(name=args.name, title=args.title), user_profiles_dir())
    print(f"作りました: {saved}")
    print(f"次の手順:\n  1. python -m pdf2rows profile inspect 本.pdf でフォントと位置を確かめる\n"
          f"  2. {saved.name} を開き、見出し・コード・ヘッダーの値を合わせる(subject と glossary も本に合わせる)\n"
          f'  3. python -m pdf2rows 本.pdf --profile {args.name}')
    return 0


def _profile_list() -> int:
    profiles, broken = list_profiles(search_dirs())
    for p in profiles:
        print(f"{p.name}\t{p.title}")
    for path, reason in broken:
        print(f"(読めません) {path}: {reason}", file=sys.stderr)
    return 0


def _profile_inspect(args) -> int:
    if not args.pdf.exists():
        print(f"エラー: PDFが見つかりません: {args.pdf}\n現在のフォルダ: {Path.cwd()}", file=sys.stderr)
        return 1
    print(format_table(describe_lines(extract_lines(args.pdf), args.top)))
    print("\n読み方: 件数が最も多い行が本文のことが多い。見出しは大きい太字、コードは等幅フォントで本文より右に字下げされる。\n"
          "ヘッダー・フッターは小さい文字で、ページ数と同じ件数になりやすい。")
    return 0


def compare_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pdf2rows compare", description="複数のモデルに同じ行を訳させ、結果を並べる")
    parser.add_argument("xlsx", type=Path, help="pdf2rows が作った表(変更しない)")
    parser.add_argument("--models", nargs="+", required=True, help="比べるOllamaのモデル名(空白区切り)")
    parser.add_argument("--rows", required=True, help="比べる番号。" + ROWS_HELP)
    parser.add_argument("--gold", type=Path, help="手作業で作った表。正解として並べる")
    parser.add_argument("--glossary", type=Path, help="追加・上書きする用語集")
    parser.add_argument("--profile", help=PROFILE_HELP + "(省略時は表に記録された設定)")
    parser.add_argument("--host", default=DEFAULT_HOST, help="OllamaのURL")
    parser.add_argument("--no-think", action="store_true",
                        help="「考えてから答える」モデル(qwen3.5・gemma4 など)の思考を省く。遅い・時間切れのときに使う")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="1リクエストの待ち時間(秒)")
    parser.add_argument("--num-ctx", type=int, default=DEFAULT_NUM_CTX,
                        help="Ollamaが一度に読める長さ(トークン)。長いコードの行で警告が出たら増やす(VRAMを多く使う)")
    parser.add_argument("-o", "--output", type=Path, default=Path("compare.xlsx"), help="出力xlsx")
    args = parser.parse_args(argv)

    # 長い処理に入る前に、必要なファイルが揃っているかを確かめる
    # (数十分かけて最後に「ファイルが無い」で落ちると、結果が全部消えるため)
    for label, path in [("入力の表", args.xlsx), ("正解の表(--gold)", args.gold), ("用語集(--glossary)", args.glossary)]:
        if message := missing_file_message(label, path):
            print(message, file=sys.stderr)
            return 1

    if message := overwrite_message("出力(-o)", args.output, ("入力の表", args.xlsx), ("正解の表(--gold)", args.gold)):
        print(message, file=sys.stderr)
        return 1
    try:
        profile = resolve_profile(args.profile, args.xlsx)
    except ProfileError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    rows, error = parse_rows_or_message(args.rows)
    if error:
        print(error, file=sys.stderr)
        return 1
    gold = read_gold(args.gold) if args.gold else None
    runs = run_models(
        args.xlsx, args.models, lambda model: OllamaClient(model, args.host, **_client_options(args)), profile_glossary(profile, args.glossary), rows,
        profile=profile,
        # 1モデル終わるごとに書き出す。途中で止まっても、終わったモデルの結果は残る
        on_model_done=lambda done: write_comparison(done, args.xlsx, gold, args.output),
    )

    for run in runs:
        detail = run.error or f"完了{run.done}行 失敗{run.failed}行 {run.seconds:.0f}秒"
        print(f"{run.model}: {detail}")
    print(f"→ {args.output}")
    return 0 if all(r.error is None for r in runs) else 1


def _client_options(args) -> dict:
    return {"think": False if args.no_think else None, "timeout": args.timeout, "num_ctx": args.num_ctx}


def translate_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pdf2rows translate", description="表の和訳・解説をローカルLLM(Ollama)で埋める")
    parser.add_argument("xlsx", type=Path, help="pdf2rows が作った表")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollamaのモデル名(既定: {DEFAULT_MODEL})")
    parser.add_argument("--host", default=DEFAULT_HOST, help="OllamaのURL")
    parser.add_argument("--glossary", type=Path, help="追加・上書きする用語集(「英語 = 日本語」の行)")
    parser.add_argument("--profile", help=PROFILE_HELP + "(省略時は表に記録された設定)")
    parser.add_argument("--rows", help="翻訳する番号。" + ROWS_HELP + "(まず少数で品質を確かめる用)")
    parser.add_argument("--extract-to", type=Path,
                        help="--rows で指定した行(翻訳を飛ばした行も含む)を、別のスプレッドシートにも書き出す。アプリへ差分を渡す用")
    parser.add_argument("--sheet", choices=["body", "footnotes", "all"],
                        help="対象のシート。省略時は、--rows があれば本文だけ、無ければ本文と脚注の両方"
                             "(本文と脚注は番号が重なるため、--rows で脚注まで訳すのを避ける)")
    parser.add_argument("--no-think", action="store_true",
                        help="「考えてから答える」モデル(qwen3.5・gemma4 など)の思考を省く。遅い・時間切れのときに使う")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="1リクエストの待ち時間(秒)")
    parser.add_argument("--num-ctx", type=int, default=DEFAULT_NUM_CTX,
                        help="Ollamaが一度に読める長さ(トークン)。長いコードの行で警告が出たら増やす(VRAMを多く使う)")
    parser.add_argument("--overwrite", action="store_true", help="翻訳済みの行もやり直す")
    parser.add_argument("--save-every", type=int, default=10, help="何行ごとに保存するか")
    parser.add_argument("-o", "--output", type=Path, help="出力xlsx(省略時は *_translated.xlsx。存在すれば続きから再開)")
    args = parser.parse_args(argv)

    for label, path in [("入力の表", args.xlsx), ("用語集(--glossary)", args.glossary)]:
        if message := missing_file_message(label, path):
            print(message, file=sys.stderr)
            return 1
    try:
        profile = resolve_profile(args.profile, args.xlsx)
    except ProfileError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    rows, error = parse_rows_or_message(args.rows)
    if error:
        print(error, file=sys.stderr)
        return 1
    if args.extract_to and rows is None:
        print("エラー: --extract-to を使うときは、取り出す行を --rows で指定してください。", file=sys.stderr)
        return 1

    output = args.output or default_translated_path(args.xlsx)
    # 長い翻訳を始める前に断る(終わってから、元の表を壊したと気づくのでは遅い)
    if message := overwrite_message("--extract-to", args.extract_to, ("入力の表", args.xlsx), ("翻訳先の表(-o)", output)):
        print(message, file=sys.stderr)
        return 1
    if output != args.xlsx and not output.exists():
        shutil.copy(args.xlsx, output)  # 入力は変更せず、コピーに書き込む
    elif message := stale_resume_message(args.xlsx, output):
        print(message, file=sys.stderr)
    sheet = args.sheet or ("body" if rows is not None else "all")
    sheets = ("body", "footnotes") if sheet == "all" else (sheet,)

    client = OllamaClient(args.model, args.host, **_client_options(args))
    started = _clock()
    try:
        summary = fill_workbook(output, client, profile_glossary(profile, args.glossary), rows=rows,
                                sheets=sheets, overwrite=args.overwrite, save_every=args.save_every, profile=profile)
    except LlmError as e:
        print(f"エラー: {e}", file=sys.stderr)
        print(f"合計時間: {format_duration(_clock() - started)}")
        return 1
    except WorkbookLocked as e:
        print(f"エラー: {e.path} に保存できません。Excelなどで開いていませんか。閉じてから、同じコマンドを実行してください。\n"
              f"ここまでの結果は {e.saved_to} に保存しました。{e.path.name} の代わりにこのファイルを使えば、続きから再開できます。",
              file=sys.stderr)
        print(f"合計時間: {format_duration(_clock() - started)}")
        return 1
    except KeyboardInterrupt:
        print("\n中断しました。ここまでの結果は保存済みです。同じコマンドで続きから再開できます。")
        print(f"合計時間: {format_duration(_clock() - started)}")
        return 130

    print(f"完了 {summary.done} 行、飛ばした行 {summary.skipped}、失敗 {len(summary.failed)} → {output}")
    print(f"合計時間: {format_duration(_clock() - started)}")
    if args.extract_to:
        if _pick_and_report(output, args.extract_to, rows, sheets) != 0:
            return 1
    if summary.failed:
        print("失敗した行(同じコマンドを再実行すると、この行だけやり直します):",
              ", ".join(f"{k}:{n}" for k, n in summary.failed))
    return 0


def extract_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="PDFを1文ずつの表(Excel)に変換する")
    parser.add_argument("pdf", type=Path, help="入力PDF")
    parser.add_argument("--profile", help=PROFILE_HELP + "(省略時は汎用の既定値)")
    parser.add_argument("-o", "--output", type=Path, help="出力xlsx(省略時は入力と同じ場所に *_rows.xlsx)")
    args = parser.parse_args(argv)

    if message := missing_file_message("PDF", args.pdf):
        print(message, file=sys.stderr)
        return 1
    try:
        profile = resolve_profile(args.profile)
    except ProfileError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    output = args.output or default_output_path(args.pdf)
    if message := overwrite_message("出力(-o)", output, ("入力のPDF", args.pdf)):
        print(message, file=sys.stderr)
        return 1
    body, footnotes = pdf_to_rows(args.pdf, profile)
    write_xlsx(body, footnotes, output, profile=profile)  # どの本の設定で作ったかも表に残す
    print(f"設定: {profile.title} ({profile.name})")
    print(f"本文 {len(body)} 行、脚注 {len(footnotes)} 行 → {output}")
    return 0

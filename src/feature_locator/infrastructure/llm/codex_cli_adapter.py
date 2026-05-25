"""``LlmMode.CODEX_CLI`` 用 LlmAdapter (T24-AD)。

================================================================
このモジュールが何をするか (初心者向け概要)
================================================================
ユーザの自然言語質問を、OpenAI Codex CLI (``codex`` コマンド) に subprocess
で投げ、回答を取得して ``LlmResponse`` に変換する Adapter。

Feature Locator 本来の AskService は:
1. ユーザ質問 → SearchService で構造化検索結果を取得
2. 検索結果 + 質問を LLM に送って自然言語回答を生成
3. 回答 + 根拠ソースを UI に返す

の流れ。本 Adapter はステップ 2 を「Azure OpenAI 直接呼出 (embedded)」では
なく「ローカル ``codex`` バイナリ → ChatGPT 経由」で実現する。

================================================================
⚠️ セキュリティ重大注意 (絶対遵守)
================================================================
``codex`` コマンドは OpenAI (ChatGPT) に**外部送信**する。
本 Adapter を使うと:
- ``LlmRequest.question`` (ユーザ質問)
- ``LlmRequest.structured_results`` (検索結果: feature_id / canonical_name /
  file path / snippet 等)

が **すべて OpenAI サーバへ流出する** ことを意味する。

許される用途:
- 開発機での動作確認
- 機密性のない目録 (例: マンガ / オープンデータ) の検索結果に対する Ask

絶対に許されない用途:
- 社内ドキュメント / 業務文書 / 個人情報 / 機密データ
- production 環境

production guard 案 (本 Adapter 自体は未実装、運用で防ぐ):
- ``FL_ENV=production`` + ``llm.mode=codex_cli`` の組合せは起動時 fail-fast
- ADR-011 (read-only source policy) と矛盾しないかレビュー

================================================================
仕組み (subprocess による外部コマンド起動)
================================================================
``codex exec --output-last-message - "<prompt>"`` を実行。
- ``codex exec`` は非対話モード (TUI 起動しない)
- ``--output-last-message -`` で「ChatGPT の最後の応答メッセージ」を stdout に出力
- ``"<prompt>"`` 引数で送信するプロンプト本文

戻り値:
- exit 0: stdout が回答テキスト
- exit 非 0: stderr にエラー情報、本 Adapter は ``RuntimeError`` を raise
- timeout: ``subprocess.TimeoutExpired`` → ``TimeoutError`` に変換

Latency 目安: 数秒〜数十秒 (OpenAI API 速度依存)。
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import time

from feature_locator.domain.models.llm import LlmMode, LlmRequest, LlmResponse
from feature_locator.domain.ports.llm_adapter import LlmAdapter

logger = logging.getLogger(__name__)

#: codex バイナリ名。PATH 上で解決される (cmd / shebang 経由)。
#: 別パスを指定したい場合は ``CodexCliAdapter(codex_path=...)`` で上書き。
DEFAULT_CODEX_PATH: str = "codex"

#: subprocess の絶対上限。``timeout_sec`` 引数で上書きされるが、極端な値が
#: 来た場合の防御 (例: 1 時間以上の hang を防ぐ)。
HARD_TIMEOUT_CEILING_SEC: int = 300

#: 1 リクエストあたりに送る検索結果件数の上限。これを超えると prompt が
#: 巨大化し OpenAI トークン上限に当たる + 流出データ量が増える。
MAX_STRUCTURED_RESULTS_IN_PROMPT: int = 10


def _build_prompt(request: LlmRequest) -> str:
    """``LlmRequest`` から codex に渡す 1 つの文字列 prompt を組み立てる。

    Args:
        request: 検証済 ``LlmRequest``。

    Returns:
        codex に渡す自然言語 prompt (日本語)。

    重要 (T24-AK):
        codex は「役割設定の長文 + 質問」型 prompt を「指示」とみなし、
        「承知しました」型の確認応答だけで終わる傾向がある。
        本実装では役割説明を最小化し、質問を冒頭に置き、検索結果を後置、
        最後に ``回答:`` で締めて codex に「ここに答えを書け」と伝える。

    T24-AT:
        ``type=body`` (本文 FTS5 ヒット) は最も信頼できる根拠なので、
        feature / file より上位に表示する。snippet をそのまま codex に
        渡すことで「ファイル名は『切削』だが中身に『先端点制御』が
        含まれる」ケースに正しく回答できるようにする。
    """
    has_hits = bool(request.structured_results)

    lines: list[str] = [
        # 質問を冒頭に置く。
        f"次の質問に日本語で丁寧に答えてください: {request.question.strip()}",
        "",
    ]

    if has_hits:
        # T24-BV: DB hit あり → 「DB 状況」「該当資料の要約」H2 セクション必須
        lines.extend([
            "回答方針 (重要):",
            "1. 必ず冒頭で `## DB 状況` (見出しレベル H2) を出力し、見つかった件数と代表ファイル名を述べる。",
            "2. 続いて `## 該当資料の要約` (H2) を出力。本文抜粋がある場合は最優先で根拠としてください。",
            "3. 本文抜粋から読み取れない場合のみタイトル/フォルダ名から推測。推測は「~と推測されます」と明示。",
            "4. 質問が概念解説型 (例:「~とは何か」「影響は」) の場合のみ `## 一般知識としての補足` (H2) を追加し、AI 一般知識で補強する。",
            "5. ファイル名・フォルダ名を出典として箇条書きで列挙してください。",
            "前置き (承知しました / 作業します 等) は不要。本文のみ返してください。",
        ])
    else:
        # T24-BV: DB hit 0 件 → AI 一般知識フォールバック (「DB 状況」「一般知識として」H2 必須)
        lines.extend([
            "回答方針 (重要 - DB 該当なしモード):",
            "1. 必ず冒頭で `## DB 状況` (見出しレベル H2) を出力し、",
            "   『登録済み資料 (target_roots) 内には該当する情報が見つかりませんでした。』と明記する。",
            "2. 続いて `## 一般知識としての回答` (H2) を出力し、AI 自身の知識で質問に丁寧に回答する",
            "   (概念定義、用途、影響、関連事項など)。",
            "3. 一般知識回答は推測を捏造せず、不確かな点は『不確かです』と明示する。",
            "4. 出典として登録資料を引用しない (DB には無いため)。",
            "前置き (承知しました / 作業します 等) は不要。本文のみ返してください。",
        ])

    lines.extend([
        "",
        # T24-AW: codex の外部 I/O を遮断
        "## 厳守事項",
        "- インターネット検索・URL fetch・ブラウザ起動・外部 API 呼び出しを一切行わないこと。",
        "- 与えられた検索結果と、あなた自身の内部知識のみで回答すること。",
        "",
        "# 検索結果",
    ])

    if not request.structured_results:
        lines.append("(登録済み資料に該当ヒットなし — 上記『DB 該当なしモード』に従って回答してください)")
    else:
        # type 別にバケット分けし「本文 → ファイル → 機能」の順で表示する。
        # 本文 hit は最も信頼できる根拠 (実際の文書内容そのもの) なので
        # 上位に出す。
        body_results: list[dict[str, object]] = []
        file_results: list[dict[str, object]] = []
        feature_results: list[dict[str, object]] = []
        for result in request.structured_results:
            rtype = result.get("type", "feature")
            if rtype == "body":
                body_results.append(result)
            elif rtype == "file":
                file_results.append(result)
            else:
                feature_results.append(result)

        # 全体で上位 N 件を超えないよう、本文 hit を優先的に確保する。
        remaining = MAX_STRUCTURED_RESULTS_IN_PROMPT
        idx = 1

        # --- 本文抜粋セクション (最重要) ---
        if body_results and remaining > 0:
            lines.append("")
            lines.append("## 本文抜粋 (最重要根拠)")
            for result in body_results[:remaining]:
                name = result.get("file_name", "(no name)")
                folder = result.get("folder_label") or "(no folder)"
                snippet = str(result.get("snippet", "")).strip()
                # snippet は改行を含む可能性があるので 1 行に丸めず、
                # インデント付きで複数行表示する。
                lines.append(f"{idx}. [本文] {name} (フォルダ={folder})")
                # snippet を最大 4 行に制限して codex prompt 肥大化を防ぐ。
                for snip_line in snippet.splitlines()[:4]:
                    lines.append(f"    {snip_line}")
                idx += 1
                remaining -= 1
                if remaining <= 0:
                    break

        # --- ファイルセクション ---
        if file_results and remaining > 0:
            lines.append("")
            lines.append("## ファイル / フォルダ名ヒット")
            for result in file_results[:remaining]:
                name = result.get("file_name", "(no name)")
                folder = result.get("folder_label") or "(no folder)"
                match_in = result.get("match_in", "")
                lines.append(
                    f"{idx}. [ファイル] {name} "
                    f"(フォルダ={folder}, ヒット箇所={match_in})"
                )
                idx += 1
                remaining -= 1
                if remaining <= 0:
                    break

        # --- 機能セクション ---
        if feature_results and remaining > 0:
            lines.append("")
            lines.append("## 機能 (features) ヒット")
            for result in feature_results[:remaining]:
                name = result.get("canonical_name", "(no name)")
                score = result.get("score", "")
                file_count = result.get("file_count", "")
                lines.append(
                    f"{idx}. [機能] {name} "
                    f"(score={score}, file_count={file_count})"
                )
                idx += 1
                remaining -= 1
                if remaining <= 0:
                    break

    lines.extend(
        [
            "",
            "# 回答 (ここから日本語で本文のみ。前置き禁止)",
        ]
    )
    return "\n".join(lines)


class CodexCliAdapter(LlmAdapter):
    """``codex exec`` を subprocess で起動して回答を取得する Adapter。

    Notes:
        - **外部送信を伴う**: prompt が OpenAI に流れる。社内文書には使用禁止。
        - ``codex login`` 済みであることが前提 (``~/.codex/auth.json`` 必要)。
        - 起動時に ``shutil.which`` で codex バイナリ存在を確認する。
    """

    def __init__(
        self,
        *,
        codex_path: str = DEFAULT_CODEX_PATH,
        model: str | None = None,
    ) -> None:
        """初期化。

        Args:
            codex_path: codex バイナリのパス (既定 ``"codex"`` = PATH 解決)。
            model: codex の ``-m/--model`` に渡すモデル名 (例 ``"gpt-5"``)。
                ``None`` なら codex の既定モデル。

        Raises:
            RuntimeError: codex バイナリが PATH 上に見つからない。
        """
        resolved = shutil.which(codex_path)
        if not resolved:
            raise RuntimeError(
                f"codex CLI not found on PATH (looked for {codex_path!r}). "
                f"Install via `npm i -g @openai/codex` and run `codex login`."
            )
        self._codex_path = resolved
        self._model = model
        logger.warning(
            "CodexCliAdapter initialized — prompts will be sent to OpenAI",
            extra={
                "event": "llm.codex_cli.init",
                "codex_path": self._codex_path,
                "model": self._model,
            },
        )

    @property
    def mode(self) -> LlmMode:
        """``LlmMode.CODEX_CLI``。"""
        return LlmMode.CODEX_CLI

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        """codex を subprocess 起動して回答を取得する。

        Args:
            request: 質問 + 検索結果。
            timeout_sec: 1 回呼び出しのタイムアウト秒。``HARD_TIMEOUT_CEILING_SEC``
                で上限が clamp される。

        Returns:
            ``LlmResponse`` (``answer`` / ``model`` / ``latency_ms`` を埋める)。

        Raises:
            TimeoutError: subprocess がタイムアウト。
            RuntimeError: codex exec の exit 非 0 (認証 / API エラー等)。
        """
        prompt = _build_prompt(request)
        clamped_timeout = min(int(timeout_sec), HARD_TIMEOUT_CEILING_SEC)

        # codex CLI を「単発 Q&A」モードで起動するための諸オプション。
        # - ``--skip-git-repo-check`` (T24-AJ): cwd が git 外でも実行可。
        # - ``--ignore-rules`` (T24-AK): AGENTS.md / CLAUDE.md / 系の
        #   プロジェクト指示を無視。codex の「コーディング支援モード」化
        #   を防ぐ。
        # - ``--ignore-user-config`` (T24-AK): ~/.codex/config.toml の
        #   instructions / profile 等のグローバル指示も無視。
        # - ``--ephemeral`` (T24-AK): セッション履歴を残さない単発実行。
        # - ``--sandbox read-only`` (T24-AW): codex がモデル提案コマンドを
        #   実行できるのは read-only 操作のみに制限。書込・ネット I/O 全部 NG。
        #   (exec モードは元から非対話なので ``--ask-for-approval`` は不要)。
        # - ``--disable <feature>`` 群 (T24-AW): 「ユーザの質問内容が
        #   外部の web 検索/ブラウザ経由でインターネットに流出しない」を
        #   担保するため、外部取得を伴う feature を 1 つ残らず明示的に
        #   オフにする。``codex features list`` (2026-05-22 時点) で
        #   stable / experimental かつ true だった以下を全部 false 化:
        #     * browser_use / browser_use_external / in_app_browser
        #       → モデルがブラウザを操作して URL を開くのを抑止。
        #     * computer_use
        #       → モデルがブラウザ含む GUI を操作するのを抑止。
        #     * search_tool / web_search_cached / web_search_request
        #       → 既に removed/deprecated で false だが、将来の re-enable
        #         に備えて明示。
        #   ``--search`` フラグも一切付けない (付けると Responses API の
        #   ``web_search`` ツールが有効になり、検索クエリが OpenAI 越し
        #   に外部検索エンジンに渡る)。
        #
        # この設定下では codex は「prompt に書かれた検索結果 + LLM 内部
        # 知識」のみで回答する。OpenAI への prompt 送信は依然発生するが、
        # そこから先の二次的な外部検索は遮断される。
        #
        # T24-AX: 「100% に近づけるための追加対策 A」をユーザ承認のもと適用。
        # CodexCliAdapter が起動する subprocess **にのみ** 効くフラグ群で、
        # ユーザが PowerShell から直接 ``codex`` を叩く時は一切影響しない
        # (= 通常通りシェル実行 / MCP / プラグインが使える)。
        # 以下を追加で disable:
        #   * shell_tool — モデル提案で ``curl`` / ``Invoke-WebRequest`` 等
        #     任意 shell コマンドを実行する経路を封鎖。``--sandbox read-only``
        #     と二重防御。
        #   * plugins — codex プラグインを経由した外部 API 呼び出しを封鎖。
        #   * tool_search / tool_suggest / tool_call_mcp_elicitation —
        #     モデルが外部ツールを動的に検索/提案/呼び出す経路を封鎖。
        # Q&A 用途ではこれらの機能は不要なので機能縮退の影響は無い。
        # NOTE: ``mcp_apps`` は ``codex features list`` には現れるが
        #       ``--disable`` では Unknown feature flag となるため対象外。
        #       MCP 経路自体は ``plugins`` と ``tool_call_mcp_elicitation``
        #       の disable でほぼ抑止できる。
        cmd: list[str] = [
            self._codex_path,
            "exec",
            "--skip-git-repo-check",
            "--ignore-rules",
            "--ignore-user-config",
            "--ephemeral",
            "--sandbox",
            "read-only",
            # T24-AW: web/browser/computer 系
            "--disable",
            "browser_use",
            "--disable",
            "browser_use_external",
            "--disable",
            "in_app_browser",
            "--disable",
            "computer_use",
            "--disable",
            "search_tool",
            "--disable",
            "web_search_cached",
            "--disable",
            "web_search_request",
            # T24-AX: shell / plugin / tool-dispatch 系
            "--disable",
            "shell_tool",
            "--disable",
            "plugins",
            "--disable",
            "tool_search",
            "--disable",
            "tool_suggest",
            "--disable",
            "tool_call_mcp_elicitation",
            "--output-last-message",
            "-",
        ]
        if self._model:
            cmd.extend(["-m", self._model])
        # prompt は最後の位置引数として渡す。codex CLI は単一文字列を受ける。
        cmd.append(prompt)

        logger.info(
            "codex_cli generate start",
            extra={
                "event": "llm.codex_cli.start",
                "sid_hash": request.requesting_sid[:8] if request.requesting_sid else "",
                "prompt_len": len(prompt),
                "timeout_sec": clamped_timeout,
            },
        )
        started = time.monotonic()
        try:
            # T24-AI: codex は cwd 配下の AGENTS.md / CLAUDE.md / README を
            # コンテキストとして読み込み、「コーディング支援モード」として
            # 「承知しました、作業します」型の応答を返してしまう。Q&A 用途
            # では Feature Locator プロジェクトの AGENTS.md は無関係なので、
            # 空の一時ディレクトリで codex を実行することで context 汚染を
            # 防ぐ。``TemporaryDirectory`` は with スコープを抜けると自動削除。
            #
            # T24-BG (TR-INC-24): subprocess.run を run_with_crash_detection に置換。
            # Windows クラッシュコード (0xC0000005 等) / POSIX signal / TimeoutExpired /
            # OSError を検知して PROCESS_CRASH incident を自動 emit する。
            # 既存の TimeoutError raise / RuntimeError raise の挙動は維持。
            from feature_locator.observability import run_with_crash_detection
            with tempfile.TemporaryDirectory(prefix="fl_codex_qa_") as isolated_cwd:
                completed = run_with_crash_detection(
                    cmd,
                    source="infrastructure.llm.codex_cli_adapter.generate",
                    timeout=clamped_timeout,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    cwd=isolated_cwd,
                    check=False,
                )
        except subprocess.TimeoutExpired as exc:
            elapsed = time.monotonic() - started
            logger.warning(
                "codex_cli timeout",
                extra={
                    "event": "llm.codex_cli.timeout",
                    "elapsed_sec": round(elapsed, 2),
                    "limit_sec": clamped_timeout,
                },
            )
            # PROCESS_CRASH incident は run_with_crash_detection が emit 済
            raise TimeoutError(
                f"codex exec timed out after {clamped_timeout}s"
            ) from exc

        elapsed_ms = int((time.monotonic() - started) * 1000)

        if completed.returncode != 0:
            stderr_tail = (completed.stderr or "").strip()[-500:]
            logger.error(
                "codex_cli failed",
                extra={
                    "event": "llm.codex_cli.failed",
                    "returncode": completed.returncode,
                    "stderr_tail": stderr_tail,
                },
            )
            raise RuntimeError(
                f"codex exec failed (exit={completed.returncode}): {stderr_tail}"
            )

        answer = (completed.stdout or "").strip()
        if not answer:
            # exit 0 だが stdout が空 = 期待値とは違う異常応答。
            logger.warning(
                "codex_cli empty answer",
                extra={
                    "event": "llm.codex_cli.empty",
                    "elapsed_ms": elapsed_ms,
                },
            )
            raise RuntimeError("codex exec returned empty stdout")

        # T24-BD (TR-INC-7): 応答内に URL / 画像 / 外部参照が混入していたら incident emit。
        # T24-BE (TR-INC-16): 検知時は応答自体を **遮断** し、ユーザに原文を見せない。
        # external_access_policy.md F2 / F10 (zero-click exfil 対策) と integration。
        # 原文は logger.warning に閉じ込め、フォレンジック用に保全する。
        sanitized = _detect_external_access_in_response(answer, elapsed_ms=elapsed_ms)
        if sanitized is not None:
            # 原文をフォレンジック用に保全 (構造化ログ経由、機密マスキング適用済)
            logger.warning(
                "codex_cli external_access_blocked",
                extra={
                    "event": "llm.codex_cli.external_access_blocked",
                    "elapsed_ms": elapsed_ms,
                    "answer_preview": answer[:200],  # 先頭 200 字のみ
                    "answer_len": len(answer),
                },
            )
            answer = sanitized

        logger.info(
            "codex_cli generate done",
            extra={
                "event": "llm.codex_cli.done",
                "elapsed_ms": elapsed_ms,
                "answer_len": len(answer),
            },
        )
        return LlmResponse(
            answer=answer,
            model=self._model or "codex-cli-default",
            latency_ms=elapsed_ms,
            token_count=0,  # codex CLI から token 数は取得しない
        )


_URL_PATTERN = __import__("re").compile(r"https?://[^\s\)\]'\"<>]+", __import__("re").IGNORECASE)
_MARKDOWN_IMG_PATTERN = __import__("re").compile(r"!\[[^\]]*\]\(([^)]+)\)")


def _load_url_allowlist() -> tuple[str, ...]:
    """TR-INC-12: 社内 URL allowlist を環境変数 / config から取得する。

    優先順:
    1. ``INCIDENT_URL_ALLOWLIST`` 環境変数 (カンマ区切り、suffix マッチ)
    2. ``state/config.yaml`` の ``llm.url_allowlist`` (Optional)
    3. 既定空 (= 全 URL を検知対象)

    例: ``INCIDENT_URL_ALLOWLIST="intra.example.com,wiki.corp"`` なら
    ``https://intra.example.com/...`` や ``https://wiki.corp/...`` は検知から除外。

    Returns:
        suffix 文字列のタプル (lowercase 化済)
    """
    import os

    env_val = os.getenv("INCIDENT_URL_ALLOWLIST", "").strip()
    if env_val:
        return tuple(s.strip().lower() for s in env_val.split(",") if s.strip())

    # config.yaml からは Optional 読み込み (失敗してもサービスは止まらない)
    try:
        import yaml
        cfg_path = os.getenv("FEATURE_LOCATOR_CONFIG", "state/config.yaml")
        with open(cfg_path, encoding="utf-8") as fp:
            cfg = yaml.safe_load(fp) or {}
        allowlist = cfg.get("llm", {}).get("url_allowlist", [])
        return tuple(str(s).strip().lower() for s in allowlist if str(s).strip())
    except Exception:
        return ()


def _is_url_allowlisted(url: str, allowlist: tuple[str, ...]) -> bool:
    """URL のホスト名が allowlist suffix のいずれかにマッチするか。"""
    if not allowlist:
        return False
    try:
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return any(host == s or host.endswith("." + s) for s in allowlist)


#: 遮断時に呼出元へ返す固定文字列 (テンプレート)。
#: ``{incident_id}`` は incident emit 後に置換される。
_BLOCKED_RESPONSE_TEMPLATE: str = (
    "[Feature Locator] 外部アクセスを検出したため応答を遮断しました。"
    "管理者にお問い合わせください (incident_id={incident_id})。"
)
_BLOCKED_RESPONSE_FALLBACK: str = (
    "[Feature Locator] 外部アクセスを検出したため応答を遮断しました。"
    "管理者にお問い合わせください。"
)


def _detect_external_access_in_response(
    answer: str, *, elapsed_ms: int
) -> str | None:
    """codex の応答テキストから URL / Markdown image を検出し、検知時に応答を遮断する。

    T24-BD (TR-INC-7) で実装した検知に加え、T24-BE (TR-INC-16) で **応答遮断** を
    追加した。zero-click exfil 対策の最終防衛線:

    1. codex CLI フラグ (--disable web_search 系) で禁止
    2. prompt で「外部 URL を出すな」と指示
    3. 出力 post-check で URL/img 検出 → incident emit
    4. **本関数の返り値で応答自体を遮断** (← TR-INC-16 追加)

    Args:
        answer: codex の応答テキスト
        elapsed_ms: 呼出経過時間 (incident detail 用)

    Returns:
        遮断時は ``[Feature Locator] 外部アクセスを検出したため...`` の固定文字列。
        検知なしなら ``None`` (呼出側は原文をそのまま使う)。
    """
    all_urls = _URL_PATTERN.findall(answer)
    all_imgs = _MARKDOWN_IMG_PATTERN.findall(answer)

    # T24-BH (TR-INC-12): 社内 URL allowlist を適用、ホスト suffix マッチで除外
    allowlist = _load_url_allowlist()
    urls = [u for u in all_urls if not _is_url_allowlisted(u, allowlist)]
    imgs = [i for i in all_imgs if not _is_url_allowlisted(i, allowlist)]

    if not urls and not imgs:
        return None

    incident_id: str | None = None
    try:
        from feature_locator.observability import Category, Severity, emit_incident
        record = emit_incident(
            severity=Severity.HIGH,
            category=Category.EXTERNAL_ACCESS_DETECTED,
            title=(
                f"codex 応答に外部 URL/img が混入 (url={len(urls)}, img={len(imgs)})"
            ),
            detail={
                "url_count": len(urls),
                "img_count": len(imgs),
                "sample_urls": urls[:5],
                "sample_imgs": imgs[:5],
                "answer_len": len(answer),
                "elapsed_ms": elapsed_ms,
            },
            source="codex_cli_adapter.post_check",
            runbook="doc/architecture/external_access_policy.md",
        )
        incident_id = record.get("incident_id") if isinstance(record, dict) else None
    except Exception:
        # incident emit 失敗でも遮断は実行する (defense in depth、安全側 default)
        logger.exception("incident_emit_failed", extra={
            "event": "incident.emit_failed",
            "trigger": "codex_cli_adapter.post_check",
        })

    if incident_id:
        return _BLOCKED_RESPONSE_TEMPLATE.format(incident_id=incident_id)
    return _BLOCKED_RESPONSE_FALLBACK


__all__ = [
    "DEFAULT_CODEX_PATH",
    "HARD_TIMEOUT_CEILING_SEC",
    "MAX_STRUCTURED_RESULTS_IN_PROMPT",
    "CodexCliAdapter",
]

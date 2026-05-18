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

    設計判断:
        - ``structured_results`` の上位 N 件のみを含める (流出最小化)。
        - feature_id 等の ID 値は機密性低 (整数)、canonical_name / path は
          機密性中なのでログには出さない。
        - prompt 全体は str 1 つにする (codex CLI は引数で受ける)。

    重要 (T24-AI):
        prompt 冒頭で「コーディング系の対応案内をしない、即答する」と明示。
        codex はデフォルトで「プロジェクト指示に従って作業します」のような
        コーディング支援的な挨拶を返す癖があるため、対話モードではなく
        Q&A モードであることを強く示す。
    """
    lines: list[str] = [
        "あなたはユーザの質問に直接日本語で答える Q&A アシスタントです。",
        "これはコーディング依頼ではなく、純粋な質問応答タスクです。",
        "「承知しました」「作業します」「指示に従って」のような前置きは禁止。",
        "以下の「検索結果」を主要な根拠として、ユーザの質問に日本語で簡潔に答えてください。",
        "検索結果はファイルタイトル一覧 (漫画など) を含みます。",
        "タイトルから内容が推測できる場合は、あなたの一般知識を補助的に使って構いません。",
        "ただし「~と推測されます」のように根拠が一般知識である旨は明示してください。",
        "検索結果に該当情報が無い場合は「該当する情報が見つかりませんでした」と返してください。",
        "",
        "# ユーザの質問",
        request.question.strip(),
        "",
        "# 検索結果 (上位):",
    ]

    if not request.structured_results:
        lines.append("(該当なし)")
    else:
        # 上位 N 件のみ。多すぎる結果を送ると prompt が巨大化する。
        # T24-AH: dict の ``type`` (feature / file) で表示形式を切替。
        for idx, result in enumerate(
            request.structured_results[:MAX_STRUCTURED_RESULTS_IN_PROMPT], start=1
        ):
            rtype = result.get("type", "feature")
            if rtype == "file":
                # ファイル/フォルダ由来 (search_files)。
                # タイトル相当として file_name を、所在として folder_label を提示。
                name = result.get("file_name", "(no name)")
                folder = result.get("folder_label") or "(no folder)"
                match_in = result.get("match_in", "")
                lines.append(
                    f"{idx}. [ファイル] {name} "
                    f"(フォルダ={folder}, ヒット箇所={match_in})"
                )
            else:
                # 既存 feature 由来 (機能名検索)。
                name = result.get("canonical_name", "(no name)")
                score = result.get("score", "")
                file_count = result.get("file_count", "")
                lines.append(
                    f"{idx}. [機能] {name} "
                    f"(score={score}, file_count={file_count})"
                )

    lines.extend(
        [
            "",
            "# 回答 (日本語、検索結果のみを根拠):",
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

        # ``--skip-git-repo-check``: T24-AJ で追加。codex CLI は既定で
        # cwd が git リポジトリ内であることを要求する (safety check)。
        # T24-AI で cwd を tempdir に隔離したため git 外となり、本フラグが必須。
        cmd: list[str] = [
            self._codex_path,
            "exec",
            "--skip-git-repo-check",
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
            # ``capture_output=True`` で stdout/stderr を取得。
            # ``text=True`` で str として扱う (UTF-8 既定)。
            with tempfile.TemporaryDirectory(prefix="fl_codex_qa_") as isolated_cwd:
                completed = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=clamped_timeout,
                    check=False,
                    encoding="utf-8",
                    errors="replace",
                    cwd=isolated_cwd,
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


__all__ = [
    "DEFAULT_CODEX_PATH",
    "HARD_TIMEOUT_CEILING_SEC",
    "MAX_STRUCTURED_RESULTS_IN_PROMPT",
    "CodexCliAdapter",
]

"""惠说惠做的存取层：一账号一会话、上传文件的提取文本、模型用量。

三条边界写在这里而不是散在路由里：

1. **会话不是画像**：删会话只删 ``assistant_session`` 与草稿（草稿本就不入库），
   画像里已保存的事实一行都不动；
2. **只存文本**：上传文件的原件不进库、不落盘，``assistant_file.text`` 是唯一留档；
3. **用量只记计数**：``model_usage`` 不含提示词与原文，避免把企业内容写进账本。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.rows import dict_row

from ..db import Database

#: 单账号会话总量上限（字符）。只防滥用；达到上限时拒绝新增并要求新建对话。
MAX_SESSION_CHARS = 50_000

#: 会话里最多保留的消息条数：超出时由上层提示新建对话，而不是静默丢弃历史。
MAX_SESSION_MESSAGES = 400


class SessionStale(Exception):
    """会话在本次请求期间被重置（或换了会话版本）：旧请求不得写回。"""


class AssistantRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    # ------------------------------------------------------------- 会话

    def _lock_user(self, conn: Connection, user_id: UUID) -> None:
        """按用户取事务级 advisory lock。

        「会话还不存在」时 ``SELECT … FOR UPDATE`` 锁不到任何行，上传与重置可以交错
        （M2 在 #92 复审 P1-2）。这里用一把按用户的事务锁把三者串起来：重置、追加消息、
        保存文件在同一用户上互斥，行锁只管已存在的行。
        """

        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('assistant.session'), hashtext(%s))",
            (str(user_id),),
        )

    def get_session(self, user_id: UUID) -> dict[str, Any] | None:
        with self._db.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT session_id, messages, summary, updated_at "
                "FROM assistant_session WHERE user_id = %s",
                (user_id,),
            )
            return cur.fetchone()

    def append_messages(
        self,
        user_id: UUID,
        *,
        new_messages: list[dict[str, Any]],
        summary: str | None = None,
        expected_session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """把新消息追加进会话；会话版本对不上（例如中途被重置）就拒绝。

        一账号一行：不存在就插，存在就在同一事务里读-改-写（行锁由 ``FOR UPDATE`` 保证）。
        插入/更新前先比对 ``expected_session_id``：请求开始时读到的是旧会话、期间用户点了
        「新建对话」，这里必须失败而不是把内容写进新会话。
        """

        from ..errors import ApiProblem

        with self._db.connection() as conn, conn.transaction():
            self._lock_user(conn, user_id)
            row = self._fetchone(
                conn,
                "SELECT session_id, messages FROM assistant_session "
                "WHERE user_id = %s FOR UPDATE",
                (user_id,),
            )
            current = str(row["session_id"]) if row else None
            if current != expected_session_id:
                raise SessionStale(current)
            messages = list(row["messages"]) if row else []
            messages.extend(new_messages)
            file_row = self._fetchone(
                conn,
                "SELECT coalesce(sum(char_count), 0) AS file_chars "
                "FROM assistant_file WHERE user_id = %s",
                (user_id,),
            )
            total = sum(len(str(item.get("text", ""))) for item in messages) + int(
                file_row["file_chars"] if file_row else 0
            )
            if total > MAX_SESSION_CHARS:
                raise ApiProblem(
                    422,
                    "SESSION_FULL",
                    "会话已达上限，请新建对话后继续。",
                )
            if summary is not None:
                self._execute(
                    conn,
                    "UPDATE assistant_session SET messages = %s::jsonb, summary = %s, "
                    "updated_at = now() WHERE user_id = %s",
                    (json.dumps(messages, ensure_ascii=False), summary, user_id),
                ) if row else self._insert_session(conn, user_id, messages, summary)
            elif row:
                self._execute(
                    conn,
                    "UPDATE assistant_session SET messages = %s::jsonb, updated_at = now() "
                    "WHERE user_id = %s",
                    (json.dumps(messages, ensure_ascii=False), user_id),
                )
            else:
                self._insert_session(conn, user_id, messages, summary or "")
            return messages

    def _insert_session(
        self, conn: Connection, user_id: UUID, messages: list[dict], summary: str
    ) -> None:
        self._execute(
            conn,
            "INSERT INTO assistant_session (user_id, messages, summary) "
            "VALUES (%s, %s::jsonb, %s)",
            (user_id, json.dumps(messages, ensure_ascii=False), summary),
        )

    def reset_session(self, user_id: UUID) -> None:
        """新建对话：清空消息与上传文本，但**保留一行并换版本**。

        不删行是因为「空会话」也要有版本：删掉后 ``get_session`` 返回 ``None``，重置前后
        都是 ``None``，正在进行的旧请求就分辨不出「被重置过」（M2 在 #92 复审 P1-3）。
        换 ``session_id`` 之后，旧请求带的版本对不上，写入被拒。
        """

        with self._db.connection() as conn, conn.transaction():
            self._lock_user(conn, user_id)
            self._execute(
                conn,
                "INSERT INTO assistant_session (user_id, messages, summary) "
                "VALUES (%s, '[]'::jsonb, '') "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "messages = '[]'::jsonb, summary = '', "
                "session_id = gen_random_uuid(), updated_at = now()",
                (user_id,),
            )
            self._execute(conn, "DELETE FROM assistant_file WHERE user_id = %s", (user_id,))

    # ------------------------------------------------------------- 文件

    def save_file(
        self,
        user_id: UUID,
        *,
        name: str,
        kind: str,
        text: str,
        page_count: int,
        pages: list[dict[str, Any]] | None = None,
        expected_session_id: str | None = None,
    ) -> UUID:
        file_id = uuid4()
        with self._db.connection() as conn, conn.transaction():
            self._lock_user(conn, user_id)
            row = self._fetchone(
                conn,
                "SELECT session_id FROM assistant_session WHERE user_id = %s FOR UPDATE",
                (user_id,),
            )
            current = str(row["session_id"]) if row else None
            if current != expected_session_id:
                raise SessionStale(current)

            from ..errors import ApiProblem

            # 上限在**保存事务内**核对：路由的预检用字节数会低估/高估，真正的口径是
            # 消息文字 + 已存材料文字 + 本次提取文字（M2 在 #92 复审 P2-3）。
            message_row = self._fetchone(
                conn,
                "SELECT coalesce(sum(char_length(m::text)), 0) AS message_chars "
                "FROM assistant_session s, jsonb_array_elements(s.messages) m "
                "WHERE s.user_id = %s",
                (user_id,),
            )
            file_row = self._fetchone(
                conn,
                "SELECT coalesce(sum(char_count), 0) AS file_chars "
                "FROM assistant_file WHERE user_id = %s",
                (user_id,),
            )
            used = int(message_row["message_chars"] if message_row else 0) + int(
                file_row["file_chars"] if file_row else 0
            )
            if used + len(text) > MAX_SESSION_CHARS:
                raise ApiProblem(422, "SESSION_FULL", "会话已达上限，请新建对话后继续。")

            self._execute(
                conn,
                "INSERT INTO assistant_file "
                "(id, user_id, file_name, kind, text, page_count, char_count, pages) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)",
                (
                    file_id,
                    user_id,
                    name,
                    kind,
                    text,
                    page_count,
                    len(text),
                    json.dumps(pages or [], ensure_ascii=False),
                ),
            )
        return file_id

    def total_chars(self, user_id: UUID) -> int:
        """会话总量（消息文字 + 上传文件正文）；用于 50,000 字上限。"""

        with self._db.connection() as conn:
            row = self._fetchone(
                conn,
                "SELECT coalesce(sum(char_length(m::text)), 0) AS message_chars "
                "FROM assistant_session s, jsonb_array_elements(s.messages) m "
                "WHERE s.user_id = %s",
                (user_id,),
            )
            file_row = self._fetchone(
                conn,
                "SELECT coalesce(sum(char_count), 0) AS file_chars "
                "FROM assistant_file WHERE user_id = %s",
                (user_id,),
            )
        return int(row["message_chars"] if row else 0) + int(
            file_row["file_chars"] if file_row else 0
        )

    def get_files(self, user_id: UUID, file_ids: list[UUID]) -> list[dict[str, Any]]:
        if not file_ids:
            return []
        with self._db.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, file_name, kind, text, page_count, char_count, pages "
                "FROM assistant_file WHERE user_id = %s AND id = ANY(%s)",
                (user_id, [str(file_id) for file_id in file_ids]),
            )
            return cur.fetchall()

    # ------------------------------------------------------------- 用量

    def record_usage(
        self,
        *,
        scope: str,
        user_id: UUID | None,
        mode: str,
        model: str | None,
        input_tokens: int,
        output_tokens: int,
        tokens_unknown: bool,
        elapsed_ms: int,
    ) -> None:
        with self._db.connection() as conn, conn.transaction():
            self._execute(
                conn,
                "INSERT INTO model_usage (scope, user_id, mode, model, input_tokens, "
                "output_tokens, tokens_unknown, elapsed_ms) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    scope,
                    user_id,
                    mode,
                    model,
                    input_tokens,
                    output_tokens,
                    tokens_unknown,
                    elapsed_ms,
                ),
            )

    # ------------------------------------------------------------- 小工具

    def _fetchone(self, conn: Connection, sql: str, params: tuple) -> dict[str, Any] | None:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            return cur.fetchone()

    def _execute(self, conn: Connection, sql: str, params: tuple) -> None:
        with conn.cursor() as cur:
            cur.execute(sql, params)

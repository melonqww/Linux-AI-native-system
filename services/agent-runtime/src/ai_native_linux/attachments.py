"""Explicit, private main-chat attachment ingestion and source resolution."""

import json
from collections import Counter
from dataclasses import dataclass
from uuid import uuid4

from ai_native_intents import ModelHistoryMessage
from ai_native_intents.context_budget import estimate_input_tokens
from ai_native_ocr import OcrEngine

from .ocr import OcrController, OcrOperationError


@dataclass(frozen=True)
class AttachmentSource:
    source_id: str
    source_name: str
    pages: tuple[tuple[int, str], ...]
    partial: bool
    truncated: bool
    revision: int


class AttachmentController:
    """Separate storage and consent from the optional document-reader setting."""

    def __init__(self, state_path, *, allowed_roots, available=lambda: True,
                 clock=None, engine=None, recover=False):
        options = {} if clock is None else {"clock": clock}
        self._ocr = OcrController(
            state_path, allowed_roots=allowed_roots, available=available,
            engine=engine or OcrEngine(allow_text=True), recover=False, **options
        )
        with self._ocr._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS attachment_active (
                principal TEXT PRIMARY KEY, source_id TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS attachment_turns (
                principal TEXT NOT NULL, source_id TEXT NOT NULL,
                question TEXT NOT NULL, answer TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS attachment_history_epoch (
                principal TEXT PRIMARY KEY, epoch INTEGER NOT NULL
            )""")
        if recover:
            self.activate()

    def activate(self):
        self._ocr.activate()
        # This is a private database; selection of an individual file supplies
        # consent. Never touch or reset the separate document-reader settings.
        with self._ocr._lock, self._ocr._db() as db:
            db.execute("UPDATE ocr_config SET enabled=1 WHERE id=1")
            self._purge_history(db)

    def _purge_history(self, db):
        db.execute("""DELETE FROM attachment_turns WHERE NOT EXISTS (
            SELECT 1 FROM ocr_sources s WHERE s.id=attachment_turns.source_id
            AND s.principal=attachment_turns.principal AND s.created>?
        )""", (self._ocr.clock() - self._ocr.SOURCE_TTL,))

    def prepare(self, payload, *, transport_context):
        receipt = self._ocr.prepare(payload, transport_context=transport_context)
        try:
            job = self._ocr.start({"receipt_id": receipt["receipt_id"]},
                                  transport_context=transport_context)
        except Exception:
            with self._ocr._lock, self._ocr._db() as db:
                db.execute("DELETE FROM ocr_receipts WHERE id=? AND principal=?",
                           (receipt["receipt_id"], transport_context.principal))
                self._ocr._discard(receipt["receipt_id"] + ".input")
            raise
        job["size_bytes"] = receipt["size_bytes"]
        return job

    def status(self, payload, *, transport_context):
        return self._ocr.status(payload, transport_context=transport_context)

    def cancel(self, payload, *, transport_context):
        return self._ocr.cancel(payload, transport_context=transport_context)

    @staticmethod
    def _active_snapshot(source=None):
        return {"schema_version": 1,
                "source_id": source.source_id if source else None,
                "source_name": source.source_name if source else None}

    def set_active(self, source_id, *, transport_context):
        with self._ocr._lock:
            source = self.resolve(source_id, transport_context=transport_context)
            with self._ocr._db() as db:
                db.execute("INSERT OR REPLACE INTO attachment_active VALUES(?,?)",
                           (transport_context.principal, source_id))
            return self._active_snapshot(source)

    def active(self, payload, *, transport_context):
        if payload:
            raise ValueError("active does not accept fields")
        with self._ocr._lock:
            with self._ocr._db() as db:
                row = db.execute("SELECT source_id FROM attachment_active WHERE principal=?",
                                 (transport_context.principal,)).fetchone()
            if row is None:
                return self._active_snapshot()
            try:
                source = self.resolve(row[0], transport_context=transport_context)
            except OcrOperationError as error:
                if error.code != "ocr_source_unavailable":
                    raise
                with self._ocr._db() as db:
                    db.execute("DELETE FROM attachment_active WHERE principal=? AND source_id=?",
                               (transport_context.principal, row[0]))
                    self._purge_history(db)
                return self._active_snapshot()
            return self._active_snapshot(source)

    def clear(self, payload, *, transport_context):
        if payload:
            raise ValueError("clear does not accept fields")
        with self._ocr._lock, self._ocr._db() as db:
            row = db.execute("SELECT source_id FROM attachment_active WHERE principal=?",
                             (transport_context.principal,)).fetchone()
            if row:
                db.execute("DELETE FROM attachment_turns WHERE principal=? AND source_id=?",
                           (transport_context.principal, row[0]))
            db.execute("DELETE FROM attachment_active WHERE principal=?", (transport_context.principal,))
            db.execute("""INSERT INTO attachment_history_epoch VALUES(?,1)
                ON CONFLICT(principal) DO UPDATE SET epoch=epoch+1""", (transport_context.principal,))
        return self._active_snapshot()

    def resolve(self, source_id, *, transport_context):
        if not isinstance(source_id, str) or not source_id:
            raise ValueError("source_id required")
        with self._ocr._lock, self._ocr._db() as db:
            revision = self._ocr._gate(transport_context, str(uuid4()))
            row = db.execute(
                "SELECT payload FROM ocr_sources WHERE id=? AND principal=? AND created>?",
                (source_id, transport_context.principal,
                 self._ocr.clock() - self._ocr.SOURCE_TTL),
            ).fetchone()
            if row is None:
                raise OcrOperationError("ocr_source_unavailable", 404)
            result = json.loads(row[0])
            return AttachmentSource(
                source_id, result["source_name"],
                tuple((page["number"], page["text"]) for page in result["pages"]
                      if page["text"].strip()),
                result["partial"], result["truncated"], revision,
            )

    def validate_current(self, source, *, transport_context):
        if not isinstance(source, AttachmentSource):
            raise ValueError("attachment source required")
        if self.resolve(source.source_id, transport_context=transport_context) != source:
            raise OcrOperationError("ocr_source_changed")

    def context_usage(self, context_tokens=32768, max_output_tokens=768):
        """Conservative maximum input footprint; never returns source content."""
        if type(context_tokens) is not int or context_tokens <= 0:
            context_tokens = 32768
        if type(max_output_tokens) is not int or max_output_tokens <= 0:
            max_output_tokens = 768
        budget = max(0, context_tokens - max(768, max_output_tokens) - 2048)
        maximum = 0
        with self._ocr._lock, self._ocr._db() as db:
            rows = db.execute("""SELECT a.principal,a.source_id,s.payload FROM attachment_active a
                JOIN ocr_sources s ON s.id=a.source_id AND s.principal=a.principal
                WHERE s.created>?""", (self._ocr.clock() - self._ocr.SOURCE_TTL,)).fetchall()
            for principal, source_id, raw in rows:
                source = json.loads(raw)
                text = "".join(page["text"] for page in source["pages"])
                # Choose the most expensive UTF-8 characters: retrieval can select
                # any region, so a prefix would undercount multilingual documents.
                counts = Counter(text)
                remaining = 6000
                fragments = []
                for char in sorted(counts, key=lambda c: len(json.dumps(c, ensure_ascii=False).encode("utf-8")), reverse=True):
                    count = min(counts[char], remaining)
                    fragments.append(char * count)
                    remaining -= count
                    if not remaining:
                        break
                excerpt = "".join(fragments)
                turns = db.execute("""SELECT question,answer FROM attachment_turns
                    WHERE principal=? AND source_id=? ORDER BY rowid DESC LIMIT 250""",
                    (principal, source_id)).fetchall()
                selected = []
                base = {"source": source["source_name"], "excerpt": excerpt}
                for question, answer in turns:
                    pair = [{"role": "user", "content": question},
                            {"role": "assistant", "content": answer}]
                    candidate = [*pair, *selected]
                    if estimate_input_tokens({**base, "history": candidate}) > budget:
                        break
                    selected = candidate
                maximum = max(maximum, estimate_input_tokens({**base, "history": selected}) + 2048)
        return maximum

    def answer(self, workspace, source_id, question, *, transport_context):
        """Called only within a workspace run, which already reserves the model."""
        from .source_questions import answer_source_question

        with self._ocr._lock:
            source = self.resolve(source_id, transport_context=transport_context)
            with self._ocr._db() as db:
                self._purge_history(db)
                rows = db.execute("""SELECT question,answer FROM attachment_turns
                    WHERE principal=? AND source_id=? ORDER BY rowid DESC LIMIT 250""",
                    (transport_context.principal, source_id)).fetchall()
                epoch = db.execute("SELECT epoch FROM attachment_history_epoch WHERE principal=?",
                                   (transport_context.principal,)).fetchone()
                epoch = epoch[0] if epoch else 0
        history = tuple(message for q, a in reversed(rows) for message in
                        (ModelHistoryMessage("user", q), ModelHistoryMessage("assistant", a)))
        retrieval_question = f"{rows[0][0]}\n{question}" if rows else question
        reply = answer_source_question(workspace, question, source.source_name, "",
                                       pages=source.pages, reserve_model=False,
                                       history=history, retrieval_question=retrieval_question)
        with self._ocr._lock:
            self.validate_current(source, transport_context=transport_context)
            with self._ocr._db() as db:
                current = db.execute("SELECT epoch FROM attachment_history_epoch WHERE principal=?",
                                     (transport_context.principal,)).fetchone()
                if (current[0] if current else 0) == epoch:
                    db.execute("INSERT INTO attachment_turns VALUES(?,?,?,?)",
                               (transport_context.principal, source_id, question[:4000], reply.answer[:4000]))
                    db.execute("""DELETE FROM attachment_turns WHERE principal=? AND source_id=?
                        AND rowid NOT IN (SELECT rowid FROM attachment_turns WHERE principal=?
                        AND source_id=? ORDER BY rowid DESC LIMIT 250)""",
                        (transport_context.principal, source_id, transport_context.principal, source_id))
        answer = reply.answer[:12000]
        locale = workspace.context().locale
        if len(reply.answer) > len(answer):
            answer += ("\n\nОтвет сокращён." if locale.startswith("ru")
                       else "\n\nThe answer was shortened.")
        label = source.source_name.replace("\n", " ").replace("\r", " ")
        if reply.selection.excerpts:
            heading = "Источники" if locale.startswith("ru") else "Sources"
            page_label = "стр." if locale.startswith("ru") else "page"
            lines = [f"[{item.identifier}] {label}, {page_label} {item.page}: {item.text[:240]}"
                     for item in reply.selection.excerpts]
            answer += f"\n\n{heading}:\n" + "\n".join(lines)
        if source.partial or source.truncated or reply.selection.limited:
            answer += ("\n\nОтвет основан на неполном тексте документа." if locale.startswith("ru")
                       else "\n\nThis answer is based on incomplete document text.")
        if reply.citation_warning:
            answer += ("\n\nНекоторые ссылки модели не найдены в источнике." if locale.startswith("ru")
                       else "\n\nSome model citations were not found in the source.")
        return answer

    def close(self):
        self._ocr.close()

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HELPERS = ROOT / "runtime/native_helpers"
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import bookforge_canon  # noqa: E402
import bookforge_pdf_export  # noqa: E402


class BookforgeCanonAndTypstTests(unittest.TestCase):
    def test_canon_sqlite_detects_forbidden_alias_and_case_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db = tdir / "book_canon.sqlite"
            bookforge_canon.upsert_term(
                db,
                canonical="智能体",
                translation="Agent",
                forbidden_aliases=["代理机器人"],
                first_chapter="ch01",
            )
            bookforge_canon.register_chapter(
                db,
                chapter_id="ch01",
                title="第一章 实证起点",
                core_question="为何需要对照证据？",
                word_budget=5000,
            )
            bookforge_canon.register_chapter(
                db,
                chapter_id="ch02",
                title="第二章 序贯工作流",
                core_question="如何避免多步推理失焦？",
                word_budget=5000,
            )
            bookforge_canon.register_case(
                db,
                case_id="case_semmelweis",
                title="塞麦尔维斯洗手研究",
                owning_chapter_id="ch01",
                keywords=["塞麦尔维斯", "产褥热"],
            )

            ch2 = tdir / "ch02.md"
            ch2.write_text("在本章中，代理机器人再次复盘了塞麦尔维斯洗手研究的启发。\n", encoding="utf-8")
            rep = bookforge_canon.check_chapter_consistency(db, ch2, chapter_id="ch02")
            self.assertFalse(rep["ok"])
            codes = {x["code"] for x in rep["issues"]}
            self.assertIn("forbidden_term_alias_used", codes)
            self.assertIn("cross_chapter_case_collision", codes)

    def test_typst_backends_parse_and_build_commands(self) -> None:
        args = bookforge_pdf_export.parse_args(
            ["--source-md", "book.typ", "--output-pdf", "book.pdf", "--backend", "typst"]
        )
        self.assertEqual(args.backend, "typst")
        with patch.object(bookforge_pdf_export, "command_exists", return_value=True):
            cmd, err = bookforge_pdf_export.native_typst_command(
                Path("book.typ"),
                Path("book.pdf"),
                None,
                [],
                [Path(".")],
                [],
                number_sections=True,
            )
            self.assertIsNone(err)
            self.assertEqual(cmd[:2], ["typst", "compile"])

    def test_se019a_wal_pragmas_and_readonly_skips_ddl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db = tdir / "book_canon.sqlite"
            bookforge_canon.upsert_term(db, canonical="注意力机制", translation="Attention")
            with bookforge_canon._connect(db, read_only=True) as conn:
                journal = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
                sync_mode = int(conn.execute("PRAGMA synchronous").fetchone()[0])
                busy = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
            self.assertEqual(journal, "wal")
            self.assertEqual(sync_mode, 1)
            self.assertEqual(busy, 5000)

            ch1 = tdir / "ch01.md"
            ch1.write_text("注意力机制改变了序列建模。\n", encoding="utf-8")
            with patch.object(
                bookforge_canon,
                "SCHEMA_SQL",
                "INVALID SQL THAT MUST NOT RUN WHEN TABLES EXIST;",
            ):
                rep = bookforge_canon.check_chapter_consistency(db, ch1, chapter_id="ch01")
            self.assertTrue(rep["ok"])

    def test_canon_enforces_fk_and_positive_word_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "book_canon.sqlite"
            with self.assertRaises(ValueError):
                bookforge_canon.register_chapter(
                    db,
                    chapter_id="ch01",
                    title="第一章",
                    core_question="问题",
                    word_budget=0,
                )
            with self.assertRaises(ValueError):
                bookforge_canon.register_case(
                    db,
                    case_id="orphan",
                    title="孤儿案例",
                    owning_chapter_id="missing_ch",
                )
            with bookforge_canon._connect(db, read_only=True) as conn:
                fks = conn.execute("PRAGMA foreign_key_list('cases')").fetchall()
            self.assertTrue(fks)
            # read_only=True on an existing WAL DB must not call PRAGMA journal_mode=WAL.
            with patch.object(bookforge_canon, "sqlite3") as mock_sql:
                import sqlite3 as real_sqlite3
                real_conn = real_sqlite3.connect(str(db))
                real_conn.row_factory = real_sqlite3.Row
                mock_sql.connect.return_value = real_conn
                with bookforge_canon._connect(db, read_only=True) as conn:
                    self.assertIsNotNone(conn)

    def test_compile_pdf_stages_output_and_preserves_existing_pdf_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "book.md"
            src.write_text("# Hello\n\nBody.\n", encoding="utf-8")
            out_pdf = root / "book.pdf"
            original = b"%PDF-1.4 valid prior bytes"
            out_pdf.write_bytes(original)
            args = bookforge_pdf_export.parse_args(
                ["--root", str(root), "--source-md", str(src), "--output-pdf", str(out_pdf), "--backend", "typst"]
            )

            def fake_fail_popen(cmd, **kwargs):
                # Even if a broken compiler writes partial bytes to the passed target, out_pdf stays intact!
                Path(cmd[-1]).write_bytes(b"corrupt partial")
                class _Proc:
                    pid = 12345
                    returncode = 1
                    def communicate(self, timeout=None):
                        return "", "boom"
                return _Proc()

            with (
                patch.object(bookforge_pdf_export, "command_exists", return_value=True),
                patch.object(bookforge_pdf_export.subprocess, "Popen", side_effect=fake_fail_popen),
            ):
                res = bookforge_pdf_export.compile_pdf(args)
            self.assertTrue(res.get("preserved_previous_pdf_on_error"))
            self.assertEqual(out_pdf.read_bytes(), original)
            staged_leftovers = list(root.glob(".book.pdf.stage-*"))
            self.assertEqual(staged_leftovers, [])


if __name__ == "__main__":
    unittest.main()

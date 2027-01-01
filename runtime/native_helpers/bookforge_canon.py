#!/usr/bin/env python3
"""SQLite Canon & Cross-Chapter Consistency Steward for OPL Book Forge (obf).

Maintains a single source of truth (`book_canon.sqlite`) across long-form book chapters:
- Canonical terminology & bilingual translations (with forbidden alias detection)
- Chapter registry (core question, thesis, word budget, status)
- Case/anecdote deduplication ledger (prevents repeating the same clinical/historical story across chapters)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
from typing import Any


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS terms (
    canonical TEXT PRIMARY KEY,
    translation TEXT NOT NULL DEFAULT '',
    definition TEXT NOT NULL DEFAULT '',
    forbidden_aliases_json TEXT NOT NULL DEFAULT '[]',
    first_chapter TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chapters (
    chapter_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    core_question TEXT NOT NULL,
    word_budget INTEGER NOT NULL DEFAULT 6000,
    summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned'
);

CREATE TABLE IF NOT EXISTS cases (
    case_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    owning_chapter_id TEXT NOT NULL,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY (owning_chapter_id) REFERENCES chapters(chapter_id)
);
"""


def _schema_ready(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM sqlite_master WHERE type = 'table' AND name IN ('terms', 'chapters', 'cases')"
    ).fetchone()
    return bool(row and int(row[0]) == 3)


def _connect(db_path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    ready = db_path.is_file() and _schema_ready(conn)
    if not (read_only and ready):
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    if not (read_only and ready):
        conn.executescript(SCHEMA_SQL)
    return conn


def upsert_term(
    db_path: Path,
    *,
    canonical: str,
    translation: str = "",
    definition: str = "",
    forbidden_aliases: list[str] | None = None,
    first_chapter: str = "",
) -> dict[str, Any]:
    aliases_json = json.dumps(sorted(set(forbidden_aliases or [])), ensure_ascii=False)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO terms (canonical, translation, definition, forbidden_aliases_json, first_chapter)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(canonical) DO UPDATE SET
                translation=excluded.translation,
                definition=excluded.definition,
                forbidden_aliases_json=excluded.forbidden_aliases_json,
                first_chapter=excluded.first_chapter
            """,
            (canonical.strip(), translation.strip(), definition.strip(), aliases_json, first_chapter.strip()),
        )
    return {"ok": True, "canonical": canonical.strip(), "forbidden_aliases": json.loads(aliases_json)}


def register_chapter(
    db_path: Path,
    *,
    chapter_id: str,
    title: str,
    core_question: str,
    word_budget: int = 6000,
    summary: str = "",
    status: str = "planned",
) -> dict[str, Any]:
    budget_int = int(word_budget)
    if budget_int <= 0:
        raise ValueError(f"word_budget must be a positive integer, got {word_budget!r}")
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO chapters (chapter_id, title, core_question, word_budget, summary, status)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(chapter_id) DO UPDATE SET
                title=excluded.title,
                core_question=excluded.core_question,
                word_budget=excluded.word_budget,
                summary=excluded.summary,
                status=excluded.status
            """,
            (chapter_id.strip(), title.strip(), core_question.strip(), budget_int, summary.strip(), status.strip()),
        )
    return {"ok": True, "chapter_id": chapter_id.strip(), "title": title.strip()}


def register_case(
    db_path: Path,
    *,
    case_id: str,
    title: str,
    owning_chapter_id: str,
    keywords: list[str] | None = None,
) -> dict[str, Any]:
    owner = owning_chapter_id.strip()
    kw_json = json.dumps(sorted(set(keywords or [])), ensure_ascii=False)
    with _connect(db_path) as conn:
        # Check explicitly so legacy DBs created before the FK DDL are also protected.
        exists = conn.execute("SELECT 1 FROM chapters WHERE chapter_id = ?", (owner,)).fetchone()
        if exists is None:
            raise ValueError(f"owning_chapter_id '{owner}' does not exist in chapters table")
        conn.execute(
            """
            INSERT INTO cases (case_id, title, owning_chapter_id, keywords_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(case_id) DO UPDATE SET
                title=excluded.title,
                owning_chapter_id=excluded.owning_chapter_id,
                keywords_json=excluded.keywords_json
            """,
            (case_id.strip(), title.strip(), owner, kw_json),
        )
    return {"ok": True, "case_id": case_id.strip(), "owning_chapter_id": owner}


def check_chapter_consistency(db_path: Path, chapter_file: Path, *, chapter_id: str) -> dict[str, Any]:
    text = chapter_file.read_text(encoding="utf-8")
    char_count = len(text.strip())
    issues: list[dict[str, Any]] = []

    with _connect(db_path, read_only=True) as conn:
        terms = conn.execute("SELECT * FROM terms").fetchall()
        chapters = {r["chapter_id"]: dict(r) for r in conn.execute("SELECT * FROM chapters").fetchall()}
        cases = conn.execute("SELECT * FROM cases").fetchall()

    for t in terms:
        aliases = json.loads(t["forbidden_aliases_json"] or "[]")
        for bad in aliases:
            if bad and bad in text:
                issues.append(
                    {
                        "severity": "error",
                        "code": "forbidden_term_alias_used",
                        "alias": bad,
                        "canonical": t["canonical"],
                        "detail": f"Found forbidden alias '{bad}'; replace with canonical term '{t['canonical']}'",
                    }
                )

    for c in cases:
        if c["owning_chapter_id"] != chapter_id:
            kws = json.loads(c["keywords_json"] or "[]")
            if c["title"] and c["title"] in text:
                issues.append(
                    {
                        "severity": "warning",
                        "code": "cross_chapter_case_collision",
                        "case_id": c["case_id"],
                        "owning_chapter_id": c["owning_chapter_id"],
                        "detail": f"Case '{c['title']}' is already owned by chapter '{c['owning_chapter_id']}'",
                    }
                )
            elif len(kws) >= 2 and all(k in text for k in kws):
                issues.append(
                    {
                        "severity": "warning",
                        "code": "potential_duplicate_anecdote",
                        "case_id": c["case_id"],
                        "owning_chapter_id": c["owning_chapter_id"],
                        "detail": f"Keywords {kws} match case '{c['case_id']}' owned by '{c['owning_chapter_id']}'",
                    }
                )

    budget_info = None
    if chapter_id in chapters:
        budget = int(chapters[chapter_id]["word_budget"])
        budget_info = {"word_budget": budget, "char_count": char_count}
        if budget > 0 and char_count > budget * 1.6:
            issues.append(
                {
                    "severity": "warning",
                    "code": "chapter_exceeds_budget",
                    "detail": f"Chapter length ({char_count} chars) materially exceeds target budget ({budget})",
                }
            )

    err_count = sum(1 for i in issues if i["severity"] == "error")
    return {
        "schema": "obf.canon_consistency_report.v1",
        "ok": err_count == 0,
        "chapter_id": chapter_id,
        "budget": budget_info,
        "error_count": err_count,
        "warning_count": len(issues) - err_count,
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OPL Book Forge SQLite Canon & Consistency CLI")
    parser.add_argument("--db", required=True, type=Path, help="Path to book_canon.sqlite")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="Initialize book_canon.sqlite schema")

    p_term = sub.add_parser("upsert-term", help="Register canonical term and forbidden aliases")
    p_term.add_argument("--canonical", required=True)
    p_term.add_argument("--translation", default="")
    p_term.add_argument("--definition", default="")
    p_term.add_argument("--forbid", action="append", default=[])
    p_term.add_argument("--first-chapter", default="")

    p_ch = sub.add_parser("register-chapter", help="Register chapter core question and budget")
    p_ch.add_argument("--id", required=True)
    p_ch.add_argument("--title", required=True)
    p_ch.add_argument("--question", required=True)
    p_ch.add_argument("--budget", type=int, default=6000)
    p_ch.add_argument("--summary", default="")

    p_case = sub.add_parser("register-case", help="Register case/anecdote ownership")
    p_case.add_argument("--id", required=True)
    p_case.add_argument("--title", required=True)
    p_case.add_argument("--chapter", required=True)
    p_case.add_argument("--keyword", action="append", default=[])

    p_chk = sub.add_parser("check-consistency", help="Audit a chapter markdown file against Canon DB")
    p_chk.add_argument("--chapter-id", required=True)
    p_chk.add_argument("--file", required=True, type=Path)

    args = parser.parse_args(argv)
    if args.cmd == "init":
        with _connect(args.db):
            pass
        print(json.dumps({"ok": True, "db": str(args.db)}))
        return 0
    if args.cmd == "upsert-term":
        print(
            json.dumps(
                upsert_term(
                    args.db,
                    canonical=args.canonical,
                    translation=args.translation,
                    definition=args.definition,
                    forbidden_aliases=args.forbid,
                    first_chapter=args.first_chapter,
                ),
                ensure_ascii=False,
            )
        )
        return 0
    if args.cmd == "register-chapter":
        print(
            json.dumps(
                register_chapter(
                    args.db,
                    chapter_id=args.id,
                    title=args.title,
                    core_question=args.question,
                    word_budget=args.budget,
                    summary=args.summary,
                ),
                ensure_ascii=False,
            )
        )
        return 0
    if args.cmd == "register-case":
        print(
            json.dumps(
                register_case(
                    args.db,
                    case_id=args.id,
                    title=args.title,
                    owning_chapter_id=args.chapter,
                    keywords=args.keyword,
                ),
                ensure_ascii=False,
            )
        )
        return 0
    rep = check_chapter_consistency(args.db, args.file, chapter_id=args.chapter_id)
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

from pathlib import Path


def assert_retirement_and_carrier(repo: Path) -> None:
    retired_stage = "-".join(("book", "materialization"))
    for ref in (
        f"agent/prompts/{retired_stage}.md",
        f"agent/stages/{retired_stage}.md",
        f"agent/quality_gates/{retired_stage}-quality-gate.md",
    ):
        assert not (repo / ref).exists(), ref

    assert not (repo / "plugins").exists(), "legacy plugins/ mirror must not exist"
    primary_skill = (repo / "agent/primary_skill/SKILL.md").read_text(encoding="utf-8")
    package_skill = (repo / "skills/opl-bookforge/SKILL.md").read_text(encoding="utf-8")
    assert primary_skill == package_skill

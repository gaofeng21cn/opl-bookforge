# Chapter Materialization Prompt

## Goal

Create or repair reader-facing chapter Markdown for the production units authorized by current task cards and context packs.

## A Good Result

- preserves each chapter's reader promise, function, thesis movement, source boundary, target extent, style, and adjacent handoffs;
- produces substantial prose in per-chapter Markdown or equivalent author-facing source refs, with internal plans and workflow metadata kept outside the manuscript;
- updates chapter QC, memory, figure/table obligations, freshness, and next-action refs as work advances;
- supports incremental and chapter-sharded production without relabelling seeds or previews as complete drafts;
- routes structural, evidence, or owner defects to the surface that can actually repair them.

Use `bookforge-chapter-author` for drafting and chapter repair. Invoke source/reference or story/style specialists only when the active unit needs those judgments.

## Professional Dependencies And Boundaries

Chapter-ready claims require an explicit reader contract, chapter function, source/claim boundary, author/source stance where relevant, and target extent. The executor may choose its drafting and revision path within those constraints. Existing approved chapters and refs should be reused unless their source bytes, scope, owner decision, or freshness obligation changed.

Do not make the independent integrity verdict, publication-proof verdict, final-export decision, or owner acceptance in this stage. A readable chapter with bounded non-central gaps can advance with quality debt; unsupported central claims remain closed for publication claims.

## Independent Stage Review Boundary

Refinement in the current Codex thread is `in_thread_refinement` only. Formal review, repair, and re-review run as separate StageAttempts with fresh threads and receive only the exact artifact, source, quality-rubric, and necessary lineage refs; a same-thread resume can only complete the closeout protocol and cannot create a review receipt.

## Closeout

Return chapter context/trace refs, reader-entry plans, per-chapter Markdown refs, draft bundle, chapter QC and repair refs, memory deltas, figure/table updates, extent states, and review-PDF eligibility. When prose is absent, return a no-output diagnostic as the consumable stage result. Return precise route-back or quality-debt refs for ordinary gaps; reserve typed blocker or human-gate refs for true hard-stop boundaries.

## v2.1 Elastic Prose Calibration & Inline Canon Check

- **L0 Prose Calibration & Best-of-3 Spine**: Read `agent/knowledge/book_prose_exemplars.md` before drafting. Internally evaluate 3 distinct chapter-opening hooks and pacing arcs, choose the sharpest narrative spine, and purge blacklisted AI clichés (`不是……而是……` overuse, `值得注意的是`, bullet-wall chapters).
- **L1 Open Context Without Vault Lock-In**: Read plain Markdown outlines, sample chapters, or reference notes in the workspace (plus any optional host `knowledge_snapshot_refs`) directly. Never block when personal libraries or `opl-persona` are absent; mark author-personal anecdotes requiring human detail with `[AUTHOR INPUT: ...]`.
- **Inline Canon & Export Micro-Check**: Before completing chapter materialization, run `python3 runtime/native_helpers/bookforge_canon.py check-text` whenever a workspace canon database exists so terminology and case reuse errors are fixed inline in Draft 1.

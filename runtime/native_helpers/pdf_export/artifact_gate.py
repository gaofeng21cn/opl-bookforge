from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from pdf_export.profile_and_assets import as_list, as_mapping, file_refs_exist, rel


ARTIFACT_ROLES = ("review_pdf", "publication_proof", "final_export")


def assess_artifact_gate(
    payload: dict[str, Any],
    args: argparse.Namespace,
    root: Path,
    rendered_inspection: dict[str, Any],
) -> None:
    role = str(payload["artifact_role"])
    requires_render = role in {"publication_proof", "final_export"}
    blockers: list[dict[str, str]] = []
    warnings: list[str] = []

    def block(blocker_type: str, message: str) -> None:
        blockers.append({"blocker_type": blocker_type, "message": message})

    if role not in ARTIFACT_ROLES:
        block("unsupported_artifact_role", f"unsupported artifact role: {role}")

    pdf = root / payload["output_pdf"]
    try:
        if not pdf.is_file():
            raise OSError("PDF is missing or is not a regular file")
        with pdf.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise OSError("invalid or empty PDF")
    except OSError as error:
        block("pdf_artifact_unreadable", f"{pdf}: {error}")

    render_status = payload.get("render_status")
    rendered_pages = payload.get("rendered_pages") or []
    if render_status == "rendered" and rendered_pages:
        if rendered_inspection.get("nonblank_pages") != len(rendered_pages):
            block("rendered_pages_blank_or_unchecked", "one or more rendered pages are blank or unreadable")
    elif requires_render or render_status != "not_requested":
        block("rendered_pages_missing", payload.get("render_error") or "PDF rendering produced no page images")
    else:
        warnings.append("review_pdf was not rendered for visual inspection")

    fonts = as_mapping(rendered_inspection.get("embedded_font_inspection"))
    font_status = rendered_inspection.get("embedded_font_status")
    if fonts.get("error") and font_status == "failed":
        block("pdf_artifact_unreadable", str(fonts["error"]))
    elif font_status == "failed" or (requires_render and rendered_pages and font_status != "passed"):
        block("rendered_page_embedded_font_status_not_passed", f"PDF font inspection reported {font_status or 'missing'}")

    markdown_refs = as_mapping(payload.get("markdown_image_refs"))
    for item in as_list(markdown_refs.get("refs")):
        if not isinstance(item, dict):
            continue
        if item.get("status") == "missing":
            block("markdown_image_ref_missing", f"Markdown image ref is missing from resource paths: {item.get('ref')}")
        if requires_render and item.get("status") == "external_or_data":
            block("markdown_image_ref_not_project_local", f"publication proof requires project-local bitmap refs: {item.get('ref')}")

    if requires_render:
        if payload.get("figure_asset_manifest_error"):
            block("figure_asset_manifest_unreadable", payload["figure_asset_manifest_error"])
        figure_summary = as_mapping(payload.get("figure_asset_manifest_summary"))
        for item in as_list(figure_summary.get("blockers")):
            if isinstance(item, dict):
                block(str(item.get("blocker_type") or "figure_asset_manifest_blocker"), str(item.get("message") or item))

        design = as_mapping(payload.get("publication_design_profile"))
        ready_refs = as_list(design.get("required_asset_ready_refs"))
        if args.figure_asset_manifest and ready_refs:
            _present, missing = file_refs_exist(ready_refs, root)
            for ref in missing:
                block("required_asset_ref_missing", f"required asset ref missing or empty: {ref}")

    payload["artifact_gate"] = {
        "status": "passed" if not blockers else "quality_debt",
        "blockers": blockers,
        "quality_debt": {
            "status": "none" if not blockers else "open",
            "blocks_stage_transition": False,
            "blocks_quality_export_or_ready_claims": bool(blockers),
        },
        "warnings": warnings,
        "claim_boundary": {
            "review_pdf_counts_as_publication_proof": False,
            "publication_proof_counts_as_final_export": False,
            "helper_receipt_counts_as_owner_acceptance": False,
        },
        "evidence_refs": {
            "publication_design_profile": rel(args.publication_design_profile.resolve(), root) if args.publication_design_profile else None,
            "publication_profile": rel(args.resolved_publication_profile, root) if args.resolved_publication_profile else None,
            "rendered_page_inspection": rel(args.rendered_page_inspection.resolve(), root) if args.rendered_page_inspection else payload.get("auto_rendered_page_inspection_ref"),
            "owner_acceptance_receipt": rel(args.owner_acceptance_receipt.resolve(), root) if args.owner_acceptance_receipt else None,
            "figure_asset_manifest": rel(args.figure_asset_manifest.resolve(), root) if args.figure_asset_manifest else None,
        },
    }

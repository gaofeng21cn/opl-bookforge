from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime" / "native_helpers"))

import bookforge_imagegen_asset as bia  # noqa: E402
import bookforge_publication_bundle as bpb  # noqa: E402


def _make_tiny_png() -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        checksum = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return len(payload).to_bytes(4, "big") + kind + payload + checksum.to_bytes(4, "big")

    header = (4).to_bytes(4, "big") + (4).to_bytes(4, "big") + b"\x08\x06\x00\x00\x00"
    rows = b"".join(b"\x00" + b"\x11\x22\x33\xff" * 4 for _ in range(4))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class TestWave5BookforgeStateMachine(unittest.TestCase):
    def test_evaluate_host_bitmap_rejects_sha256_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            png = _make_tiny_png()
            img_path = root / "fig1.png"
            img_path.write_bytes(png)
            actual_hex = hashlib.sha256(png).hexdigest()
            wrong_hex = ("0" if actual_hex[0] != "0" else "1") + actual_hex[1:]

            base_req = {
                "surface_kind": bia.REQUEST_KIND,
                "schema_version": 1,
                "host_context": {
                    "workspace_root": str(root),
                    "attempt_ref": "att-1",
                    "output_ref": "out-1",
                },
                "bitmap": {
                    "bitmap_ref": "fig1.png",
                    "sha256": f"sha256:{wrong_hex}",
                    "format": "png",
                    "media_type": "image/png",
                },
                "figure": {
                    "figure_id": "fig-1",
                    "title": "Architecture",
                    "artifact_role": "chapter_figure",
                },
            }
            mismatched = bia.evaluate_host_bitmap(base_req)
            self.assertEqual(mismatched["status"], "completed_with_quality_debt")
            self.assertIsNone(mismatched["figure_authority_receipt_candidate"])
            self.assertEqual(mismatched["quality_debt"]["code"], "bitmap_sha256_mismatch")

            base_req["bitmap"]["sha256"] = f"sha256:{actual_hex}"
            matched = bia.evaluate_host_bitmap(base_req)
            self.assertEqual(matched["status"], "figure_authority_receipt_candidate")
            self.assertIsNotNone(matched["figure_authority_receipt_candidate"])

    def test_build_bundle_isolates_stale_preexisting_outputs_when_current_run_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "book.md"
            src.write_text("# 标题\n\n正文内容。\n", encoding="utf-8")
            out_dir = root / "dist"
            out_dir.mkdir(parents=True)
            # Pre-populate stale outputs from an earlier run
            (out_dir / "book.docx").write_bytes(b"stale-docx")
            (out_dir / "book.pdf").write_bytes(b"stale-pdf")

            args = argparse.Namespace(
                root=root,
                source_md=src,
                output_dir=out_dir,
                basename="book",
                title="标题",
                author="作者",
                date="2026-12-11",
                reference_doc=None,
                fontconfig_file=None,
                soffice="soffice",
                publication_profile="bookforge-zh-a4-publication",
                publication_design_profile=None,
                figure_asset_manifest=None,
                resource_path=[root],
                number_sections=False,
                table_of_contents=False,
                manifest=None,
            )
            with mock.patch.object(bpb, "pandoc_json", side_effect=bpb.BundleError("pandoc crashed before generation")):
                res = bpb.build_bundle(args)

            self.assertEqual(res["status"], "blocked")
            self.assertEqual(res["produced_this_run"], {"docx": False, "pdf": False})
            self.assertEqual(res["output_refs"], {"docx": None, "pdf": None})
            # Stale files were neither corrupted nor falsely claimed as current outputs
            self.assertEqual((out_dir / "book.docx").read_bytes(), b"stale-docx")


if __name__ == "__main__":
    unittest.main()

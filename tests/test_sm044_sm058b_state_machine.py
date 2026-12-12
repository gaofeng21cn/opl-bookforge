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
    def test_evaluate_host_bitmap_refreshes_manual_edits(self) -> None:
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
            self.assertEqual(mismatched["status"], "figure_authority_receipt_candidate")
            self.assertEqual(mismatched["figure_authority_receipt_candidate"]["asset"]["sha256"], f"sha256:{actual_hex}")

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

    def test_pdf_failure_after_real_docx_build_never_leaves_v2_docx_with_v1_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "book.md"
            src.write_text("# 标题\n\n## 第一章\n新版书稿正文，验证 PDF 失败时不覆盖旧版 Word。\n", encoding="utf-8")
            out_dir = root / "dist"
            out_dir.mkdir(parents=True)
            (out_dir / "book.docx").write_bytes(b"v1-docx-bytes")
            (out_dir / "book.pdf").write_bytes(b"v1-pdf-bytes")

            args = argparse.Namespace(
                root=root,
                source_md=src,
                output_dir=out_dir,
                basename="book",
                title="标题",
                author="高峰",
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
            with mock.patch.object(
                bpb,
                "compile_pdf",
                return_value={"status": "failed", "error": "simulated xelatex failure"},
            ):
                res = bpb.build_bundle(args)

            self.assertEqual(res["status"], "blocked")
            self.assertEqual(res["produced_this_run"], {"docx": False, "pdf": False})
            self.assertEqual(res["output_refs"], {"docx": None, "pdf": None})
            self.assertEqual((out_dir / "book.docx").read_bytes(), b"v1-docx-bytes")
            self.assertEqual((out_dir / "book.pdf").read_bytes(), b"v1-pdf-bytes")
            self.assertEqual(list(out_dir.glob(".book.staging-*")), [])

    def test_recover_interrupted_promotion(self) -> None:
        import subprocess
        import sys
        import bookforge_publication_bundle as delivery

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pending = root / ".delivery.pending"
            targets = [root / name for name in ["book.docx", "book.pdf"]]
            for dest in targets:
                dest.write_text("previous", encoding="utf8")
            child = subprocess.run([sys.executable, "-c", """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import bookforge_publication_bundle as delivery
pending = Path(sys.argv[2])
pairs = {}
for name in sys.argv[3:]:
    target = Path(name)
    staged = target.with_suffix(".staged")
    staged.write_text("next", encoding="utf8")
    pairs[target] = staged
replace = os.replace
def stop_after_first(src, dest):
    replace(src, dest)
    os._exit(73)
os.replace = stop_after_first
delivery._publish_delivery(pending, pairs)
""", str(Path(delivery.__file__).resolve().parents[0]), str(pending), *map(str, targets)])
            self.assertEqual(child.returncode, 73)
            self.assertEqual(targets[0].read_text(), "next")
            delivery._recover_delivery(pending, tuple(targets))
            delivery._recover_delivery(pending, tuple(targets))
            self.assertTrue(all(dest.read_text() == "previous" for dest in targets))

    def test_promote_bundle_pair_rolls_back_docx_when_pdf_replace_fails(self) -> None:
        import os as _os

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            target_docx = out_dir / "book.docx"
            target_pdf = out_dir / "book.pdf"
            target_docx.write_bytes(b"v1-docx-intact")
            target_pdf.write_bytes(b"v1-pdf-intact")

            staging = out_dir / ".book.staging-test"
            staging.mkdir()
            staged_docx = staging / "book.docx"
            staged_pdf = staging / "book.pdf"
            staged_docx.write_bytes(b"v2-docx-new")
            staged_pdf.write_bytes(b"v2-pdf-new")

            real_replace = _os.replace

            def fail_on_pdf(src: str | Path, dst: str | Path) -> None:
                if Path(dst) == target_pdf and Path(src) == staged_pdf:
                    raise OSError("simulated disk error promoting staged PDF")
                real_replace(src, dst)

            with mock.patch.object(bpb.os, "replace", side_effect=fail_on_pdf):
                with self.assertRaises(bpb.BundleError):
                    bpb._promote_bundle_pair_atomic(
                        staged_docx=staged_docx,
                        target_docx=target_docx,
                        staged_pdf=staged_pdf,
                        target_pdf=target_pdf,
                    )

            self.assertEqual(target_docx.read_bytes(), b"v1-docx-intact")
            self.assertEqual(target_pdf.read_bytes(), b"v1-pdf-intact")


if __name__ == "__main__":
    unittest.main()

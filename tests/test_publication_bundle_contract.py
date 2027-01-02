import json
import sys
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile


REPO = Path(__file__).resolve().parents[1]


def test_publication_bundle_contract() -> None:
    contract = json.loads((REPO / "contracts/publication_bundle_contract.json").read_text(encoding="utf-8"))
    assert (REPO / contract["entrypoint_ref"]).is_file()
    assert (REPO / contract["table_width_filter_ref"]).is_file()
    assert contract["owning_action"] == "materialize-book"
    assert contract["content_integrity"]["minimum_source_coverage"] == 0.985
    assert {"pandoc", "xelatex", "soffice", "pdftoppm", "pdftotext", "pdffonts"} <= set(contract["required_commands"])
    assert contract["artifact_role"] == "publication_bundle"
    assert contract["quality_boundary"]["fast_path_is_orchestration_only"] is True
    assert contract["quality_boundary"]["publication_bundle_is_final_export"] is False
    assert contract["required_outputs"] == ["docx", "pdf", "bundle_manifest"]
    assert {
        "source_sha256",
        "docx_sha256",
        "pdf_sha256",
        "source_coverage_docx",
        "source_coverage_pdf",
        "pdf_font_readback",
        "docx_rendered_page_refs",
        "pdf_rendered_page_refs",
    } <= set(contract["manifest_requirements"])


def test_extraction_integrity() -> None:
    sys.path.insert(0, str(REPO / "runtime/native_helpers"))
    from bookforge_publication_bundle import source_coverage, visible_ast_text, rendered_text_integrity, MIN_SOURCE_COVERAGE
    source = "研究甲 120例 AUC 0.92 研究乙 200例 AUC 0.85"
    reordered = "研究乙 200例 AUC 0.85\n研究甲 120例 AUC 0.92"
    assert source_coverage(source, reordered) == 1.0
    assert source_coverage(source, "研究甲 120例 AUC 0.92") < MIN_SOURCE_COVERAGE
    assert source_coverage("检查检查检查", "检查") == 1 / 3
    assert source_coverage("Ⅱ期研究", "II期研\n究") == 1.0
    # A complete DOCX XML body can still render with missing Chinese glyphs.
    damaged = rendered_text_integrity("研究对象与临床终点", "人人人中中中", title="章节", author="高峰", date="2026")
    assert damaged["source_coverage"] < MIN_SOURCE_COVERAGE
    assert not damaged["title_byline_date_present"]
    intact = rendered_text_integrity("研究对象与临床终点", "章节 高峰 2026 研究对象与临床终点", title="章节", author="高峰", date="2026")
    assert intact["source_coverage"] == 1.0 and intact["title_byline_date_present"]
    ast = [{"t": "Para", "c": [
        {"t": "Str", "c": "正文"},
        {"t": "Link", "c": [["", [], []], [{"t": "Str", "c": "10.1/(23)"}], ["https://doi.org/10.1/(23)", ""]]},
        {"t": "Image", "c": [["", [], []], [{"t": "Str", "c": "替代文字"}], ["figure.svg", ""]]},
    ]}]
    visible = visible_ast_text(ast)
    assert "正文" in visible and "10.1/(23)" in visible
    assert "https" not in visible and "替代文字" not in visible and "figure.svg" not in visible


def test_caption_and_list_writer_behavior() -> None:
    if not shutil.which("pandoc"):
        raise RuntimeError("publication-bundle writer verification requires pandoc")
    source = """**表1 已给出的标题**

| 任务 | 数据 |
| --- | --- |
| 评估 | 资料 |

**图1 已给出的图题**

![图内替代文字](diagram.svg)

**普通加粗段落**

1. First reference.

2. Second reference.
"""
    command = ["pandoc", "--from=gfm+pipe_tables", "--lua-filter",
               str(REPO / "runtime/native_helpers/bookforge_table_widths.lua")]
    ast = json.loads(subprocess.run(command + ["-t", "json"], input=source,
                                   text=True, capture_output=True, check=True).stdout)
    blocks = ast["blocks"]
    assert [b["t"] for b in blocks] == ["Table", "Figure", "Para", "OrderedList"]
    assert "已给出的标题" in json.dumps(blocks[0]["c"][1], ensure_ascii=False)
    assert "已给出的图题" in json.dumps(blocks[1]["c"][1], ensure_ascii=False)
    assert "普通加粗段落" in json.dumps(blocks[2], ensure_ascii=False)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "list.docx"
        subprocess.run(command + ["-t", "docx", "-o", str(target)],
                       input="1. First reference.\n\n2. Second reference.\n",
                       text=True, capture_output=True, check=True)
        with ZipFile(target) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paragraphs = root.findall("w:body/w:p", ns)
        assert len(paragraphs) == 2
        for paragraph in paragraphs:
            assert paragraph.find("w:pPr/w:numPr", ns) is not None
            assert paragraph.find("w:pPr/w:pStyle", ns).get(f"{{{ns['w']}}}val") == "ListParagraph"


def test_docx_table_rows_keep_content_and_headers() -> None:
    sys.path.insert(0, str(REPO / "runtime/native_helpers"))
    from bookforge_publication_bundle import docx_body_readback, keep_docx_table_rows
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "table.docx"
        subprocess.run(["pandoc", "-f", "gfm", "-t", "docx", "-o", str(target)],
                       input="| 研究 | 结果 |\n| --- | --- |\n| 甲 | 120例 |\n| 乙 | 200例 |\n",
                       text=True, capture_output=True, check=True)
        before = docx_body_readback(target)
        with ZipFile(target) as archive:
            other_parts = {name: archive.read(name) for name in archive.namelist() if name != "word/document.xml"}
        keep_docx_table_rows(target)
        keep_docx_table_rows(target)
        assert docx_body_readback(target) == before
        with ZipFile(target) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
            assert all(archive.read(name) == data for name, data in other_parts.items())
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        rows = root.findall(".//w:tr", ns)
        assert len(rows) == 3
        assert rows[0].find("w:trPr/w:tblHeader", ns) is not None
        for row in rows:
            settings = row.findall("w:trPr/w:cantSplit", ns)
            assert len(settings) == 1 and settings[0].get(f"{{{ns['w']}}}val") == "1"


def test_default_resources_and_chinese_byline() -> None:
    from_ref = REPO / "runtime/native_helpers/pdf_profiles/bookforge-zh-a4-publication.json"
    profile = json.loads(from_ref.read_text(encoding="utf-8"))
    reference = from_ref.parent / profile["word_reference_doc"]
    assert reference.is_file()
    for header in profile["include_in_header"]:
        assert (from_ref.parent / header).is_file()
    with ZipFile(reference) as archive:
        document = ET.fromstring(archive.read("word/document.xml"))
        styles = ET.fromstring(archive.read("word/styles.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    size = document.find(".//w:sectPr/w:pgSz", ns)
    assert abs(int(size.get(f"{{{ns['w']}}}w")) - 11906) <= 2
    assert abs(int(size.get(f"{{{ns['w']}}}h")) - 16838) <= 2
    assert any(font.get(f"{{{ns['w']}}}eastAsia") for font in styles.findall(".//w:rFonts", ns))
    command = ["pandoc", "--from=gfm", "--to=latex", "--standalone",
               "--lua-filter", str(REPO / "runtime/native_helpers/bookforge_table_widths.lua")]
    with tempfile.TemporaryDirectory() as tmp:
        metadata = Path(tmp) / "metadata.yaml"
        metadata.write_text('author: "中山大学附属第六医院 高峰"\n', encoding="utf-8")
        output = subprocess.run(command + ["--metadata-file", str(metadata)], input="正文。\n",
                                text=True, capture_output=True, check=True).stdout
        assert "中山大学附属第六医院~高峰" in output
        metadata.write_text('author:\n  - "甲机构 张三"\n  - "乙机构 李四"\n', encoding="utf-8")
        output = subprocess.run(command + ["--metadata-file", str(metadata)], input="正文。\n",
                                text=True, capture_output=True, check=True).stdout
        assert "甲机构~张三" in output and "乙机构~李四" in output


def test_docx_notes_follow_source_anchors() -> None:
    sys.path.insert(0, str(REPO / "runtime/native_helpers"))
    from bookforge_publication_bundle import (
        BundleError, docx_body_readback, note_integrity, source_coverage, visible_ast_text,
    )
    source = ("长篇正文。" * 1000) + "甲。[^a]乙。[^b]\n\n[^a]: 甲机构，**项目记录**，2024。\n\n[^b]: 乙机构，[结果](https://example.org/b)，2025。\n"
    ast = json.loads(subprocess.run(["pandoc", "-f", "gfm", "-t", "json"], input=source,
                                    text=True, capture_output=True, check=True).stdout)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    w = "{" + ns["w"] + "}"
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "notes.docx"
        subprocess.run(["pandoc", "-f", "gfm", "-t", "docx", "-o", str(target)],
                       input=source, text=True, capture_output=True, check=True)
        with ZipFile(target) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}

        def write_variant(parts: dict[str, bytes]) -> None:
            with ZipFile(target, "w") as archive:
                for name, data in parts.items():
                    archive.writestr(name, data)

        def expect_error(parts: dict[str, bytes], message: str) -> None:
            write_variant(parts)
            try:
                docx_body_readback(target)
            except BundleError as exc:
                assert message in str(exc), str(exc)
            else:
                raise AssertionError(f"corrupt notes accepted: {message}")

        intact = docx_body_readback(target)
        assert len(intact["notes"]) == 2  # Pandoc's separator records are excluded.
        assert "项目记录" in intact["text"] and "结果" in intact["text"]
        assert source_coverage(visible_ast_text(ast["blocks"]), intact["text"]) == 1.0
        assert note_integrity(ast["blocks"], intact)["text_parity"]

        # Swapping anchors keeps every word and the global coverage score intact.
        document = ET.fromstring(original["word/document.xml"])
        anchors = document.findall(".//w:footnoteReference", ns)
        first_id, second_id = [node.get(w + "id") for node in anchors]
        anchors[0].set(w + "id", second_id)
        anchors[1].set(w + "id", first_id)
        write_variant({**original, "word/document.xml": ET.tostring(document)})
        swapped = docx_body_readback(target)
        assert source_coverage(visible_ast_text(ast["blocks"]), swapped["text"]) == 1.0
        assert note_integrity(ast["blocks"], swapped)["mismatches"] == [
            {"ordinal": 1, "kind": "footnote", "id": second_id},
            {"ordinal": 2, "kind": "footnote", "id": first_id},
        ]

        notes = ET.fromstring(original["word/footnotes.xml"])
        normal = [node for node in notes if node.get(w + "type", "normal") == "normal"]
        normal[0].find(".//w:t", ns).text = "丢失"
        write_variant({**original, "word/footnotes.xml": ET.tostring(notes)})
        damaged = docx_body_readback(target)
        assert source_coverage(visible_ast_text(ast["blocks"]), damaged["text"]) > 0.985
        assert not note_integrity(ast["blocks"], damaged)["text_parity"]

        missing_part = {name: data for name, data in original.items() if name != "word/footnotes.xml"}
        expect_error(missing_part, "reference has no definition")
        document = ET.fromstring(original["word/document.xml"])
        for parent in document.iter():
            for node in list(parent):
                if node.tag == w + "footnoteReference":
                    parent.remove(node)
        expect_error({**original, "word/document.xml": ET.tostring(document)}, "definitions have no reference")
        write_variant({**missing_part, "word/document.xml": ET.tostring(document)})
        assert not note_integrity(ast["blocks"], docx_body_readback(target))["count_parity"]

        notes = ET.fromstring(original["word/footnotes.xml"])
        notes.append(ET.fromstring(ET.tostring(normal[0])))
        expect_error({**original, "word/footnotes.xml": ET.tostring(notes)}, "duplicate id")

        # The reader also follows endnote anchors, which Word stores separately.
        document = ET.fromstring(original["word/document.xml"])
        for node in document.findall(".//w:footnoteReference", ns):
            node.tag = w + "endnoteReference"
        notes = ET.fromstring(original["word/footnotes.xml"])
        notes.tag = w + "endnotes"
        for node in notes:
            node.tag = w + "endnote"
            for marker in node.findall(".//w:footnoteRef", ns):
                marker.tag = w + "endnoteRef"
        write_variant({**missing_part, "word/document.xml": ET.tostring(document),
                       "word/endnotes.xml": ET.tostring(notes)})
        endnotes = docx_body_readback(target)
        assert all(note["kind"] == "endnote" for note in endnotes["notes"])
        assert note_integrity(ast["blocks"], endnotes)["text_parity"]


def test_render_docx_reuses_profile_and_rasterizers() -> None:
    import types
    from unittest import mock

    sys.path.insert(0, str(REPO / "runtime/native_helpers"))
    import bookforge_publication_bundle as bundle

    bundle._cleanup_libreoffice_profile_dir()
    commands: list[list[str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docx = root / "sample.docx"
        docx.write_bytes(b"docx")

        def fake_run(cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None, timeout: float | None = None, **kwargs: object):
            commands.append(cmd)
            out_dir = Path(cmd[cmd.index("--outdir") + 1])
            (out_dir / "sample.pdf").write_bytes(b"%PDF-1.4")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        def fake_pdftoppm(pdf_path: Path, output_dir: Path, *, prefix: str, dpi: int, cwd: Path, clean_existing: bool):
            out = output_dir / f"{prefix}-1.png"
            out.write_bytes(b"png")
            return [out]

        orig_run = bundle.run_command
        orig_fw = bundle.fw_render_pdf_pages
        bundle.run_command = fake_run
        bundle.fw_render_pdf_pages = fake_pdftoppm
        try:
            with mock.patch.dict(sys.modules, {"pypdfium2": None, "fitz": None}):
                pages_a = bundle.render_docx(docx, output_dir=root / "a", prefix="docx-page", cwd=root, soffice="soffice")
                pages_b = bundle.render_docx(docx, output_dir=root / "b", prefix="docx-page", cwd=root, soffice="soffice")
            assert len(pages_a) == 1 and len(pages_b) == 1
            profiles = [[arg for arg in cmd if arg.startswith("-env:UserInstallation=")][0] for cmd in commands]
            assert profiles[0] == profiles[1]
            assert "--norestore" in commands[0]
            assert not (root / "a/.libreoffice-profile").exists()
            profile_path = bundle._LO_PROFILE_DIR
            assert profile_path is not None and profile_path.is_dir()

            # Prefer in-process pypdfium2 when available.
            class FakeImage:
                def save(self, path: Path, format: str = "PNG") -> None:
                    path.write_bytes(b"pdfium-png")
                def close(self) -> None:
                    pass

            class FakeBitmap:
                def to_pil(self) -> FakeImage:
                    return FakeImage()
                def close(self) -> None:
                    pass

            class FakePage:
                def render(self, scale: float) -> FakeBitmap:
                    assert abs(scale - 180 / 72.0) < 1e-6
                    return FakeBitmap()
                def close(self) -> None:
                    pass

            class FakeDoc:
                def __init__(self, _path: str) -> None:
                    pass
                def __len__(self) -> int:
                    return 2
                def __getitem__(self, _idx: int) -> FakePage:
                    return FakePage()
                def close(self) -> None:
                    pass

            fake_pdfium = types.SimpleNamespace(PdfDocument=FakeDoc)
            bundle.fw_render_pdf_pages = lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("pdftoppm should not run"))
            with mock.patch.dict(sys.modules, {"pypdfium2": fake_pdfium, "fitz": None}):
                pages_c = bundle.render_docx(docx, output_dir=root / "c", prefix="docx-page", cwd=root, soffice="soffice")
            assert [p.name for p in pages_c] == ["docx-page-1.png", "docx-page-2.png"]
            assert all(p.read_bytes() == b"pdfium-png" for p in pages_c)

            # Fallback to fitz when pypdfium2 is unavailable.
            class FakePix:
                def save(self, path: str) -> None:
                    Path(path).write_bytes(b"fitz-png")

            class FakeFitzPage:
                def get_pixmap(self, matrix: object) -> FakePix:
                    return FakePix()

            class FakeFitzDoc:
                def __len__(self) -> int:
                    return 1
                def __iter__(self):
                    return iter([FakeFitzPage()])
                def close(self) -> None:
                    pass

            fake_fitz = types.SimpleNamespace(Matrix=lambda x, y: (x, y), open=lambda _p: FakeFitzDoc())
            with mock.patch.dict(sys.modules, {"pypdfium2": None, "fitz": fake_fitz}):
                pages_d = bundle.render_docx(docx, output_dir=root / "d", prefix="docx-page", cwd=root, soffice="soffice")
            assert [p.name for p in pages_d] == ["docx-page-1.png"]
            assert pages_d[0].read_bytes() == b"fitz-png"

            # Cleanup removes the shared profile directory.
            bundle._cleanup_libreoffice_profile_dir()
            assert not profile_path.exists()
        finally:
            bundle.run_command = orig_run
            bundle.fw_render_pdf_pages = orig_fw
            bundle._cleanup_libreoffice_profile_dir()


def test_render_docx_fontconfig_keying_and_timeout_rebuild() -> None:
    import os
    from unittest import mock

    sys.path.insert(0, str(REPO / "runtime/native_helpers"))
    import bookforge_publication_bundle as bundle

    bundle._cleanup_libreoffice_profile_dir()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docx = root / "sample.docx"
        docx.write_bytes(b"docx")
        fc_a = root / "fc-a.conf"
        fc_b = root / "fc-b.conf"
        fc_a.write_text("<fontconfig/>", encoding="utf-8")
        fc_b.write_text("<fontconfig/>", encoding="utf-8")

        prof_a1 = bundle._get_libreoffice_profile_dir(fc_a)
        assert bundle._LO_PROFILE_DIR == prof_a1
        prof_a2 = bundle._get_libreoffice_profile_dir(fc_a)
        assert prof_a1 == prof_a2
        prof_b = bundle._get_libreoffice_profile_dir(fc_b)
        assert prof_a1 != prof_b
        assert bundle._LO_PROFILE_DIR == prof_b
        assert prof_a1.is_dir() and prof_b.is_dir()
        bundle._cleanup_libreoffice_profile_dir()
        assert not prof_a1.exists() and not prof_b.exists()
        assert bundle._LO_PROFILE_DIR is None

        # Verify run_command propagates subprocess.TimeoutExpired without swallowing it.
        try:
            bundle.run_command(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                cwd=root,
                timeout=0.05,
            )
            raise AssertionError("run_command should propagate TimeoutExpired")
        except subprocess.TimeoutExpired:
            pass

        seen_profiles: list[Path | None] = []
        seen_timeouts: list[float | None] = []
        attempt = {"count": 0}
        orig_run = bundle.run_command
        orig_fw = bundle.fw_render_pdf_pages

        def timeout_then_succeed(cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None, timeout: float | None = None):
            seen_timeouts.append(timeout)
            seen_profiles.append(bundle._LO_PROFILE_DIR)
            attempt["count"] += 1
            if attempt["count"] == 1:
                raise subprocess.TimeoutExpired(cmd, timeout or 1.0)
            out_dir = Path(cmd[cmd.index("--outdir") + 1])
            (out_dir / "sample.pdf").write_bytes(b"%PDF-1.4")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        def fake_pdftoppm(pdf_path: Path, output_dir: Path, *, prefix: str, dpi: int, cwd: Path, clean_existing: bool):
            out = output_dir / f"{prefix}-1.png"
            out.write_bytes(b"png")
            return [out]

        bundle.run_command = timeout_then_succeed
        bundle.fw_render_pdf_pages = fake_pdftoppm
        try:
            with (
                mock.patch.dict(os.environ, {"BOOKFORGE_SOFFICE_TIMEOUT_SEC": "19"}, clear=False),
                mock.patch.dict(sys.modules, {"pypdfium2": None, "fitz": None}),
            ):
                try:
                    bundle.render_docx(docx, output_dir=root / "out1", prefix="docx-page", cwd=root, soffice="soffice", fontconfig=fc_a)
                    raise AssertionError("render_docx should raise BundleError on TimeoutExpired")
                except bundle.BundleError as exc:
                    assert "timed out after 19s" in str(exc)
                timed_out_profile = seen_profiles[0]
                assert timed_out_profile is not None and not timed_out_profile.exists()

                pages = bundle.render_docx(docx, output_dir=root / "out2", prefix="docx-page", cwd=root, soffice="soffice", fontconfig=fc_a)
                assert len(pages) == 1
                rebuilt_profile = seen_profiles[1]
                assert rebuilt_profile is not None and rebuilt_profile != timed_out_profile and rebuilt_profile.is_dir()
                assert seen_timeouts == [19.0, 19.0]
        finally:
            bundle.run_command = orig_run
            bundle.fw_render_pdf_pages = orig_fw
            bundle._cleanup_libreoffice_profile_dir()


if __name__ == "__main__":
    test_publication_bundle_contract()
    test_extraction_integrity()
    test_caption_and_list_writer_behavior()
    test_docx_table_rows_keep_content_and_headers()
    test_default_resources_and_chinese_byline()
    test_docx_notes_follow_source_anchors()
    test_render_docx_reuses_profile_and_rasterizers()
    test_render_docx_fontconfig_keying_and_timeout_rebuild()
    print('{"status":"passed","test":"publication_bundle_contract"}')

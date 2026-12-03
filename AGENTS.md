# OPL BookForge (OBF)

长篇书稿创作、插图资产接入与出版级 PDF 排版导出包（`opl.package.v2`）。遵循 **Progress First** 与 **本地文件归用户主权** 原则：

- **书稿与配图直改即读**：本地章节文稿与插图文件归用户所有；用户手工裁剪、批注或替换本地配图后自动按磁盘最新字节计算尺寸与 SHA-256，严禁抛 `bitmap_sha256_mismatch` 阻断排版。
- **保留核心排版引擎**：完整维护 `bookforge_pdf_export.py`、`pdf_export/`、`bookforge_imagegen_asset.py`、`bookforge_publication_bundle.py` 与 `bookforge_contribution_handler.py`。
- 修改后运行 `bash scripts/verify.sh full-local` 验证。

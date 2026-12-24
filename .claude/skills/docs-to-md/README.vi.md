# docs-to-md

Chuyển tài liệu **Word (.docx)**, **Excel (.xlsx)**, **PDF (.pdf)** và **PowerPoint (.pptx)** sang Markdown thông qua một dạng biểu diễn trung gian (IR) chung. Có thể xuất IR ra JSON để các công cụ khác (search index, chunker, pipeline LLM) dùng chung một schema cho cả bốn định dạng.

Dùng được theo ba cách: **skill cho Claude Code**, **công cụ dòng lệnh (CLI)**, hoặc **file EXE Windows chạy độc lập**.

[English](README.md)

## Tính năng

- Heading, đoạn văn, bảng, danh sách, khối code, hyperlink.
- Ảnh trong Word/PDF/PowerPoint được trích ra `images/<stem>/`: ảnh Word và PowerPoint nằm đúng vị trí gốc, còn ảnh và bảng của PDF nằm sau phần chữ của trang.
- Excel:
  - Nhận diện mục theo đánh số (`1.`, `1.1`, `１．` full-width).
  - Nhận diện bảng key/value.
  - Xử lý chữ gạch ngang.
  - Bỏ qua dòng/cột ẩn.
- PowerPoint: mỗi slide một mục, giữ bullet lồng nhau, bảng, dữ liệu biểu đồ (thành bảng), ghi chú của người thuyết trình.
- Chụp shape/sơ đồ trong Excel thành ảnh (tùy chọn, cần Windows và Microsoft Excel).
- Chuyển hàng loạt theo file, thư mục hoặc glob. Chạy song song. Chế độ `--skip-existing` bỏ qua file có output còn mới.
- Chỉnh heuristic bằng file profile JSON, không cần sửa code.

## Cài đặt

Cần Python 3.9 trở lên.

### Dùng như skill của Claude Code

Copy hoặc tạo link thư mục `docs-to-md` (thư mục chứa `SKILL.md`) vào `~/.claude/skills/docs-to-md` (dùng cho mọi project) hoặc `<project>/.claude/skills/docs-to-md` (chỉ cho một project). Sau đó, trong thư mục đó:

```bash
pip install -r requirements.txt
```

Claude sẽ tự nhận skill. Bạn chỉ cần yêu cầu, ví dụ: *"chuyển docs/spec.docx sang markdown"*.

### Dùng như CLI

Trong thư mục chứa `docs-to-md`:

```bash
pip install -e ./docs-to-md            # bản cơ bản
pip install -e "./docs-to-md[shapes]"  # thêm chụp shape Excel (Windows)

docs-to-md --help
```

Không cài cũng chạy được: `python tools/docs_to_md.py ...`.

## Cách dùng

```bash
docs-to-md report.docx                       # → outputs/report.md
docs-to-md design.xlsx --shapes              # Excel kèm sơ đồ (Windows + Excel)
docs-to-md manual.pdf -o out/                # đổi thư mục output
docs-to-md docs/ "*.pdf" -j 4 --ir           # hàng loạt, song song, xuất thêm IR JSON
docs-to-md docs/ --skip-existing             # bỏ qua file có output còn mới
docs-to-md spec.docx --verify                # in cấu trúc, không ghi file
```

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `-o, --output` | `outputs` | Thư mục output |
| `--ir` | tắt | Ghi thêm `FILE.ir.json` |
| `--parse-only` | tắt | Chỉ ghi IR, không render Markdown |
| `--verify` | tắt | In cấu trúc của file đầu tiên rồi thoát |
| `--skip-existing` | tắt | Chỉ bỏ qua file khi các output được yêu cầu đã có, được tạo từ chính file đó và không cũ hơn nó |
| `-j, --workers` | `min(4, CPU)` | Số luồng song song cho Word/PDF/PowerPoint |
| `--no-images` | tắt | Không trích ảnh (Word/PDF/PowerPoint) |
| `--shapes` | tắt | Chụp shape Excel qua COM (Windows + Excel) |
| `--strikethrough` | `remove` | Chữ gạch ngang trong Excel: `preserve` / `remove` / `ignore` |
| `--debug` | tắt | In chi tiết quá trình parse ra stderr |

### Cấu trúc output

```
outputs/
├── FILE.md
├── FILE.ir.json          (khi có --ir / --parse-only)
├── images/<stem>/        (ảnh Word / PDF / PowerPoint)
└── shapes/<stem>/        (shape Excel, khi có --shapes)
```

Schema của IR và toàn bộ quy tắc cho từng định dạng nằm trong [references/converter-internals.md](references/converter-internals.md).

## Tùy chỉnh heuristic

Giá trị mặc định nằm trong `tools/corpus_profile.py`. Để áp cho bộ tài liệu khác mà không sửa code, đặt biến môi trường `DOCS_TO_MD_PROFILE` trỏ tới một file JSON ghi đè các key cần đổi:

```json
{
  "DOC_TYPE_KEYWORDS": [["SPEC", "SPEC"]],
  "DEFAULT_TAGS": ["my-docs"]
}
```

```powershell
$env:DOCS_TO_MD_PROFILE = "my.profile.json"; docs-to-md docs/
```

File `*.profile.json` đã nằm trong `.gitignore`, nên profile riêng của từng dự án (có thể chứa thuật ngữ khách hàng) sẽ không bị commit.

## Build EXE cho Windows

Trong thư mục chứa `SKILL.md`, dùng đúng phiên bản thư viện của bản phát hành trong một môi trường ảo mới:

```powershell
python -m venv --clear $env:TEMP\docs-to-md-build
& $env:TEMP\docs-to-md-build\Scripts\python -m pip install -r build/requirements-build.txt
& $env:TEMP\docs-to-md-build\Scripts\pyinstaller build/docs-to-md.spec --noconfirm --clean --workpath build/work --distpath dist
# → dist/docs-to-md/docs-to-md.exe (+ _internal/, khoảng 90 MB)

# kiểm tra exe: Markdown phải giống bản Python, mỗi định dạng một file
$env:DOCS_TO_MD_EXE = "dist/docs-to-md/docs-to-md.exe"
& $env:TEMP\docs-to-md-build\Scripts\python -m pytest tests/test_exe.py
```

Copy nguyên thư mục `dist/docs-to-md/` sang máy khác là chạy được, máy đó không cần cài Python. Để cập nhật skill `docs-to-md-exe` bằng bản này, làm theo bước 6 của mục "Change the converter: steps" trong [SKILL.md](SKILL.md).

## Phát triển

```bash
pip install -e ".[test]"
pytest
```

Test tự sinh file `.docx` / `.xlsx` / `.pdf` / `.pptx`, nên repo không chứa tài liệu thật nào.

## Giới hạn

- PDF:
  - Không có OCR, nên PDF scan gần như không lấy được chữ.
  - Layout nhiều cột phức tạp được đọc theo thứ tự block.
- Chụp shape Excel cần Windows, `pywin32` và Microsoft Excel.
- PowerPoint: thứ tự đọc dựa trên hình học (chia cột trước, rồi hàng), bố cục lạ vẫn có thể đọc lệch; bỏ chân trang lặp và số trang; bỏ qua SmartArt và shape vẽ không có chữ; ảnh `.wmf` / `.emf` giữ nguyên định dạng, có thể không hiển thị ở mọi trình xem Markdown.
- Không hỗ trợ `.doc` / `.xls` / `.ppt` đời cũ. Hãy lưu lại thành `.docx` / `.xlsx` / `.pptx` trước.

## Giấy phép

[MIT](LICENSE)

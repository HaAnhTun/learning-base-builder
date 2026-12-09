# udemy-learning

Skill nhóm `academy` của repo skill cá nhân ([README gốc](../../../README.md)). Các lệnh dưới đây chạy từ gốc repo; ở chỗ khác, thay `.claude/skills/udemy-learning/` bằng đường dẫn tới thư mục skill.

Biến transcript khóa học Udemy thành kho kiến thức cá nhân (SQLite). Đặc tả: [docs/SPEC.md](docs/SPEC.md).

Xuất Markdown sạch cho NotebookLM/LLM và tải thêm quiz, bài kiểm tra, tài liệu đính kèm của khóa. Phần trích xuất từ vựng/kiến thức bằng AI đã bỏ khỏi mã nguồn (bản cuối nằm trong lịch sử git, commit `a1d3bc5`).

Gọi tay bằng `/udemy-learning` trong Claude Code, hoặc chạy trực tiếp `udemy.py`. Dữ liệu (`data/`) và token (`config.local.yaml`) nằm ở thư mục bạn đứng khi chạy lệnh, không nằm trong thư mục skill.

Trạng thái: đăng nhập Udemy, tải transcript + quiz + bài kiểm tra + tài liệu đính kèm, Clean Dataset, xuất Markdown cho NotebookLM. Toàn bộ chạy bằng Python, không cần AI.

## Cài đặt

Yêu cầu Python 3.10–3.14.

```bash
pip install -r .claude/skills/udemy-learning/requirements.txt
```

Playwright chỉ cần cho lệnh `login` và dùng Chrome hoặc Edge đã cài sẵn trên máy — không cần `playwright install`.

## Lấy token Udemy

**Dùng Udemy Business** (`<công-ty>.udemy.com`): trước khi login, tạo `config.local.yaml` với

```yaml
udemy:
  base_url: https://<công-ty>.udemy.com
```

Token của portal Business khác token của www.udemy.com.

### Cách 1 — tự động (khuyên dùng)

```bash
python .claude/skills/udemy-learning/udemy.py login
```

Một cửa sổ Chrome/Edge mở ra trang Udemy. Đăng nhập như bình thường (đăng nhập bằng mã gửi qua email hoạt động tốt; đăng nhập Google có thể bị chặn trong trình duyệt tự động). Khi đăng nhập xong, token được lưu vào `config.local.yaml` và cửa sổ tự đóng.

Profile trình duyệt được giữ ở `data/.auth/`, nên khi token hết hạn (quan sát được khoảng 28 ngày) thường chỉ cần chạy lại `login` mà không phải nhập lại.

### Cách 2 — thủ công

1. Đăng nhập Udemy trên Chrome.
2. Mở DevTools (F12) → tab **Application** → **Cookies** → `https://www.udemy.com`.
3. Copy giá trị của cookie `access_token`.
4. Sao chép `.claude/skills/udemy-learning/config.local.example.yaml` ra thư mục làm việc, đổi tên thành `config.local.yaml` và dán vào `access_token`.

Hoặc đặt biến môi trường `UDEMY_ACCESS_TOKEN` (ghi đè giá trị trong file).

> `access_token` có toàn quyền với tài khoản Udemy của bạn. Không commit `config.local.yaml`, không chia sẻ token.

## Sử dụng

```bash
python .claude/skills/udemy-learning/udemy.py fetch                         # liệt kê khóa học đã đăng ký
python .claude/skills/udemy-learning/udemy.py fetch <url|slug|id>           # tải caption tiếng Anh + quiz + bài kiểm tra + tài liệu đính kèm, rồi import
python .claude/skills/udemy-learning/udemy.py fetch <url> --lang en,vi      # nhiều ngôn ngữ; --lang all = tất cả
python .claude/skills/udemy-learning/udemy.py import data/input/<khóa>      # import file .vtt/.txt/.md tự đặt (tự làm sạch)
python .claude/skills/udemy-learning/udemy.py clean <slug> [--force]        # làm sạch lại
python .claude/skills/udemy-learning/udemy.py export notebooklm <slug>      # Markdown cho NotebookLM (--by chapter|course|lesson)
python .claude/skills/udemy-learning/udemy.py stats
```

Trong Claude Code: `/udemy-learning fetch <url>` …

File tải về nằm ở `data/input/<slug>/<locale>/NNN-<tên-bài>.vtt`, mỗi thư mục ngôn ngữ có `_manifest.json` riêng. Quiz và bài kiểm tra ở `data/input/<slug>/quizzes/NN-<tên>.json` (câu hỏi gốc, đáp án, giải thích; chỉ mục `_quizzes.json`); tài liệu đính kèm ở `data/input/<slug>/materials/` (link ngoài chỉ được ghi lại, không mở).
Chỉ ngôn ngữ trong `--lang` (mặc định `en`) được tải; thư mục ngôn ngữ khác không bị đụng tới.

Làm quiz: mở `.claude/skills/udemy-learning/quiz.html` bằng trình duyệt (hoặc gõ `/udemy-learning quiz`) (bấm đúp, hoặc Live Preview của VS Code), bấm "Chọn thư mục quizzes" và trỏ vào `data/input/<slug>/quizzes`. Mỗi quiz có hai cách làm: **Luyện tập** (chọn đáp án là hiện đúng/sai và giải thích ngay, dùng được cho cả Practice Exam; có thanh chọn câu bên trái, tô xanh/đỏ theo kết quả, để nhảy tới câu khác hoặc xem lại câu cũ) và **Làm bài** (quiz thường bấm "Kiểm tra đáp án" từng câu như Udemy; Practice Exam chấm cuối bài, có đồng hồ, đánh dấu câu, bảng số câu, thống kê theo miền D1–D5). Chạy hoàn toàn trong trình duyệt, không gửi dữ liệu đi.

File tự đặt: `data/input/<khóa>/<lang>/bai-01.vtt` (hoặc đặt phẳng trong `data/input/<khóa>/`).
Chạy lại `fetch`/`import` không tạo bản ghi trùng.

Dữ liệu: `data/input` (raw, không bao giờ sửa) → `data/clean` (Clean Dataset JSON) → `data/export` (Markdown/JSON/CSV).
Upload các file trong `data/export/notebooklm/<slug>/<lang>/` lên NotebookLM (Gemini Notebook).

Chỉ dùng cho khóa học bạn đã đăng ký, phục vụ học tập cá nhân.

## Test

```bash
python -m pytest .claude/skills/udemy-learning/tests   # từ gốc repo (hoặc `python -m pytest` trong thư mục skill)
```

# Skill cá nhân cho Claude Code

Repo để tạo, kiểm thử và dùng các skill cá nhân của Claude Code. Mỗi skill là một thư mục thật trong `.claude/skills/<skill>/`, đúng chỗ Claude Code đọc, nên mở Claude Code trong repo này là dùng thử được ngay. Muốn dùng một skill ở mọi thư mục thì `scripts/link_skills.py` tạo liên kết (junction trên Windows, symlink ở nơi khác) từ `~/.claude/skills/` về đây. Sửa trong repo là có hiệu lực ngay, không phải chép.

## Các skill

Claude Code chỉ đọc skill ở đúng một cấp, nên các nhóm dưới đây chỉ để phân loại, không phải thư mục.

| Nhóm | Skill | Gọi | Việc làm |
|---|---|---|---|
| academy | [udemy-learning](.claude/skills/udemy-learning/README.md) | tay: `/udemy-learning` | Tải khóa Udemy (transcript, quiz, practice exam, tài liệu), xuất Markdown cho NotebookLM, làm quiz trong trình duyệt |
| documents | [docs-to-md](.claude/skills/docs-to-md/README.vi.md) | tự động (bản Python) | Word / Excel / PDF / PowerPoint → Markdown, dùng khi cần bản Python hoặc sửa bộ chuyển đổi |
| documents | docs-to-md-exe | tự động (mặc định trên Windows) | Như trên, bằng file exe đóng gói sẵn, không cần cài Python |
| agent-workflow | project-state | tự động + hook | Giữ trạng thái, ticket (WBS), quyết định và ghi chú qua các phiên trong `.claude/state/` |
| agent-workflow | agent-orchestration, context-discipline, prompt-craft | tay | Tài liệu tham chiếu về điều phối agent, quản lý context, viết prompt ([hướng dẫn](docs/agent-skills.md)) |
| agent-workflow | skill-auditor | tự động, hoặc `/skill-auditor <thư-mục-skill> [audit\|fix]` | Audit một skill hoặc bộ skill theo 3 tầng (skill, workflow, điều phối agent) và chuẩn CCAR-F của bốn skill trên; xuất report OK/NG/NA có bằng chứng được script kiểm chứng; sửa các finding đã duyệt rồi kiểm tra lại độc lập |

"Tự động" nghĩa là model tự gọi khi yêu cầu khớp description; "tay" nghĩa là chỉ chạy khi bạn gõ `/<tên>` (`disable-model-invocation: true`).

## Cấu trúc

```
.claude/skills/<skill>/      skill (SKILL.md, scripts, tests, tài liệu riêng)
.claude/settings.json        hook của project-state cho repo này
.claude/state/               trạng thái làm việc (STATE.md, DECISIONS.md)
scripts/link_skills.py       liên kết skill lên ~/.claude/skills/
docs/agent-skills.md         hướng dẫn nhóm agent-workflow
tests/                       test dùng chung: frontmatter mọi skill, link_skills
tests/bench/                 bộ benchmark agent (xem tests/bench/README.md)
```

## Dùng skill ở mọi thư mục (mức user)

```bash
python scripts/link_skills.py docs-to-md-exe project-state   # liên kết lên ~/.claude/skills/
python scripts/link_skills.py --status                        # skill nào đang có ở mức user
```

Một bản chép cũ đang nằm ở `~/.claude/skills/<tên>` sẽ được giữ nguyên và báo `SKIP`. Thêm `--replace` để chuyển nó sang `~/.claude/skills-backup/` rồi tạo liên kết.

project-state ở mức user còn cần đăng ký hook một lần: `python .claude/skills/project-state/scripts/install.py --user-hooks`. Sau đó, mở Claude Code ở thư mục chưa có state thì Claude sẽ hỏi một lần có bật không.

## Thêm một skill mới

1. Tạo `.claude/skills/<tên-skill>/SKILL.md`. `name` trong frontmatter phải trùng tên thư mục.
2. Mở phiên Claude Code mới trong repo để thử.
3. Thêm test cạnh skill (`.claude/skills/<tên-skill>/tests/`) và chạy `python -m pytest`.
4. Khi đã ổn, chạy `python scripts/link_skills.py <tên-skill>` nếu muốn dùng ở mọi nơi.

## Test

```bash
python -m pytest                                  # tests/ và test của project-state, udemy-learning, skill-auditor
python -m pytest .claude/skills/docs-to-md/tests  # docs-to-md (chạy riêng: có conftest riêng)
```

Cài thư viện cho từng skill theo `requirements.txt` trong thư mục của skill đó.

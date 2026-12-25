# Bộ skill làm việc với AI (agent-skills)

Trong bộ bốn skill ở `.claude/skills/`, một skill chạy tự động (`project-state`) và ba skill tham chiếu gọi tay. Hai vòng thử A/B (100 agent) không cho thấy ba skill tham chiếu làm Claude làm việc tốt hơn đáng kể, nên chúng được đặt `disable-model-invocation: true`: không tốn context mỗi phiên, gọi tay khi cần. Nguồn kiến thức: khóa CCAR (Certified Claude Architect). Các nhãn nguồn `[CCAR NN]`, `[practice]`, `[D1..D5]` đã được gỡ khỏi skill (2026-12-08) để bớt nhiễu khi model đọc.

| Skill | Việc làm | Cách dùng |
|---|---|---|
| `project-state` | Giữ state, ticket (WBS), quyết định, lịch sử và ghi chú scratchpad trong repo, tự nạp ở đầu phiên, tự cập nhật | Tự động: hook đầu phiên, cập nhật khi xong task/chốt quyết định; `/project-state init\|load\|task\|resume\|status\|update` |
| `context-discipline` | Ngân sách context, cắt tỉa output, giao việc khám phá cho subagent, fact block, nguồn trích dẫn | Gọi tay: `/context-discipline` |
| `prompt-craft` | Viết prompt, system prompt, brief cho subagent, output có cấu trúc, retry | Gọi tay: `/prompt-craft` |
| `agent-orchestration` | Chọn 1 hay nhiều agent, fan-out, xử lý lỗi, duyệt của người, checkpoint, đặt chỉ dẫn vào đúng tầng | Gọi tay: `/agent-orchestration` |
| `skill-auditor` | Áp chuẩn CCAR-F của bốn skill trên vào một skill/bộ skill khác: report OK/NG/NA có bằng chứng, sửa finding đã duyệt trên bản copy, kiểm lại độc lập | Tự động hoặc `/skill-auditor <thư-mục> [audit\|fix]` |

## Ánh xạ domain CCA-F

| Domain CCA-F | Nằm ở đâu | Cơ chế mượn từ mattpocock/skills (MIT) |
|---|---|---|
| D1 Agentic Architecture & Orchestration | `agent-orchestration` (mục Review hai trục độc lập, fan-out, lỗi, duyệt của người, checkpoint) | `code-review`: hai reviewer song song ở ngữ cảnh sạch, kiểm đầu vào một lần trước khi tản agent, không gộp kết quả |
| D2 Tool Design & MCP | Ngoài phạm vi (chỉ áp dụng khi tự xây agent bằng SDK/API) | - |
| D3 Claude Code Configuration & Workflows | `agent-orchestration/references/layer-choice.md` (đặt chỉ dẫn vào CLAUDE.md, rules, skill, subagent hay hook) | `git-guardrails-claude-code`: ví dụ luật "không bao giờ" thực thi bằng hook PreToolUse fail-closed |
| D4 Prompt Engineering & Structured Output | `prompt-craft` | - |
| D5 Context Management & Reliability | `context-discipline` (cây quyết định ở ranh giới phase) và `project-state` (state xuyên phiên) | `ask-matt`: cây quyết định ranh giới phase; `domain-modeling`: cổng 3 điều kiện cho DECISIONS.md; `handoff`: tham chiếu chứ không sao chép |

Các dòng ghi nguồn `(mattpocock/skills, MIT: <skill>)` cũng đã được gỡ khỏi skill (2026-12-08); nguồn từng thẻ xem bảng trên. Nội dung được viết lại cho khớp skill, không chép nguyên văn.

## skill-auditor

Skill áp các luật của bốn skill trên (nguồn: khóa CCAR, CCA-F D1-D5) vào một skill khác.

- Checklist `references/criteria.md`: 4 nhóm, gồm SD (tầng 1, thiết kế skill), WF (tầng 2, thiết kế workflow), AO (tầng 3, điều phối agent) và QV (kiểm soát chất lượng, xác minh). Mỗi item gắn tag 8 tiêu chí: CI Cô lập context, CE Thiết kế context, PS Trạng thái bền vững, RT Truy vết yêu cầu, DP Lập kế hoạch theo dependency, EV Xác minh bằng bằng chứng, IR Review độc lập, CG Cổng kiểm soát. Item cũng ghi luật gốc lấy từ skill nào.
- Checklist được áp lên từng đơn vị của skill đích: skill, workflow, từng step, từng điểm giao việc cho agent. Riêng step có "step card" trích nguyên văn input, output, điều kiện xong và nhánh lỗi.
- Trước khi chấm, role `flow-mapper` ghi mỗi step đọc gì, áp bao nhiêu rule, lặp mấy lần. `flow_load.py` tính tải từ số dòng thật, vẽ sơ đồ Mermaid và chỉ ra chỗ dễ giảm chất lượng kèm cách sửa (`flow.md`, mục 2 của report). Mức cao là NG ở WF-13. Đây là dự đoán từ văn bản, không phải kết quả đo.
- Item được áp theo tier T1/T2/T3, xác định từ độ phức tạp thật của việc và do một agent thứ hai xác nhận: item vượt tier tự thành NA, còn cấu trúc thừa cũng bị tính là NG.
- Script là phần "code enforces":
  - `skill_lint.py` kiểm frontmatter, đường dẫn gãy, file không được trỏ tới, đường dẫn kiểu cài đặt, secret.
  - `audit_report.py` từ chối trích dẫn không có thật trong file (lệch quá 3 dòng), từ chối cảnh người làm tự kiểm, đòi mọi cặp item × đơn vị đều có kết quả và mọi NG đều có đề xuất sửa; chặn ở cổng kiểm soát rồi xuất `report.md`.
- Một lần chạy nằm trong `output/skill-auditor/<tên>-<ngày>/` (run.json, checklist được ghim, parts/). Bị reset thì chạy lại lệnh report và tiếp tục từ dòng `[step N]` thấp nhất.
- Bản sửa luôn nằm trong `fixed/` cùng `fix.diff`, còn bản gốc giữ nguyên.

## Luồng state

- `.claude/state/STATE.md` (≤80 dòng và ≤8.000 ký tự): mục tiêu, trạng thái, việc đang làm, việc kế tiếp, việc đã xong, câu hỏi mở, ghi chú, tóm tắt phiên trước. Hook SessionStart nạp vào mọi phiên (startup, resume, clear, compact); nếu vượt giới hạn nạp thì cắt Done trước, rồi Current state và Goal & scope, rồi phần cuối của mục dài nhất còn lại; Last session luôn được giữ nguyên.
- `.claude/state/DECISIONS.md`: nhật ký quyết định (ngày, quyết định, lý do, phương án bỏ). Chỉ thêm mục, đọc khi cần.
- `.claude/state/archive/`: phần Done đã cũ.
- Board (`scripts/board.py`, quy trình ở `references/board.md`), chỉ có khi dự án dùng ticket:
  - `tickets/W1.2.md`: mỗi việc một file, id là vị trí trong WBS. `start` từ chối khi chưa ghi mục tiêu, cách kiểm chứng và quyết định trước khi làm; `done` bắt buộc có bằng chứng.
  - `BOARD.md` và `HISTORY.md` do script ghi. `scratch/` chứa file gom từ scratchpad (`gather`), bỏ qua file giống secret, file nhị phân và link.
  - `load` in những gì cần để làm tiếp, tối đa 6.000 ký tự. `link <thư-mục>` hiển thị ticket đã có ở nơi khác trong dự án, chỉ đọc.
- Hook Stop chặn dừng đúng một lần nếu file làm việc đổi mà STATE.md chưa cập nhật, hoặc STATE.md quá 80 dòng hoặc 8.000 ký tự, hoặc có commit mới chạm file dự án sau `head:`. Nếu state chứa chuỗi giống secret thì chặn mỗi lần, không in giá trị ra.
- Hook Stop còn kiểm **cấu trúc** STATE.md (đủ 8 mục bắt buộc, có `updated:` và `head:`, Done ≤10 mục, Next ≤7 mục) trong cùng lần nhắc một-lần-mỗi-phiên. Chạy tay: `python .claude/skills/project-state/scripts/state_hook.py check` in báo cáo (số dòng, cấu trúc, độ tươi, vị trí secret, không bao giờ in giá trị secret).
- `check` và hook Stop còn báo `unfilled` khi STATE.md vẫn còn dòng mẫu `<...>` hoặc dấu `?` chưa điền.
- Hook PreToolUse canh các file trong `.claude/state/` trước mỗi lần Edit/Write: từ chối nội dung giống secret, và nếu STATE.md do phiên khác ghi lần cuối thì chép bản đó sang `.claude/state/archive/STATE.prev.md` trước khi ghi đè. Lệnh Bash ghi file không đi qua lớp này, chỉ được hook Stop quét lại.
- Installer giữ bản trước của `settings.json` và `CLAUDE.md` thành `<tên>.project-state.bak`. Dự án đã cài từ trước phải chạy lại installer thì lớp canh này mới bật.
- Cảnh báo `STALE` khi state quá 14 ngày hoặc repo đã đi quá 30 commit so với `head:` đã ghi; khi chỉ có vài commit mới thì hiện một dòng `NOTE` kèm tiêu đề các commit đó để agent đối chiếu trước khi tin state.
- Agent không tự commit state; bạn quyết định khi nào commit.

## Cài vào dự án khác

```bash
python .claude/skills/project-state/scripts/install.py <thư-mục-dự-án>
```

Copy thư mục `.claude/skills/` sang dự án trước. Lệnh trên tạo khung state, gộp hook vào `.claude/settings.json` (giữ nguyên các khóa khác) và thêm khối "Working agreement" vào `CLAUDE.md`. Sau đó mở phiên mới và chạy `/project-state init` để agent điền thông tin dự án.

Lưu ý: hook chỉ chạy sau khi bạn chấp nhận hộp thoại workspace trust; hook gọi `python`, nên máy cần `python` trong PATH.

## Kiểm thử

```bash
python -m pytest .claude/skills/project-state/tests tests/test_skills_frontmatter.py
```

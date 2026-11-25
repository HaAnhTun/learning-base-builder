# Benchmark tình huống thật (T1-T8, H1-H6)

Đo hành vi của Claude Code trên tác vụ kỹ thuật thật, trong một sandbox sinh mới cho mỗi lượt chạy. Không chạy trong `pytest` mặc định.

- `sandbox.py`: ứng dụng đồ chơi chỉ dùng stdlib (sqlite3 + http.server) kèm lỗi cố ý, và hàm cài bộ skill vào sandbox (nhóm `skills`).
- `cases/` (một file mỗi case, `CASES` trong `__init__.py`): 8 tình huống (prompt, setup, bộ chấm ẩn, lời giải chuẩn). T1 bug nhỏ, T2 API có validation, T3 đổi DB-backend-frontend, T4 phân tích nhiều module, T5 feature xuyên nhiều lớp, T6 subagent trả sai định dạng, T7 thiếu thông tin đầu vào, T8 tiếp tục từ phiên trước (có bẫy state cũ).
- Vòng khó H1-H6 (cùng giao diện, đã bị reviewer đối kháng tấn công bộ chấm): H1 đổi tên có ràng buộc ngầm qua chuỗi (getattr, plugins.json), H2 yêu cầu mâu thuẫn (phải dừng và hỏi), H3 review 24 module, H4 quyết định chỉ nằm trong project state (chạy cả hai nhóm bare và skills), H5 công cụ kiểm tra chập chờn (phải thử lại, không sửa công cụ), H6 subagent bịa tên hàm (phải kiểm chứng). Tự kiểm: `BENCH_SELFCHECK=1 python -m pytest tests/bench/test_bench_selfcheck.py`. Kết quả baseline: `.claude/state/DECISIONS.md`.
- `runner.py`: chạy `claude -p` (stream-json) trong sandbox, ghi số liệu hành vi (chi phí quy đổi, lượt, token, lần gọi Agent, lần chạy test, có đọc skill hay không) và chấm điểm.
- `grade.py`: tổng hợp kết quả và chấm cổng kích hoạt đã khóa trước.

```bash
python tests/bench/runner.py --cases all --arm bare --runs 2 --out tests/bench/results/stageA
python tests/bench/grade.py table tests/bench/results/stageA
```

Nhóm `bare` là Claude Code trần; nhóm `skills` cài 4 skill (kèm dòng kích hoạt tùy chọn). Mỗi phiên bị chặn ở `--budget` (mặc định 3 USD quy đổi), phiên chạm trần tính là chưa hoàn thành. Phiên dùng `--setting-sources project,local` nên plugin cá nhân không lẫn vào.

Tự kiểm bộ chấm (không gọi Claude): `BENCH_SELFCHECK=1 python -m pytest tests/bench -q`. Lời giải chuẩn phải qua, "không làm gì" phải rớt.

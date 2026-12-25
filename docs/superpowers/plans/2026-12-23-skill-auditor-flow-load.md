# skill-auditor flow load: kế hoạch

**Spec:** ../specs/2026-12-23-skill-auditor-flow-load-design.md. Thực hiện trực tiếp trong phiên; không commit khi người dùng chưa yêu cầu.

1. [x] `scripts/flow_load.py`: `build(part, units, files, check) -> (flow, errors)`, `render(flow, lang) -> list[str]`. Kiểm: `tests/test_skill_auditor_flow.py` (cộng dồn không đếm trùng, từng loại rủi ro, hai trung bình = cao, dữ liệu sai báo lỗi, sơ đồ).
2. [x] Nối vào `audit_report.py`: PENDING/ERROR `[step 3]`, `flow.md`, mục 2 của report, auditor WF-13 khác flow-mapper. Kiểm: test chạy cả run; run cũ không bị ảnh hưởng.
3. [x] `criteria.md` v5 (WF-13), `roles.md` (Flow mapper, dòng context của auditor/verifier/reauditor/recommender), `SKILL.md` step 3, 4, 10, `docs/agent-skills.md`. Kiểm: catalogue nạp được, đủ pytest.
4. [x] Chạy thử flow-mapper trên t3 trong run folder mới. Kiểm: không ERROR, các điểm nóng khớp văn bản gốc.

**Review Focus:** file cần đọc không tồn tại trong skill; vòng lặp quay lại step trước; tiêu đề step có ký tự làm hỏng Mermaid; đọc lại cùng một file; run cũ không có `flow.json`.

# skill-auditor: sơ đồ workflow và dự đoán quá tải

Trạng thái: người dùng duyệt ngày 2026-12-23.

## Mục đích
Audit hiện bắt lỗi từng step (WF-02, WF-10, WF-12, AO-01) nhưng không cộng tải, không đếm rule phải đối chiếu, không có sơ đồ. Cần chỉ ra **chỗ nào** của workflow dễ giảm chất lượng vì tràn context hoặc việc quá nặng, và **sửa bằng cách nào** tại chỗ đó.

## Thiết kế
- Cuối step 3, sau khi danh sách unit được xác minh: role mới `flow-mapper` ghi `parts/flow.json` (mỗi step: context chạy, file đọc, input lúc chạy, số rule, vòng lặp, step kế tiếp; đều có bằng chứng).
- `scripts/flow_load.py` tính tải từ số dòng thật trong inventory, xếp mức thấp / trung bình / cao, sinh sơ đồ Mermaid và bảng rủi ro kèm cách sửa. Kết quả ở `flow.md` và mục 2 của `report.md`.
- Mục checklist mới WF-13 (scope step). NG đi qua verifier, recommender, fixer như mọi mục khác.
- Ngưỡng chỉ nằm trong `flow_load.py`; `flow.md` in lại ngưỡng cho các role đọc.

## Rủi ro → cách sửa
| Rủi ro | Trung bình | Cao | Cách sửa |
|---|---|---|---|
| Một step đọc nhiều | > 250 dòng | > 500 dòng | đọc theo phần, hoặc subagent trả bản tóm tắt |
| Context cộng dồn (báo ở step vượt ngưỡng) | > 1.000 | > 2.000 | ghi kết quả ra file, sang context mới |
| Nhiều rule một lượt | > 20 | > 40 | chia checklist theo nhóm, mỗi lượt một nhóm |
| Lặp tuần tự trên mục độc lập (từ 5 mục hoặc không rõ số) | có | – | chạy song song theo lô có giới hạn |
| Input lúc chạy không giới hạn | có | – | đặt giới hạn: mục, tìm kiếm, bộ lọc |
| Nhiều output một step | > 3 | – | tách step |

Hai rủi ro trung bình trong cùng một step tính là cao. Cao = WF-13 NG; trung bình chỉ hiện trong báo cáo.

## Giới hạn
Là dự đoán từ văn bản skill, không đo chất lượng thật. Input lúc chạy ghi "không rõ kích thước", không đoán số. Run cũ (checklist đã ghim không có WF-13) không bị đòi `flow.json`.

## Cách khác đã cân nhắc
- Chỉ thêm WF-13: rẻ hơn một subagent nhưng không có sơ đồ và số liệu, verdict dễ lệch giữa các lần chạy.
- Giao cho analyzer: tránh thêm agent nhưng làm chính analyzer quá tải.

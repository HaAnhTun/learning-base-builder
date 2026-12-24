---
title: Vì sao importer của blog không bao giờ tự publish bài
slug: importer-blog-luon-tao-ban-nhap-khong-publish
language: vi
excerpt: Bài mới import từ ZIP là bản nháp: importer không publish, không đặt ngày đăng. Mình đi qua một cách lý giải thiết kế này, và ba chỗ bạn nên tự kiểm trước khi bấm đăng.
category: Engineering
tags: import, bản nháp, quy trình
---

Tưởng tượng một cái importer nhận file ZIP rồi đăng thẳng bài lên trang: tiện, cho đến lần đầu nó đăng nhầm một bản chưa đọc lại. Blog này chọn hướng ngược lại: bài mới qua import là bản nháp. Mình đi qua ba câu hỏi: importer làm gì, thế có hợp lý không, và việc nào vẫn là của bạn.

## Importer làm gì, và cố tình không làm gì

Mỗi bài trong một lần import đi qua cùng một cửa: tạo mới thành bản nháp, hoặc cập nhật bài đã có. Mã của importer ghi thẳng rằng nó không bao giờ publish, không đổi trạng thái, không đổi tác giả, ngôn ngữ hay slug của bài đã có. Hai key `status` và `featured` trong front matter vẫn được đọc, nhưng bị bỏ qua.

:::callout{type="info" title="Slug là danh tính của bài"}
Nếu slug trùng với một bài đang có, importer hiểu đó là cập nhật bài đó. Bước preview đánh dấu "Will change" để bạn nhìn thấy trước khi xác nhận. Nếu bài đó đang publish, thay đổi lên trang ngay khi được áp dụng, nên preview cảnh báo và không tự tick file đó. Vì vậy slug nên đủ riêng, không nên là một từ trần như `guide`.
:::

## Một cách lý giải: importer kiểm định dạng, không kiểm sự thật

Tài liệu nói thẳng: import kiểm định dạng, không kiểm một câu có đúng hay không. Thêm một chi tiết dễ bỏ sót: phía backend không đọc cú pháp block. Một bài có lỗi block được trang import báo ra, còn API một mình thì không.

Điều đáng cân nhắc khi ghép hai điều đó lại: một importer tự publish có thể đưa lên trang một câu sai chưa ai đọc lại, và nếu đi qua API một mình thì cả block lỗi. Với bài mới, bản nháp đặt một con người vào giữa.

:::diagram{type=mermaid alt="Luồng của một bài mới từ ZIP đến lúc đăng: upload, preview chỉ đọc, tick và import ra bản nháp, đọc lại trong editor, rồi người bấm publish."}
flowchart LR
  A["Upload ZIP"] --> B["Preview (chỉ đọc)"]
  B --> C["Tick và Import"]
  C --> D["Bản nháp"]
  D --> E["Đọc lại trong editor"]
  E --> F["Người bấm publish"]
:::

## Ba chỗ vẫn là của bạn

:::comparison{title="Bản nháp đã làm gì và chưa làm gì"}
| Việc | Importer | Bạn |
| --- | --- | --- |
| Định dạng file, giới hạn ZIP | kiểm | sửa những gì preview báo |
| Câu viết có đúng sự thật không | không kiểm | đọc bản nháp |
| Category, bản dịch, ngày đăng | đặt category nếu file có; không liên kết bản dịch, không đặt ngày đăng | thêm category còn thiếu, liên kết bản dịch, publish trong editor |
:::

Giới hạn của gói cũng đáng nhớ: tối đa 40 entry trong một ZIP. Một gói chỉ chứa một bài, nên hai bản dịch của cùng một bài là hai gói với hai slug khác nhau.

:::file-tree{title="Một gói hợp lệ"}
- importer-blog-luon-tao-ban-nhap-khong-publish.zip
  - article.md
  - assets/
    - cover.png (tuỳ chọn)
:::

Trước khi bấm Import, thử tự hỏi hai câu: file này tạo bài mới hay sửa một bài đang publish? Còn những câu sự thật trong đó, ai đã kiểm?

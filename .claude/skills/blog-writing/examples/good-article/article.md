---
title: Vì sao importer của blog luôn tạo bản nháp, không bao giờ publish
slug: importer-blog-luon-tao-ban-nhap-khong-publish
language: vi
excerpt: Import một bài từ ZIP chỉ tạo bản nháp: không đặt ngày đăng, không publish. Mình đi qua lý do thiết kế này hợp lý, và ba chỗ bạn vẫn phải tự kiểm trước khi bấm đăng.
category: Engineering
tags: import, bản nháp, quy trình
---

Tưởng tượng một cái importer nhận file ZIP rồi đăng thẳng bài lên trang. Tiện thật, cho đến lần đầu nó đăng nhầm một bản chưa đọc lại. Blog này chọn hướng ngược lại: bài import xong luôn là bản nháp. Mình đi qua ba câu hỏi: importer làm gì, vì sao thế là hợp lý, và việc nào vẫn là của bạn.

## Importer làm gì, và cố tình không làm gì

Mỗi bài trong một lần import đi qua cùng một cửa: tạo mới thành bản nháp, hoặc cập nhật bài đã có. Mã của importer ghi thẳng rằng nó không bao giờ publish, không đổi trạng thái, không đổi tác giả, ngôn ngữ hay slug của bài đã có. Hai key `status` và `featured` trong front matter vẫn được đọc, nhưng bị bỏ qua.

:::callout{type="info" title="Slug là danh tính của bài"}
Nếu slug trùng với một bài đang có, importer hiểu đó là cập nhật bài đó. Bước preview đánh dấu "Will change" để bạn nhìn thấy trước khi xác nhận. Vì vậy slug nên đủ riêng, không nên là một từ trần như `guide`.
:::

## Vì sao thế là hợp lý: importer chỉ kiểm được hình dạng

Tài liệu nói thẳng: import kiểm định dạng, không kiểm một câu có đúng hay không. Thêm một chi tiết dễ bỏ sót: phía backend không đọc cú pháp block. Một bài có lỗi block được trang import báo ra, còn API một mình thì không.

Ghép hai điều đó lại, một importer tự publish sẽ đẩy ra trang cả những thứ không ai kiểm: câu sai sự thật, và block lỗi mà chỉ giao diện mới phát hiện. Bản nháp đặt một con người vào giữa, đúng chỗ cần.

:::diagram{type=mermaid alt="Luồng từ ZIP đến bài đã đăng: upload, preview chỉ đọc, tick và import ra bản nháp, đọc lại trong editor, rồi người bấm publish."}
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
| Định dạng file, giới hạn ZIP | kiểm | đọc lại các ghi chú của preview |
| Câu viết có đúng sự thật không | không kiểm | đọc bản nháp |
| Category, bản dịch, ngày đăng | không đặt | chọn trong editor |
:::

Giới hạn của gói cũng đáng nhớ: tối đa 40 entry trong một ZIP. Một gói chỉ chứa một bài, nên hai bản dịch của cùng một bài là hai gói với hai slug khác nhau.

:::file-tree{title="Một gói hợp lệ"}
- importer-blog-luon-tao-ban-nhap-khong-publish.zip
  - article.md
  - assets/
    - cover.png (tuỳ chọn)
:::

:::takeaways{title="Mang đi"}
- Import chỉ tạo bản nháp; việc publish luôn nằm trong editor.
- Preview chỉ đọc, đọc kỹ các ghi chú trước khi tick.
- Slug trùng nghĩa là cập nhật, nên chọn slug riêng.
:::

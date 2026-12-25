# Phòng ban và nhân viên

Cả trường dùng chung một bản UNETI AI. Quản trị tạo phòng và đặt mức quyền tối đa, trưởng phòng tự thêm người và chia quyền trong mức đó. Phần này miễn phí, không khoá.

## Bắt đầu

1. Vào **Cài đặt**, đặt mật khẩu cho tài khoản quản trị nếu chưa có.
2. Vào **Hệ thống → Phòng ban**, bấm **Tạo phòng**. Phần mềm tạo luôn bộ não cho phòng, hoặc bạn chọn bộ não có sẵn.
3. Bấm **Thêm người**, dán danh sách, mỗi dòng một người: `Họ tên, chức vụ, email`. Mỗi lần gửi tối đa 100 người.
4. Gửi mỗi đường dẫn cho đúng một người. Người đó mở ra và tự đặt mật khẩu. Đường dẫn dùng được một lần, trong 7 ngày.
5. Bấm **Quản lý** cạnh tên một người, chọn **Chỉ định trưởng phòng**.

## Ai thấy gì

| | Quản trị trường | Trưởng phòng | Nhân viên |
|---|---|---|---|
| Bộ não của phòng | Không mở được | Đọc và ghi | Đọc. Ghi khi được cấp |
| Bộ não và cuộc trò chuyện của một người | Không mở được | Không mở được | Chỉ của mình |
| Mức hoạt động | Mọi phòng, mọi người | Phòng mình | Của mình |
| Kho chung | Đọc và ghi | Đọc | Đọc |
| Thêm, khoá, xoá người | Mọi phòng | Phòng mình | Không |

Mức hoạt động gồm số lượt hỏi, lần dùng gần nhất, số ghi chú và số ghi chú vừa sửa. Không có nội dung nào đi kèm. AI của quản trị cũng không đọc được bộ não của phòng.

**Giới hạn của rào này:** đây là rào của phần mềm. Người giữ máy chủ, dùng trang Terminal hoặc cầm bản sao lưu vẫn đọc được tệp trên ổ đĩa. Quản trị đặt lại mật khẩu của một người thì vào được tài khoản đó, nhưng người ấy sẽ biết vì mật khẩu cũ hỏng ngay.

## Menu của phòng và cá nhân

Trưởng phòng và nhân viên dùng cùng một menu với quản trị:

- **Bộ não:** sơ đồ nơ-ron và tệp tin của bộ não riêng, bộ não phòng và kho chung. Đổi bộ não ở ô chọn phía trên.
- **Năng lực → Kỹ năng:** xem, tạo, sửa, bật tắt kỹ năng trong bộ não của mình.
- **Kết nối → Ứng dụng:** kết nối của mình. Trưởng phòng có thêm kết nối của phòng.
- **Hệ thống → Models:** chọn mô hình AI, thêm AI của mình. Trưởng phòng có thêm AI của phòng.

Mỗi người chỉ mở được bộ não mình có quyền. Nơi chỉ được đọc thì không lưu được. Các trang chạm tới cả máy chủ (Terminal, Trình duyệt, Plugin, Webhook, Cài đặt) chỉ quản trị thấy.

## Kỹ năng đi lên

- **Cá nhân lên phòng:** kỹ năng một người tạo ra được tự đưa vào bộ não của phòng sau khoảng một phút. Trưởng phòng đổi được sang chờ duyệt hoặc tắt.
- **Phòng lên trường:** kỹ năng của phòng chờ quản trị đọc và duyệt rồi mới vào bộ não trường. Nên giữ cách này, vì AI của quản trị chạy với toàn quyền trên máy và sẽ làm theo kỹ năng đã nhận.
- Chỉ kỹ năng đi lên, ghi chú và cuộc trò chuyện thì không.
- Phần mềm không tự ghi đè. Trùng tên với kỹ năng của người khác, hoặc bản ở trên vừa được sửa, thì bản mới chờ duyệt.

## Phân quyền từng mục

Quản trị đặt cho phòng, trưởng phòng chia lại cho từng người, không vượt được mức của phòng:

- Số lượt hỏi và số tiền API mỗi ngày.
- Ghi vào bộ não của phòng, bộ não riêng cho mỗi người.
- Từng trợ lý, từng quy trình. Quản trị chọn trong kho chung, trưởng phòng chọn trong bộ não của phòng.
- Lời nhắc, việc lặp lại, chia sẻ bằng đường dẫn, xuất tệp, hỏi qua Telegram hoặc Zalo.
- Từng mô hình AI.
- Từng kết nối: chỉ đọc, ghi thường, toàn quyền.
- Từng trang và kênh khách hàng (Fanpage, Zalo OA, bot): xem, trả lời, sửa bot.
- Quyền tự thêm AI và kết nối.

## Phòng và cá nhân tự thêm AI, kết nối

- **AI:** mỗi người thêm được khoá API hoặc gói tháng của chính mình. Trưởng phòng thêm được khoá API cho cả phòng. Lượt hỏi chạy bằng AI riêng trước, rồi tới của phòng, rồi tới của trường.
- **Kết nối:** Gmail, lịch, Drive và các ứng dụng chạy ở nhà cung cấp thì tự thêm được ngay. Loại chạy thêm chương trình trên máy chủ hoặc trỏ tới địa chỉ tự nhập thì quản trị phải mở cho từng phòng.
- Thứ một người thêm chỉ người đó dùng được, thứ của phòng chỉ phòng đó dùng được. Khi xoá người hoặc xoá phòng, chúng bị đăng xuất.
- Đừng dùng một gói tháng cá nhân cho nhiều người. Nhà cung cấp có thể khoá tài khoản.

## Xoá phòng

Bấm **Xoá phòng**, chọn chuyển mọi người sang phòng khác hoặc xoá hẳn tài khoản, rồi gõ lại tên phòng. Bộ não của phòng được giữ kín và dùng lại được khi tạo phòng mới.

## Dùng được bao nhiêu người

Phần mềm không giới hạn số tài khoản. Số người dùng thực tế phụ thuộc số người hỏi **cùng lúc**, hạn mức của tài khoản AI và cấu hình máy chủ.

Đo ngày 25/12/2026 ở bản 0.795.2, trên một máy tính để bàn (i7-13700F, Windows), 1.000 tài khoản, AI giả lập trả lời trong 3 giây, mọi người bấm gửi trong cùng một giây:

| Số người hỏi cùng lúc | Thời gian nhận đủ câu trả lời (trung vị) |
|---|---|
| 20 | 4,2 giây |
| 50 | 6,8 giây |
| 100 | 11,7 giây |
| 200 | 18,7 giây |
| 300 | 28,2 giây |

Số đo này dành cho AI gọi qua API. AI chạy bằng chương trình trên máy (như Claude Code, Codex) mở một tiến trình cho mỗi lượt hỏi nên chịu được ít người hơn nhiều.

## Lưu ý

- Máy chủ phải bật liên tục và mở qua HTTPS.
- Người đặt lại mật khẩu cho ai thì vào được tài khoản người đó. Chỉ chỉ định trưởng phòng là người tin được.
- Sao lưu cả thư mục bộ não và thư mục trạng thái của phần mềm.

# Phòng ban và nhân viên

Cả trường dùng chung một bản UNETI AI. Quản trị tạo phòng, trưởng phòng tự thêm người và chia quyền trong phòng mình. Phần này miễn phí, không khoá.

## Bắt đầu

1. Vào **Cài đặt**, đặt mật khẩu cho tài khoản quản trị nếu chưa có.
2. Tạo cho mỗi phòng một bộ não ở mục **Bộ não**.
3. Vào **Hệ thống → Phòng ban**, bấm **Tạo phòng**, chọn bộ não và mức quyền.
4. Bấm **Thêm người**, dán danh sách, mỗi dòng một người: `Họ tên, chức vụ, email`. Mỗi lần tối đa 100 người.
5. Gửi mỗi đường dẫn cho đúng một người. Người đó mở ra và tự đặt mật khẩu. Đường dẫn dùng được một lần, trong 7 ngày.
6. Bấm **Quản lý** cạnh tên một người, chọn **Chỉ định trưởng phòng**.

## Ai thấy gì

| | Quản trị | Trưởng phòng | Nhân viên |
|---|---|---|---|
| Bộ não của phòng | Mọi phòng | Phòng mình, đọc và ghi | Phòng mình, đọc. Ghi khi được cấp |
| Kho chung | Đọc và ghi | Đọc | Đọc |
| Bộ não riêng của một người | Có | Không | Chỉ của mình |
| Thêm, khoá, xoá người | Mọi phòng | Phòng mình | Không |
| Quyền tối đa của phòng, cài đặt máy, khoá AI | Có | Không | Không |

Quyền của một người không vượt được mức tối đa của phòng. Hạ mức của phòng thì cả phòng hạ theo ngay.

## Giới hạn sử dụng

- **Lượt hỏi mỗi người mỗi ngày**: mặc định 50, đặt 0 là không giới hạn.
- **Tổng lượt hỏi của cả phòng mỗi ngày**.
- **Tiền API mỗi người mỗi ngày**: tính từ lượng dùng đã ghi, nên lượt đang chạy có thể vượt mức một chút.

## Dùng được bao nhiêu người

Phần mềm không giới hạn số tài khoản. Số người dùng thực tế phụ thuộc số người hỏi **cùng lúc**, hạn mức của tài khoản AI và cấu hình máy chủ.

Đo ngày 25/12/2026 trên một máy tính để bàn (i7-13700F, Windows), 1.000 tài khoản, AI giả lập trả lời trong 3 giây, mọi người bấm gửi trong cùng một giây:

| Số người hỏi cùng lúc | Thời gian nhận đủ câu trả lời (trung vị) |
|---|---|
| 20 | 4,2 giây |
| 50 | 6,8 giây |
| 100 | 11,7 giây |
| 200 | 18,7 giây |
| 300 | 28,2 giây |

Số đo này dành cho AI gọi qua API. AI chạy bằng chương trình trên máy (như Claude Code, Codex) mở một tiến trình cho mỗi lượt hỏi nên chịu được ít người hơn nhiều.

## Lưu ý

- Máy chủ phải bật liên tục và mở qua HTTPS. Mọi lượt hỏi dùng AI mà quản trị đã kết nối.
- Người đặt lại mật khẩu cho ai thì vào được tài khoản người đó. Chỉ chỉ định trưởng phòng là người tin được.
- Đừng chọn bộ não có dữ liệu riêng làm bộ não của phòng: cả phòng đọc được toàn bộ.
- Sao lưu cả thư mục bộ não và thư mục trạng thái của phần mềm.

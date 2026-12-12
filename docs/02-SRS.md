# 02 — Software Requirements Specification (v0.3)

> Quyết định mới của chủ dự án thay FR10/UC05: n8n kích hoạt đồng bộ, giao diện hiển thị email đã phân tích với ưu tiên hiệu lực `HIGH`; không sử dụng Telegram. Đề cập Telegram bên dưới là yêu cầu lịch sử, được thay thế bởi [05-AUTOMATION.md](05-AUTOMATION.md).

Mức `P0` là bắt buộc trong MVP; mức `P1` là mở rộng chỉ thực hiện khi chủ dự án yêu cầu sau khi hoàn tất MVP. Các mã định danh dưới đây giữ cố định xuyên suốt code, `pytest`, commit và hai báo cáo HKDN.

## Yêu cầu chức năng (Functional Requirements)

| ID | Yêu cầu | Tiêu chí nghiệm thu |
|---|---|---|
| FR01 P0 | Kết nối / ngắt kết nối Gmail OAuth readonly | Kết nối thành công tài khoản thử nghiệm; ngắt kết nối xóa token mã hóa và chặn sync mới; từ chối hoặc lỗi OAuth hiển thị trạng thái rõ ràng |
| FR02 P0 | Đồng bộ `INBOX` theo batch | Hỗ trợ phân trang, cửa sổ overlap, dedupe `(account_id, gmail_message_id)`; chạy lại không tăng số bản ghi; checkpoint chỉ tiến khi batch đã lưu DB |
| FR03 P0 | Chuẩn hóa MIME `text/plain` hoặc `text/html` | Chuyển về plain text sạch, không tải ảnh/link ngoài, không thực thi HTML/script; bỏ qua attachment trong MVP; email rỗng gắn `SKIPPED_EMPTY` |
| FR04 P0 | Agent 1 (Email Intelligence Agent) phân tích | Output khớp Pydantic schema (`category`, `priority`, `requires_action`, `deadlines`, `evidence`); gọi tool riêng và lưu execution trace |
| FR05 P0 | Agent 2 (Email Assistant Agent) tóm tắt & gợi ý | Nhận email sạch + output hợp lệ của Agent 1; tóm tắt 2–5 ý trung thực theo nguồn, có `suggested_action` hoặc `null`, tạo `safe_notification_text`; lưu trace |
| FR06 P0 | Dịch tùy chọn `vi` / `en` | Không dịch toàn văn mặc định; khi yêu cầu dịch chỉ gọi Agent 2 (`TRANSLATE`), cache theo `(email_id, language, body_hash)` |
| FR07 P0 | Danh sách và chi tiết email | Phân trang (`size <= 50`), lọc theo `priority`, `category`, `status`; chi tiết hiển thị sender, subject, summary, deadlines, evidence, trace tóm tắt và link Gmail gốc |
| FR08 P0 | Thiết lập cá nhân & ghi đè ưu tiên | Lưu ngôn ngữ mặc định, chủ đề quan tâm, bật/tắt Telegram, cho phép cloud LLM, `daily_limit`; hỗ trợ user override priority không bị mất khi phân tích lại |
| FR09 P0 | Automation định kỳ qua n8n | n8n kích hoạt internal sync API mỗi 10 phút (`Asia/Ho_Chi_Minh`), ghi nhận `jobId` và trạng thái xử lý |
| FR10 P0 | Thông báo email `HIGH` qua Outbox | Outbox chống trùng bằng `dedupe_key`; lỗi Telegram không làm hỏng kết quả phân tích AI; retry có giới hạn, timeout mơ hồ chuyển `UNKNOWN` |
| FR11 P0 | Retry và theo dõi trạng thái job | Job và email lỗi lưu `error_code`, `attempts`, thời gian chạy tiếp; phân tích lại thủ công không tạo bản ghi email trùng |
| FR12 P0 | Giao diện quản lý tối giản | 3 màn hình (`Inbox`, `EmailDetail`, `Settings`); hiển thị đầy đủ trạng thái `loading` / `empty` / `error`; nút kích hoạt sync thủ công |
| FR13 P1 | Daily digest mỗi sáng | Tổng hợp từ kết quả đã lưu theo ngày địa phương `Asia/Ho_Chi_Minh`; không gửi lặp trong cùng ngày *(hoãn sau MVP)* |
| FR14 P1 | Nhắc deadline sắp tới | Chỉ nhắc deadline đã xác thực, không đánh dấu `needs_review`; không tự suy diễn giờ *(hoãn sau MVP)* |

## Use Cases cốt lõi

- **UC01 Connect**: `Settings` → bắt đầu OAuth (`/api/v1/auth/google/start`) → Google redirect về `/api/v1/auth/google/callback` → kiểm tra `state` + `PKCE` → đổi mã lấy token, mã hóa refresh token bằng `AES-256-GCM` → trạng thái tài khoản `CONNECTED`. Nếu người dùng từ chối consent, không lưu token và trả thông báo rõ ràng.
- **UC02 Sync**: Kích hoạt thủ công từ UI hoặc từ n8n (`/api/v1/internal/sync`) → trả `202 {jobId, status}` (nếu đang có job sync hoạt động thì trả lại job hiện có, không xếp chồng) → worker đọc Gmail (hoặc `FixtureAdapter` khi chạy chế độ demo giả lập) → lưu email → chạy LangGraph workflow 2 Agent → kết thúc `SUCCEEDED` hoặc `PARTIAL`.
- **UC03 Read**: Người dùng mở danh sách/chi tiết email → xem summary, mức ưu tiên hiệu lực (`user_priority ?? ai_priority`), deadlines kèm bằng chứng, cảnh báo xung đột (nếu có) và link mở Gmail gốc; nếu email đang chờ hoặc bị skip thì hiển thị rõ trạng thái.
- **UC04 Translate**: Người dùng chọn ngôn ngữ đích (`vi` hoặc `en`) → nếu đã có bản dịch khớp `(email_id, language, body_hash)` trả ngay `200`; nếu chưa có tạo job dịch (`202 jobId`) chạy Agent 2 ở chế độ `TRANSLATE`, lưu vào bảng `translations` mà không ghi đè summary.
- **UC05 Notify**: n8n gọi `POST /api/v1/internal/notifications/claim` → nhận danh sách thông báo kèm `claimToken` và `safeText` → gửi qua Telegram Bot API → gọi `ack` nếu thành công hoặc `fail` nếu thất bại; trường hợp timeout mạng không rõ Telegram đã nhận hay chưa thì đánh dấu `UNKNOWN` để tránh gửi lặp mù.
- **UC06 Override**: Người dùng chỉnh mức ưu tiên trên một email (hoặc xóa override về `null`) → cập nhật `user_priority`; không tự động đẩy lại cảnh báo cũ.
- **UC07 Disconnect & Purge**: Ngắt kết nối dừng các job mới, gọi Google revoke best-effort và xóa token mã hóa; thao tác xóa dữ liệu riêng (`DELETE /api/v1/account/data`) xóa sạch dữ liệu email/phân tích đã lưu theo xác nhận tường minh.

## Yêu cầu phi chức năng (Non-Functional Requirements)

- **NFR01 — Local-first**: Toàn bộ dịch vụ chỉ bind `127.0.0.1` (PostgreSQL `5435`, FastAPI `8088`, Vite UI `5178`, n8n `5678`); không mở cổng public ra Internet trong MVP.
- **NFR02 — Bảo mật bí mật & Log**: Toàn bộ khóa bí mật đặt trong `.env` (ngoài Git); refresh token mã hóa `AES-256-GCM`; log ứng dụng và bảng `agent_runs` tuyệt đối không chứa raw email body, OAuth token hay API key.
- **NFR03 — Timeout & Retry có kiểm soát**: Timeout mỗi lời gọi Gemini mặc định `60s` (cấu hình được); tổng số lần thử tối đa `3` lần cho lỗi mạng/tạm thời; tôn trọng `Retry-After` khi gặp `429`.
- **NFR04 — Giới hạn tải & Cắt ngắn an toàn**: Mỗi batch đồng bộ tối đa `50` email, độ đồng thời xử lý Agent mặc định `1`, giới hạn văn bản đầu vào cho LLM tối đa `12.000` ký tự; email vượt ngưỡng được cắt an toàn, gắn `truncated = true` và cảnh báo rõ bản tóm tắt/dịch dựa trên nội dung đã cắt.
- **NFR05 — Trải nghiệm bất đồng bộ**: Các thao tác chạy nền (`sync`, `analyze`, `translate` chưa có cache) trả HTTP `202 Accepted` kèm `jobId`; UI chỉ polling mỗi `3s` khi đang có job chưa kết thúc.
- **NFR06 — Migration & Kiểm thử độc lập**: Quản lý schema PostgreSQL 17 bằng **Alembic** (`alembic upgrade head`); toàn bộ unit/integration tests chạy bằng **`pytest`** với mock Gemini/Gmail/Telegram (không cần API key thật) trên database kiểm thử `_test` tách biệt hoàn toàn.
- **NFR07 — Kiểm soát chi phí**: Giới hạn mặc định tối đa `50` email được gửi qua LLM mỗi ngày (`daily_limit` chỉnh được trong `Settings`); các email vượt hạn mức giữ ở trạng thái chờ (`NEW`) cho ngày kế tiếp, không bị mất.
- **NFR08 — Khả năng truy cập cơ bản**: Form có `label`, thao tác được bằng bàn phím, bố cục responsive rõ ràng trên màn hình laptop/mobile.
- **NFR09 — Lưu giữ dữ liệu (Retention)**: Mặc định giữ `body_text` tối đa `7` ngày và giữ metadata/summary `30` ngày; có job/thao tác dọn dữ liệu quá hạn và thông báo rõ nếu yêu cầu dịch trên email đã hết hạn lưu body (cần tải lại từ Gmail nếu còn kết nối).

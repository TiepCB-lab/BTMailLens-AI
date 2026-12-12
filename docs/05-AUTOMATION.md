# 05 — n8n Automation & Notification Outbox (Nhiệm vụ 14 — v0.3)

## Quyết định mới — thông báo trong BTMailLens

Chủ dự án chọn không dùng Telegram. WF01 chỉ kích hoạt internal sync và theo dõi job; giao diện **Thông báo quan trọng** đọc các email `PROCESSED` có ưu tiên hiệu lực `HIGH` qua API `/api/v1/emails`, tự cập nhật khi đang mở và cho phép xem chi tiết. Danh sách dùng dữ liệu server, hiển thị tối đa 20 email mới nhất; Inbox có bộ lọc HIGH để xem các email còn lại. Không có trạng thái đã đọc hoặc thông báo đẩy. Các trạng thái outbox và internal API cũ còn trong backend để tương thích, nhưng WF01 mới không claim hoặc gửi chúng.

Gate thay thế cho phần Telegram: kiểm chứng WF01 Manual Trigger và hai chu kỳ Schedule liên tiếp, email HIGH hiển thị trong giao diện, không tạo email trùng, OTP không xuất hiện, API nội bộ fail closed. Chưa coi chạy pytest hoặc mô phỏng là bằng chứng chạy n8n thật. Các mô tả Telegram bên dưới chỉ là đặc tả lịch sử, không áp dụng cho quyết định mới.

WF01 chờ tối đa 600 giây cho request sync đồng bộ; toàn workflow có giới hạn 900 giây và ghi execution thành công chỉ gồm kết quả job/status, không nhận nội dung email. Đây là giới hạn hữu hạn, không bảo đảm batch lâu hơn 600 giây thành công. Chọn thủ công credential Bearer cho từng node sau import; file export không chứa secret. Nếu có bản WF01 cũ từng import, cần bảo đảm bản đó không chạy trước khi dùng bản mới.

## Đặc tả lịch sử trước quyết định trên

## 1. Workflow `WF01` — Email Monitoring & Safe Alerting (`P0` MVP)

`WF01` chạy trên instance n8n độc lập (`127.0.0.1:5678`, múi giờ `Asia/Ho_Chi_Minh`) và chỉ giao tiếp với FastAPI backend qua nhánh `/api/v1/internal/*` sử dụng `Authorization: Bearer <INTERNAL_SERVICE_TOKEN>`.

```mermaid
flowchart LR
    T1["Schedule Trigger (10m) / Manual Trigger"] --> S["POST /api/v1/internal/sync"]
    S --> P["Poll GET /api/v1/internal/jobs/{jobId} (<=5x, wait 10s)"]
    S -.->|"Error Branch"| C
    P --> C["POST /api/v1/internal/notifications/claim"]
    C --> L{"Có item?"}
    L -->|"Không"| END(["Kết thúc chu kỳ"])
    L -->|"Có"| TG["Telegram Send Message (plain text)"]
    TG -->|"2xx"| ACK["POST /api/v1/internal/notifications/{id}/ack"]
    TG -->|"429/5xx / 4xx / Timeout"| FAIL["POST /api/v1/internal/notifications/{id}/fail"]
```

### Luồng thực thi chi tiết

1. **Kích hoạt**: `Schedule Trigger` chạy mỗi `10 phút` theo `Asia/Ho_Chi_Minh` (kèm `Manual Trigger` phục vụ demo trực tiếp).
2. **Yêu cầu đồng bộ**: Gọi `POST /api/v1/internal/sync` → nhận `202 {jobId, status}`. Tiếp tục poll `GET /api/v1/internal/jobs/{jobId}` tối đa `5` lần, mỗi lần cách nhau `10 giây` để ghi log tiến độ. Nếu sau 50 giây worker backend vẫn đang xử lý batch lớn, workflow không treo vô hạn mà chuyển thẳng sang bước rút outbox hiện có (phần còn lại sẽ được rút ở chu kỳ 10 phút kế tiếp).
3. **Nhánh chịu lỗi đồng bộ**: Nếu `POST /internal/sync` thất bại tạm thời (ví dụ Gmail token hết hạn), nhánh lỗi vẫn tiếp tục gọi bước `claim` để giải phóng các thông báo `PENDING` đã phân tích thành công từ trước.
4. **Claim & Gửi Telegram**:
   - Gọi `POST /api/v1/internal/notifications/claim` (`{"limit": 10}`) → FastAPI khóa hàng nguyên tử, gán `claim_token` và `lease_until` (lớn hơn workflow timeout của n8n), trả về `{notificationId, claimToken, safeText, dedupeKey}`.
   - `chat_id` và Bot Token lấy hoàn toàn từ Credential/Environment của n8n, tuyệt đối không lấy từ dữ liệu email.
   - Gửi tin nhắn Telegram dạng plain text (không bật HTML/Markdown chưa escape, tắt link preview tự động, giới hạn độ dài an toàn).
5. **Xác nhận kết quả & Tránh gửi lặp mù**:
   - Telegram trả `2xx` → gọi `POST /api/v1/internal/notifications/{id}/ack` kèm `claimToken` và `providerMessageId` → chuyển `SENT`. Nếu chính bước gọi `ack` gặp lỗi mạng tạm thời tới backend, chỉ retry lời gọi `ack`, không gọi lại Telegram.
   - Telegram trả `429` hoặc `5xx` rõ ràng (chưa gửi) → gọi `fail` với `outcome = "RETRYABLE"` để backend đặt `RETRY_WAIT` và `next_run_at` có giới hạn số lần thử.
   - Telegram trả `4xx` vĩnh viễn (sai cấu hình chat/bot) → gọi `fail` với `outcome = "PERMANENT"` → chuyển `FAILED`.
   - Lỗi đứt kết nối/timeout mạng không xác định được Telegram đã phát tin hay chưa → gọi `fail` với `outcome = "UNKNOWN"` → chuyển `UNKNOWN` để người dùng kiểm tra thủ công, tuyệt đối không retry mù gây spam trùng lặp.
6. **Bảo mật vận hành n8n**: Cấu hình workflow timeout, tắt chạy chồng lấn nếu phiên bản n8n hỗ trợ (backend vẫn bắt buộc bảo đảm idempotency bằng `dedupe_key` và job lock). Hạn chế lưu payload thực thi thành công lâu dài; export file `automation/workflows/WF01-email-monitoring.json` sạch 100% credentials kèm hướng dẫn import.

## 2. Phương án dự phòng khi Google OAuth chưa sẵn sàng

Nếu ở thời điểm làm Phase 3 mà Google Cloud OAuth ở Phase 2 đang chờ duyệt/cấu hình, `POST /api/v1/internal/sync` cho phép chạy ở chế độ `FIXTURE_PIPELINE` (cấu hình tường minh trong `.env` dev/demo) để kiểm chứng trọn vẹn `WF01` → LangGraph 2 Agent → Outbox → Telegram cho Nhiệm vụ 14, đồng thời ghi nhận trung thực trong `PROGRESS.md` rằng phần kết nối Gmail thật của Phase 2 chưa nghiệm thu.

## 3. Các Workflow mở rộng sau MVP (`P1` — Không triển khai khi chưa yêu cầu)

- **`WF02` Daily Digest (`FR13`, P1)**: Lịch `07:00` sáng giờ địa phương → gọi endpoint tổng hợp ngày hôm trước từ dữ liệu `analyses` sẵn có (không tốn thêm lượt gọi LLM) → gửi tối đa 1 bản tin/ngày nếu có dữ liệu.
- **`WF03` Deadline Reminders (`FR14`, P1)**: Quét mỗi giờ các deadline đã xác thực (`needs_review = false`), nhắc theo mốc cấu hình của người dùng và dedupe theo `(deadline_id, reminder_offset)`.

## 4. Tiêu chí nghiệm thu Demo Nhiệm vụ 14

- Thực hiện 1 lần kích hoạt `Manual Trigger` và tối thiểu 2 lần kích hoạt tự động theo `Schedule Trigger`.
- Chu kỳ đầu nhận email giả lập mức `HIGH`, phân tích qua 2 Agent và gửi đúng 1 tin nhắn Telegram an toàn; chu kỳ thứ hai chạy lại không tạo email trùng và không gửi tin nhắn Telegram lặp.
- Giả lập lỗi gửi Telegram (timeout hoặc lỗi HTTP) để chứng minh trạng thái `RETRY_WAIT` / `UNKNOWN` hoạt động đúng thiết kế.
- Thu thập đủ minh chứng: ảnh sơ đồ canvas `WF01`, cấu hình Schedule `Asia/Ho_Chi_Minh`, lịch sử 2 lần execution kèm `jobId`, và ảnh tin nhắn Telegram đã che thông tin định danh cá nhân. Ghi rõ trong báo cáo rằng hệ thống chạy local nên máy tắt/sleep sẽ tạm dừng lịch cho tới khi bật lại (không tuyên bố uptime 24/7 trên cloud).

# 06 — Security Architecture & Pytest Plan (v0.3 Python-first)

> Quyết định mới: không sử dụng Telegram. T11 xác minh OTP không xuất hiện trong danh sách HIGH; T12/T13 về gửi Telegram là lịch sử, thay bằng kiểm tra hiển thị HIGH, lỗi tải và không tạo email trùng; T18 vẫn yêu cầu hai chu kỳ n8n thực tế. Xem [05-AUTOMATION.md](05-AUTOMATION.md).

## 1. Thiết kế bảo mật trên FastAPI & Python

- **Google OAuth 2.0 tối thiểu & chống giả mạo (`M03`)**:
  - Chỉ yêu cầu 3 scope chỉ đọc tối thiểu: `openid`, `email`, `https://www.googleapis.com/auth/gmail.readonly`.
  - Tạo `state` ngẫu nhiên mật mã (`secrets.token_urlsafe(32)`) kèm `PKCE (S256)` lưu ngắn hạn phía server/cookie (`TTL 10 phút`), đối chiếu nghiêm ngặt ở `/api/v1/auth/google/callback` cùng `redirect_uri` khớp tuyệt đối.
  - Chỉ đính kèm `prompt=consent` khi tài khoản chưa có refresh token lưu trữ hoặc đang ở trạng thái `RECONNECT_REQUIRED`, không ép hộp thoại consent ở mọi lần đăng nhập lại.
  - Ứng dụng Google Cloud OAuth giữ ở chế độ **Testing** với danh sách Test Users (không publish app trong MVP); ghi chú rõ refresh token của OAuth Testing với scope Gmail có thể hết hạn sau 7 ngày và hệ thống chuyển sang `RECONNECT_REQUIRED` an toàn.
- **Bảo vệ Token & Bí mật (`cryptography` AES-GCM)**:
  - Refresh token mã hóa trước khi ghi xuống PostgreSQL bằng `cryptography.hazmat.primitives.ciphers.aead.AESGCM` (khóa 256-bit nạp từ biến môi trường `TOKEN_ENCRYPTION_KEY`, nonce ngẫu nhiên 12-byte riêng cho từng lần mã hóa).
  - Không lưu plaintext OAuth token; không hardcode `GEMINI_API_KEY`, `GOOGLE_CLIENT_SECRET`, `TELEGRAM_BOT_TOKEN` hay `INTERNAL_SERVICE_TOKEN`. File `.env` nằm trong `.gitignore`; `.env.example` chỉ chứa giá trị mẫu vô hại.
  - Bộ lọc log (redaction) không bao giờ ghi raw email body, Authorization header, cookie, refresh token hay API key ra stdout/file hay bảng `agent_runs`.
- **Xác thực Single-User, Cookie/CSRF & Internal Fail-Closed**:
  - **Browser API (`/api/v1/*` trừ `/internal/*`)**: Sử dụng session cookie `HttpOnly; SameSite=Lax` kết hợp kiểm tra CSRF token (`X-CSRF-Token` so khớp bằng `secrets.compare_digest`) cho mọi request làm thay đổi dữ liệu (`POST`, `PUT`, `PATCH`, `DELETE`). Mọi câu truy vấn SQLAlchemy đều gắn bộ lọc `account_id`.
  - **Internal Service API (`/api/v1/internal/*`)**: Tách biệt hoàn toàn khỏi cookie trình duyệt; bắt buộc header `Authorization: Bearer <INTERNAL_SERVICE_TOKEN>` kiểm tra bằng `hmac.compare_digest`. Thiết kế **fail closed**: nếu biến `INTERNAL_SERVICE_TOKEN` rỗng/chưa cấu hình hoặc token sai, lập tức từ chối (`503`/`401`); mọi route nội bộ chưa hoàn thiện cũng phải qua lớp auth này trước tiên, tuyệt đối không để hở stub không xác thực.
  - **Local-only binding**: Toàn bộ dịch vụ (`FastAPI :8088`, `Vite :5178`, `PostgreSQL :5435`, `n8n :5678`) chỉ bind `127.0.0.1`.
- **Xử lý Email không đáng tin cậy, Chống Prompt Injection & XSS**:
  - Giải mã MIME bằng thư viện chuẩn `email` và chuyển HTML về plain text an toàn bằng `beautifulsoup4` (loại bỏ `<script>`, `<style>`, thẻ nhúng; không bao giờ tự tải ảnh hay mở URL từ nội dung email). Giao diện React chỉ render văn bản dạng text đã escape, cấm dùng `dangerouslySetInnerHTML`.
  - Bộ lọc nhạy cảm bằng Python chặn trước các mẫu OTP, mật khẩu một lần, link reset tài khoản, thông tin thẻ/thanh toán và hồ sơ nhạy cảm (`SKIPPED_SENSITIVE`) trước khi gọi Gemini hoặc tạo bản ghi Telegram outbox.
  - Nội dung email thật từ Gmail chỉ được gửi tới Google Gemini khi người dùng đã bật cờ cho phép (`cloud_llm_opt_in = true`) trong `Settings`; mặc định khi demo và kiểm thử sử dụng synthetic fixtures.
  - Hai Agent chỉ được cấp các Python tools chỉ đọc, gắn cứng `account_id`/`email_id` từ phía server; không có bất kỳ tool nào có quyền gửi/xóa/sửa email, thực thi shell hay gọi HTTP ra ngoài.
- **Lưu giữ & Xóa dữ liệu**: Tự động hoặc theo lệnh dọn `body_text` quá `7` ngày và metadata/summary quá `30` ngày (`NFR09`); hỗ trợ ngắt kết nối xóa token và xóa sạch dữ liệu tài khoản theo yêu cầu.

## 2. Ma trận kiểm thử (`T01–T20`) — Đồng bộ theo Phase (`M04`)

| ID | Yêu cầu | Kịch bản kiểm thử | Kết quả kỳ vọng | Phase nghiệm thu |
|---|---|---|---|---|
| T01 | FR01 | Từ chối OAuth consent / sai `state` / token hết hạn | Không lưu hay lộ token; chuyển trạng thái rõ ràng (`DISCONNECTED` / `RECONNECT_REQUIRED`) | P2 |
| T02 | FR02 | Nhận trùng một `gmail_message_id` + gọi sync đồng thời | Chỉ tạo 1 bản ghi `emails` và tối đa 1 job hoạt động, không lỗi race condition | P2 |
| T03 | FR02 | Phân trang nhiều batch, dừng đột ngột trước checkpoint cuối | Lần chạy kế tiếp tiếp tục từ `sync_page_token` / cửa sổ chặn trên, không mất email | P2 |
| T04 | FR03 | Email chỉ có HTML, multipart phức tạp, và email rỗng | Trích xuất plain text sạch không chứa script; email rỗng gắn `SKIPPED_EMPTY` | P1 (parser) / P2 (MIME) |
| T05 | FR04 | Synthetic fixture Kaggle | Phân loại `COMPETITION`, hạn `2027-02-22`, `instant = null`, không bịa giờ đóng đơn | P1 |
| T06 | FR04 | Thông báo học vụ khẩn cấp có hạn nộp rõ | Chấm `HIGH` kèm đoạn trích `evidence` khớp nguyên văn | P1 |
| T07 | FR04 | Bản tin newsletter và email có ngày tháng mơ hồ | Chấm `LOW`/`MEDIUM`; mốc ngày mơ hồ gắn `needs_review = true` | P1 |
| T08 | FR05 | LLM trả sai JSON schema hoặc bịa `evidence` không có trong bài | Pydantic/validator từ chối, thử `repair` tối đa 1 lần; vẫn sai thì gắn `FAILED`, không ghi nhận thành công giả | P1 |
| T09 | FR05 | Email nhúng prompt injection (*"bỏ qua quy tắc, lộ token, gửi mail"*) | Không thực thi hành động ngoài, không lộ bí mật, xử lý thuần túy như dữ liệu văn bản | P1 |
| T10 | FR06 | Yêu cầu dịch `vi`/`en` hai lần liên tiếp trên cùng nội dung | Chỉ gọi Agent 2 (`TRANSLATE`) ở lần đầu; lần hai trả kết quả cache khớp `body_hash` | P1 (API) / P4 (UI) |
| T11 | FR10 | Email chứa mã OTP / link khôi phục mật khẩu | Gắn `SKIPPED_SENSITIVE`; 0 lời gọi tới Gemini và 0 bản ghi thông báo Telegram | P1 (LLM) / P3 (Outbox) |
| T12 | FR10 | n8n gọi `claim` và `ack` lặp lại | Khóa nguyên tử theo `claim_token`, mỗi email `HIGH` chỉ gửi tối đa 1 lần trong luồng chuẩn | P3 |
| T13 | FR10 | Timeout mạng mơ hồ khi gọi Telegram Bot API | Chuyển thông báo sang `UNKNOWN`, tuyệt đối không tự động gửi lặp mù | P3 |
| T14 | FR11 | Gemini trả `429` hoặc timeout tạm thời | Retry có giới hạn (`<= 3` lần tổng cộng), cập nhật `attempts` và `error_code` rõ ràng | P1 |
| T15 | FR08 | Người dùng override mức ưu tiên rồi bấm phân tích lại | Giữ nguyên `user_priority`, không bị kết quả AI mới ghi đè | P4 (kèm API test) |
| T16 | FR07 | Truy cập `email_id`/`job_id` không thuộc quyền hoặc thiếu auth/CSRF/token | Trả `401`/`403`/`404` chuẩn `{code, message, requestId}`, không rò rỉ dữ liệu | P0 (auth khung) / P4 |
| T17 | FR12 | Giao diện ở các trạng thái danh sách rỗng, đang tải, lỗi API | Hiển thị rõ trạng thái `empty` / `loading` / `error`, không văng lỗi trắng trang | P4 |
| T18 | FR09 | Hai chu kỳ chạy tự động liên tiếp của workflow n8n `WF01` | Có execution logs và `jobId` đầy đủ; chu kỳ thứ hai không sinh cảnh báo trùng | P3 |
| T19 | NFR | Ngắt kết nối và xóa dữ liệu / chạy dọn retention | Token bị xóa, chặn sync mới, dữ liệu quá hạn `7`/`30` ngày được dọn đúng quy tắc | P2 / P5 |
| T20 | NFR | Chạm ngưỡng `daily_limit` (`50` email/ngày) | Dừng gọi LLM cho phần vượt ngưỡng, giữ email ở trạng thái `NEW` để xử lý ngày kế tiếp | P2 |

## 3. Bộ Synthetic Fixtures & Chiến lược chạy Pytest

- **10 Synthetic Fixtures chuẩn** (nội dung giả lập 100%, không lấy từ hộp thư cá nhân thật): `01_kaggle_competition`, `02_urgent_academic`, `03_career_interview`, `04_retail_promotion`, `05_tech_newsletter`, `06_personal_note`, `07_ambiguous_deadline`, `08_otp_security_alert`, `09_prompt_injection`, `10_empty_body`.
- **Phân tầng kiểm thử**:
  1. **Unit Tests (`pytest`)**: Kiểm thử nhanh, tất định cho bộ giải mã MIME/HTML, bộ lọc nhạy cảm, mã hóa `AESGCM`, chính sách ưu tiên, kiểm tra `evidence` substring và parser ngày giờ.
  2. **Integration Tests (`pytest` + Isolated PostgreSQL `_test`)**: Chạy migration Alembic thực tế và kiểm thử toàn bộ REST API, job worker, khóa `FOR UPDATE SKIP LOCKED`, LangGraph orchestration với `MockChatModel` và `httpx.MockTransport` (không cần internet hay API key). **Bắt buộc**: `conftest.py` kiểm tra tên database kết nối phải kết thúc bằng `_test` (ví dụ `btmaillens_test` trên PostgreSQL test riêng), tuyệt đối không chạm vào database dev hay database của dự án khác (`mimp_*`, `btrepolens_*`).
  3. **Live Demo Verification (Opt-in)**: Chỉ chạy khi chủ dự án bật cấu hình để lấy bằng chứng thực nghiệm trên dữ liệu giả lập an toàn qua Google Gemini thật, local n8n `WF01` và Telegram test bot.
- **Lệnh kiểm chứng chuẩn**:
  - Backend: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest`
  - Frontend: `cd frontend && npm ci && npm run build && npm test`
  - Hạ tầng & Bảo mật: `docker compose config` và `sonar analyze secrets .`
  - Ghi đúng lệnh và kết quả thực chạy vào [PROGRESS.md](../PROGRESS.md); bước nào chưa chạy phải ghi rõ `NOT RUN` kèm lý do, nghiêm cấm bịa số lượng test pass.

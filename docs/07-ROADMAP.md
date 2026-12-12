# 07 — Accelerated Python-first Roadmap (v0.3)

> Cập nhật phạm vi P3: theo quyết định chủ dự án, thay Telegram bằng danh sách email HIGH trong giao diện BTMailLens. Gate P3 cập nhật tại [05-AUTOMATION.md](05-AUTOMATION.md); các đề cập Telegram bên dưới là kế hoạch lịch sử.

Mục tiêu trọng tâm: Tận dụng tốc độ phát triển của **Python + FastAPI + LangGraph** và phương pháp **Ponytail** để có **bản demo nghiệp vụ cốt lõi của cả Nhiệm vụ 13 và Nhiệm vụ 14 trong 2–3 ngày đầu** (nếu điều kiện API/mạng thuận lợi), sau đó hoàn thiện giao diện tối giản, kiểm thử bảo mật và 2 báo cáo XeLaTeX trong tổng quỹ thời gian **4–6 ngày**.

## 1. Kế hoạch các Phase và Cổng nghiệm thu (Gates)

| Phase | Ước lượng | Phạm vi & Sản phẩm bàn giao (Deliverables) | Quality Gate nghiệm thu |
|---|---|---|---|
| **P0 — Python Foundation** | 0.5 ngày | Khởi tạo `uv` (`pyproject.toml`, `uv.lock`), FastAPI app, `pydantic-settings`, Docker Compose PostgreSQL 17 (`127.0.0.1:5435`), SQLAlchemy 2.x + Alembic revision `0001_init_schema` (9 bảng), `/health`, chuẩn lỗi `{code, message, requestId}`, phân quyền mặc định **fail closed** | `docker compose config` hợp lệ; Postgres 17 `healthy`; `ruff check` & `ruff format --check` sạch; `pytest` migrate Alembic từ DB `_test` rỗng và test health + fail-closed auth (`T16` khung) PASS; khởi tạo `graphify` |
| **P1 — Multi-Agent Core (Nhiệm vụ 13)** | 0.75–1 ngày | 10 synthetic fixtures + `FixtureAdapter`; chuẩn hóa HTML/text & lọc nhạy cảm/rỗng; Agent 1 & Agent 2 trên **LangGraph + Gemini** với tools riêng, Pydantic v2 structured output, deterministic validator và lưu trace `agent_runs`; API đọc/phân tích/dịch | `pytest` PASS cho `T04` (HTML/empty), `T05–T11`, `T14` (mock LLM); chạy kiểm chứng thực tế `>= 3` synthetic fixtures qua Gemini thật có log tool calls & handoff; đủ minh chứng lõi Nhiệm vụ 13 |
| **P2 — Gmail Integration** | 0.75–1 ngày | Google OAuth 2.0 readonly (`openid email gmail.readonly`, `state` + `PKCE`), mã hóa refresh token `AES-256-GCM`, Gmail REST v1 sync qua `httpx`, MIME parser đầy đủ, dedupe, checkpoint `sync_cursor_at`/`sync_page_token`, Postgres job worker & `daily_limit` | `pytest` PASS cho `T01–T04`, `T19` (disconnect/purge), `T20` (quota) với mock `httpx`; kết nối thử nghiệm thành công với tài khoản Google Test User khi credentials sẵn sàng |
| **P3 — Automation (Nhiệm vụ 14)** | 0.75 ngày | Internal API (`/api/v1/internal/sync`, `/jobs/{id}`, `/notifications/claim`, `ack`, `fail`) bảo vệ bằng Bearer service token; dịch vụ `n8n` (`127.0.0.1:5678`, `Asia/Ho_Chi_Minh`); workflow `WF01` gửi Telegram opt-in, xử lý retry & `UNKNOWN` | `pytest` PASS cho `T11–T13`, `T18`; chạy thực tế `Manual Trigger` + 2 chu kỳ `Schedule Trigger` liên tiếp không trùng cảnh báo; export `WF01-email-monitoring.json` không chứa secrets; đủ minh chứng lõi Nhiệm vụ 14 |
| **P4 — Minimal Frontend** | 0.75 ngày | Vite + React + TypeScript (`127.0.0.1:5178`); 3 màn hình tối giản (`Inbox`, `EmailDetail`, `Settings`), lọc/phân trang, xem summary/deadlines/evidence/trace, dịch `vi/en`, override priority, polling job `3s`, CSRF header & escaped plain text | `npm run build` & test PASS; đạt `T10` (UI), `T15–T17`; thao tác trọn luồng từ trình duyệt tới FastAPI local |
| **P5 — Testing & Hardening** | 0.5 ngày | Rà soát toàn diện bảo mật (`docs/06`), dọn dữ liệu quá hạn retention (`NFR09`), kiểm tra khởi động lạnh trọn bộ Docker Compose từ DB rỗng, Playwright smoke test (nếu cần), SonarQube & Graphify review | Toàn bộ `T01–T20` có bằng chứng kết quả thật; 0 secret rò rỉ (`sonar analyze secrets`); chốt kịch bản demo 5–7 phút |
| **P6 — Documentation & HKDN** | 0.5–1 ngày | Hoàn thiện `README.md` triển khai/troubleshooting, đóng gói minh chứng thực nghiệm đã che thông tin nhạy cảm, hoàn thành nội dung kỹ thuật và danh mục hình ảnh cho **2 báo cáo XeLaTeX riêng** (Nhiệm vụ 13 & 14) | Tài liệu khớp 100% mã nguồn thực tế; đối chiếu đầy đủ `FR01–FR12` và hạn chế còn lại; sẵn sàng nộp và bảo vệ |

## 2. Critical Path & Cơ chế linh hoạt chống nghẽn

- **Critical Path ngắn nhất để có bản demo 2 nhiệm vụ**:
  `P0 Foundation` → `P1 Multi-Agent Core (Xong lõi Nhiệm vụ 13)` → `P2 Gmail Integration` → `P3 n8n Automation (Xong lõi Nhiệm vụ 14)` → `P4 Minimal UI` → `P5/P6 Hardening & Báo cáo`.
- **Chuẩn bị song song không chờ đợi**: Chủ dự án khởi tạo Google Cloud OAuth Test Credentials và Telegram Test Bot song song ngay từ khi chạy P0/P1.
- **Quy tắc vượt nghẽn OAuth hợp lệ**: Nếu hết P1 mà Google OAuth vẫn đang vướng bước cấu hình/consent, được phép chuyển sang làm **P3 Automation chạy trên `FixtureAdapter` pipeline trước** để chốt sớm toàn bộ phần lõi và minh chứng của Nhiệm vụ 14, nhưng bắt buộc giữ trạng thái `P2` là chưa nghiệm thu trong [PROGRESS.md](../PROGRESS.md) cho tới khi test Gmail thật hoàn tất.
- **Kỷ luật phân bổ thời gian**: Tuyệt đối không sa đà làm đẹp UI hay thêm tính năng `P1` (`FR13` digest, `FR14` reminder) trước khi hai Agent LangGraph và workflow n8n `WF01` chạy ổn định có log thực chứng.

## 3. Quy tắc Checkpoint & Cắt giảm phạm vi khẩn cấp (khi chỉ còn 2 ngày)

- **Checkpoint sau mỗi Phase**: Agent báo cáo danh sách file thay đổi, lệnh và kết quả `ruff` / `pytest` / `sonar` thực tế, các mã `FR`/`T` đã đạt, vấn đề tồn đọng và hướng dẫn kiểm tra; dừng chờ chủ dự án duyệt trước khi sang phase mới. Không tự động commit hay push.
- **Phương án co gọn nếu thời gian còn dưới 2–3 ngày**: Giữ trọn vẹn `P0 + P1 (2 Agent LangGraph chạy Gemini thật trên fixtures) + P3 (n8n WF01 chạy lịch 10 phút + Telegram/local sink) + P2 (nếu kịp OAuth) + giao diện React tối giản nhất (hoặc FastAPI Swagger UI `/docs` nếu hết thời gian cho React, ghi rõ giới hạn trong báo cáo) + 2 báo cáo HKDN`. Tuyệt đối không cắt bớt 1 trong 2 Agent, không bỏ workflow định kỳ n8n và không báo cáo hoàn thành cho phần chưa xây dựng.

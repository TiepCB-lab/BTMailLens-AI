# Prompts triển khai theo từng Phase — v0.3 (Python-first)

Chạy lần lượt từng phase, không gộp nhiều phase trong một lần. Mọi phase phải tuân thủ [AGENTS.md](AGENTS.md), [FEATURE_WORKFLOW.md](docs/development/FEATURE_WORKFLOW.md), [DEFINITION_OF_DONE.md](docs/development/DEFINITION_OF_DONE.md), cập nhật [ACTIVE_FEATURE.md](docs/development/ACTIVE_FEATURE.md) và [PROGRESS.md](PROGRESS.md), dừng tại cổng nghiệm thu (gate) và không tự động commit/push.

## Prompt -1 — Skill & Environment Preflight (Chỉ đọc)

Đọc `AGENTS.md`, `README.md` và `SKILLS_SETUP.md`. Kiểm kê skill hiện có trong phiên làm việc, phiên bản Python (`3.11+`), `uv`, Docker, các cổng `5435/8088/5178/5678/9000` và trạng thái SonarQube/Graphify. Đề xuất các bước thiết lập còn thiếu cho phase sắp chạy; chưa cài đặt hoặc sửa code khi chưa được duyệt.

## Prompt 0 — Phase 0: Python Foundation

Đọc `AGENTS.md`, `README.md`, `SKILLS_SETUP.md`, toàn bộ `docs/` và `PROGRESS.md`. Kiểm tra trạng thái repo và các cổng local (`5435`, `8088`). Thiết lập công cụ/skill cần cho P0 đã được duyệt (`uv`, `modern-python`, `security-review`, đồng bộ `graphify`/`ponytail`, bật SonarQube local nếu an toàn). Chỉ triển khai **P0 Foundation**:
- Tạo `.gitignore`, `.env.example`, `docker-compose.yml` (PostgreSQL 17 bind `127.0.0.1:5435`, volume riêng, healthcheck; không ảnh hưởng container dự án khác).
- Khởi tạo `backend/` với `uv` (`pyproject.toml`, `uv.lock`), FastAPI, `pydantic-settings`, SQLAlchemy 2.x (`psycopg` v3), Alembic migration `0001_init_schema` tạo đầy đủ 9 bảng nghiệp vụ, `ruff` và `pytest`.
- Cài đặt `/api/v1/health` (và `/health`), chuẩn lỗi `{code, message, requestId}`, phân quyền mặc định **fail closed** cho `/api/v1/*` và `/api/v1/internal/*` (service token qua `hmac.compare_digest`).
- Chạy `ruff check`, `ruff format --check`, `pytest` (integration test migrate Alembic trên database `_test` tách biệt), quét secrets/SonarQube, khởi tạo `graphify extract . --code-only`, review toàn bộ diff + untracked files, cập nhật `ACTIVE_FEATURE.md` và `PROGRESS.md`, rồi dừng tại gate chờ nghiệm thu.

## Prompt 1 — Phase 1: Multi-Agent Core (Nhiệm vụ 13)

Đọc `PROGRESS.md`, `ACTIVE_FEATURE.md`, `docs/01–04`, `docs/06` và `AGENTS.md`. Chỉ triển khai **P1 Multi-Agent Core** (`FR03` phần chuẩn hóa nội dung/lọc nhạy cảm trên input, `FR04`, `FR05`, `FR06`):
- Tạo 10 synthetic email fixtures an toàn (gồm Kaggle, thông báo học vụ khẩn, phỏng vấn, khuyến mãi, newsletter, cá nhân, hạn mơ hồ, OTP, prompt injection, rỗng) và `FixtureAdapter`.
- Cài đặt bộ chuẩn hóa text/HTML an toàn (`beautifulsoup4`, không tải tài nguyên ngoài) và bộ lọc nhạy cảm (`SKIPPED_SENSITIVE`) / email rỗng (`SKIPPED_EMPTY`).
- Xây dựng **Agent 1 (Email Intelligence Agent)** và **Agent 2 (Email Assistant Agent)** bằng **LangGraph** + `langchain-google-genai` (Gemini) với system prompt, server-bound tools riêng từng agent và Pydantic v2 structured output. Hỗ trợ mock LLM mặc định khi chạy `pytest` và Gemini thật (opt-in) sau khi kiểm chứng kết hợp tool calling + structured output.
- Cài đặt kiểm tra xác định bằng Python (evidence substring, parse ngày/giờ không suy diễn timezone, phát hiện mâu thuẫn `needs_review`, giới hạn tool calls/retry), lưu kết quả + trace vào `analyses`, `deadlines`, `translations`, `agent_runs`, đánh giá outbox `notifications` và mở các API đọc/phân tích/dịch.
- Chạy `ruff`, `pytest` cho `T05–T11` và `T14`, quét SonarQube/secrets, `graphify update .`, cập nhật `PROGRESS.md` kèm hướng dẫn chụp minh chứng Nhiệm vụ 13, rồi dừng tại gate.

## Prompt 2 — Phase 2: Gmail Integration

Đọc `PROGRESS.md`, `ACTIVE_FEATURE.md`, `docs/02`, `docs/03`, `docs/06` và `AGENTS.md`. Chỉ triển khai **P2 Gmail Integration** (`FR01`, `FR02`, `FR03`, `FR11` phần sync/quota):
- Triển khai Google OAuth 2.0 chỉ đọc (`openid email https://www.googleapis.com/auth/gmail.readonly`) qua `httpx` với kiểm tra `state` + `PKCE`, lưu refresh token mã hóa `AES-256-GCM` (`cryptography`), không ép `prompt=consent` khi không cần thiết, hỗ trợ disconnect và xóa dữ liệu (`DELETE /api/v1/account/connection`, `DELETE /api/v1/account/data`).
- Triển khai MIME parser đầy đủ từ payload Gmail REST API v1, thuật toán đồng bộ batch (lần đầu 24h, overlap 5 phút, lưu nguyên tử `sync_cursor_at` + `sync_page_token`, dedupe `(account_id, gmail_message_id)`), PostgreSQL job worker (`FOR UPDATE SKIP LOCKED`, phục hồi lease hết hạn) và giới hạn quota ngày (`daily_limit`).
- Kiểm thử `T01–T04`, `T19`, `T20` với mock HTTPX transport trên DB test riêng; cung cấp hướng dẫn thiết lập Google Cloud OAuth Test User mà không yêu cầu dán secret vào chat. Chạy đầy đủ quality gates, cập nhật `PROGRESS.md` và dừng.

## Prompt 3 — Phase 3: n8n Automation & Thông báo trên BTMailLens (Nhiệm vụ 14)

Đọc `PROGRESS.md`, `ACTIVE_FEATURE.md`, `docs/03`, `docs/05`, `docs/06` và `AGENTS.md`. Theo quyết định chủ dự án, **không dùng Telegram**; WF01 gọi internal sync và giao diện hiển thị email đã phân tích có ưu tiên HIGH. Internal API vẫn fail closed; dữ liệu Gmail thật và Gemini phải tuân thủ consent hiện có. Chạy quality gates, kiểm chứng Manual Trigger và 2 chu kỳ Schedule không tạo email trùng, cập nhật `PROGRESS.md` và dừng tại gate. Các tiêu chí T12/T13 riêng Telegram trong tài liệu cũ được thay bằng xác minh danh sách HIGH, OTP bị chặn và không tạo trùng; không tuyên bố đã chạy n8n thực tế khi chưa có bằng chứng.

## Prompt 4 — Phase 4: Minimal React Frontend

Đọc `PROGRESS.md`, `ACTIVE_FEATURE.md`, `docs/02`, `docs/03`, `docs/06` và `AGENTS.md`. Tái sử dụng skill UI hiện có theo hướng tối giản. Chỉ triển khai **P4 Minimal UI** (`FR07`, `FR08`, `FR12`):
- Khởi tạo `frontend/` (Vite + React + TypeScript, port `5178`, dev proxy sang `127.0.0.1:8088`), xây dựng 3 màn hình gọn rõ: `Inbox` (lọc category/priority/status, phân trang, nút Sync thủ công + polling job 3s), `EmailDetail` (summary, deadlines, evidence, agent trace tóm tắt, dịch `vi/en`, chỉnh override priority, link mở Gmail gốc) và `Settings` (kết nối/ngắt Gmail, ngôn ngữ, chủ đề quan tâm, bật/tắt Telegram, quota ngày).
- Render toàn bộ nội dung email/AI dưới dạng plain text đã escape, gửi kèm CSRF token cho các request thay đổi dữ liệu.
- Kiểm thử `T10`, `T15–T17`, chạy `npm run build` và test frontend/backend, cập nhật `PROGRESS.md` và dừng.

## Prompt 5 — Phase 5: Testing & Hardening

Đọc `PROGRESS.md`, `docs/06-SECURITY-TEST.md` và `DEFINITION_OF_DONE.md`. Rà soát bảo mật và ổn định toàn bộ MVP (`P0`–`P4`):
- Kiểm tra ownership trên mọi truy vấn, session cookie + CSRF, fail-closed internal token, redaction log, chống prompt injection, dọn dữ liệu quá hạn retention (`NFR09`), giới hạn quota/retry và khởi động trọn bộ `docker compose` từ database rỗng.
- Sửa các lỗi phát hiện kèm regression test (không thêm tính năng `FR13/FR14` ngoài MVP); chạy Playwright smoke test trên fixture nếu cần; chạy đầy đủ `ruff`, `pytest`, `sonar`, `graphify update .`. Ghi kết quả thực tế, danh sách rủi ro còn lại và kịch bản demo vào `PROGRESS.md`, dừng chờ duyệt.

## Prompt 6 — Phase 6: Documentation & HKDN Handover

Dựa hoàn toàn trên mã nguồn, cấu hình và log kiểm thử thực tế đã chạy, hoàn thiện tài liệu bàn giao:
- Cập nhật `README.md` với hướng dẫn cài đặt từng bước, biến môi trường, lệnh chạy local/Docker Compose, nạp synthetic fixtures, import workflow n8n `WF01`, reset môi trường và xử lý lỗi thường gặp.
- Đối chiếu từng mã `FR01–FR12` và `T01–T20` với bằng chứng thực tế; ghi trung thực mọi hạn chế hoặc phần chưa thực hiện.
- Chuẩn bị đề cương chi tiết, bảng số liệu thực nghiệm đã ẩn thông tin nhạy cảm và checklist ảnh chụp màn hình riêng biệt cho **Báo cáo XeLaTeX Nhiệm vụ 13** và **Báo cáo XeLaTeX Nhiệm vụ 14** theo `docs/08-HKDN.md`. Không tự động commit hoặc push.

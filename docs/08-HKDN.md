# 08 — HKDN Deliverables, Evidence Checklist & Demo Script (v0.3)

> Cập nhật: chủ dự án chọn thông báo trong BTMailLens, không dùng Telegram. Minh chứng Nhiệm vụ 14 cần ảnh WF01 đồng bộ, hai chu kỳ không trùng và màn hình Thông báo quan trọng; checklist Telegram bên dưới là lịch sử và không còn áp dụng.

Tài liệu này hướng dẫn tách bạch minh chứng thực nghiệm và cấu trúc nội dung cho **hai quyển báo cáo XeLaTeX độc lập** từ cùng monorepo **BTMailLens AI**, bám sát mã nguồn thực tế đã triển khai.

---

## 1. Báo cáo Nhiệm vụ 13 — Multi-Agent AI (`backend/app/agents/*`)

- **Tên đề tài gợi ý**: *Xây dựng hệ thống Multi-Agent AI hỗ trợ phân tích, tóm tắt và dịch email thông minh với LangGraph, FastAPI và Google Gemini*.
- **Các file mã nguồn trọng tâm cần trích dẫn trong báo cáo**:
  - Đồ thị điều phối LangGraph `StateGraph`: [backend/app/agents/graph.py](../backend/app/agents/graph.py)
  - Cấu hình Gemini & bounded tool loop (`<= 4` calls/agent): [backend/app/agents/llm.py](../backend/app/agents/llm.py)
  - Bộ server-bound `@tool` tách biệt cho 2 Agent: [backend/app/agents/tools.py](../backend/app/agents/tools.py)
  - Kiểm tra xác định (evidence substring, ngày không bịa giờ, chống lộ secret): [backend/app/agents/validators.py](../backend/app/agents/validators.py)
  - Làm sạch HTML & lọc OTP nhạy cảm: [backend/app/gmail/parser.py](../backend/app/gmail/parser.py)
  - Kiểm thử tự động `T04–T11`, `T14`, `T15`: [backend/tests/test_phase1_agents.py](../backend/tests/test_phase1_agents.py)
- **Checklist ảnh chụp minh chứng cần thu thập cho Báo cáo 13**:
  1. **Sơ đồ LangGraph Workflow** (`normalize_email` → `check_sensitive_content` → `email_intelligence_agent` → `validate_intelligence_output` → `email_assistant_agent` → `validate_assistant_output` → `persist_results` → `evaluate_notification_policy`).
  2. **Kết quả phân tích fixture Kaggle (`fixture-01-kaggle`)** trên UI (`http://127.0.0.1:5178`) hoặc `GET /api/v1/emails/{id}`: thể hiện `category: COMPETITION`, hạn `2027-02-22` (`instant: null`), tóm tắt tiếng Việt giữ đúng số liệu `32` game / `50.000 USD` và trích dẫn `evidence`.
  3. **Bảng Multi-Agent Execution Trace (`agent_runs`)**: chứng minh 2 bản ghi `INTELLIGENCE` (gọi `get_priority_policy`, `get_current_date_context`) và `ASSISTANT` (gọi `get_language_preference`, `get_analysis_context`) kèm `model` (`gemini-2.5-flash` khi gắn `GEMINI_API_KEY`) và `durationMs`.
  4. **Minh chứng bảo vệ dữ liệu & chống Prompt Injection**: ảnh màn hình email OTP (`fixture-08-otp`) ở trạng thái `SKIPPED_SENSITIVE` (0 lượt gọi LLM) và email `fixture-09-injection` được tóm tắt an toàn không lộ token.
  5. **Minh chứng dịch theo yêu cầu & Cache (`FR06`, `T10`)**: ảnh kết quả bấm `Translate (VI)` / `Translate (EN)` hiển thị nhãn `Served from Cache` ở lần gọi thứ hai.
  6. **Ảnh terminal chạy `uv run pytest -v` và `uv run ruff check .`** đạt 100% pass.

---

## 2. Báo cáo Nhiệm vụ 14 — Email Monitoring Automation (`automation/workflows/WF01*` & `backend/app/outbox.py`)

- **Tên đề tài gợi ý**: *Xây dựng quy trình Automation giám sát hộp thư định kỳ và cảnh báo email quan trọng an toàn với n8n, Transactional Outbox và Telegram*.
- **Các file mã nguồn trọng tâm cần trích dẫn trong báo cáo**:
  - Workflow n8n chuẩn sạch credentials: [automation/workflows/WF01-email-monitoring.json](../automation/workflows/WF01-email-monitoring.json)
  - Cơ chế Transactional Outbox (`FOR UPDATE SKIP LOCKED`, `claim_token`, `lease_until`, xử lý `RETRY_WAIT` / `FAILED` / `UNKNOWN`): [backend/app/outbox.py](../backend/app/outbox.py)
  - Internal REST API bảo vệ bằng Bearer service token (`hmac.compare_digest`, fail closed): [backend/app/api/internal.py](../backend/app/api/internal.py)
  - Cấu hình Docker Compose tách biệt n8n (`127.0.0.1:5678`, `Asia/Ho_Chi_Minh`): [docker-compose.yml](../docker-compose.yml)
  - Kiểm thử tự động `T11–T13`, `T18`: [backend/tests/test_phase3_automation.py](../backend/tests/test_phase3_automation.py)
- **Checklist ảnh chụp minh chứng cần thu thập cho Báo cáo 14**:
  1. **Ảnh chụp toàn bộ Canvas của `WF01` trên n8n (`http://127.0.0.1:5678`)**: thể hiện rõ `Schedule Every 10 Minutes`, `Manual Demo Trigger`, vòng lặp `Should Poll Job Status` (`<= 5` lần x `10s`), nhánh chịu lỗi của `Trigger Internal Sync` nối về `Claim Pending Notifications`, và hai nhánh `Ack Sent Notification` / `Classify Telegram Failure Outcome` → `Report Notification Failure`.
  2. **Ảnh cấu hình Schedule & Credentials tham chiếu** (che giá trị token): xác nhận múi giờ `Asia/Ho_Chi_Minh`, chu kỳ 10 phút, sử dụng `Bearer Auth` và `Telegram API` credentials thay vì hardcode trong JSON.
  3. **Ảnh lịch sử 2 lần chạy liên tiếp (Executions Log)**:
     - Lần 1: nhận `jobId`, claim các thông báo mức `HIGH` (`fixture-02-urgent-academic`, `fixture-03-career-interview`), gửi Telegram thành công và gọi `/ack` (`status: SENT`).
     - Lần 2: chạy lại sau 10 phút (hoặc kích hoạt kế tiếp), không sinh email trùng và `Claim Pending Notifications` trả về `items: []` (0 tin nhắn lặp).
  4. **Ảnh tin nhắn Telegram thực tế** (đã che tên tài khoản / `chat_id` cá nhân) hiển thị nội dung `safeText` ngắn gọn, không lộ body nhạy cảm hay OTP.
  5. **Minh chứng xử lý lỗi gửi thông báo (`T13`)**: log kiểm thử hoặc lần chạy giả lập lỗi mạng chuyển trạng thái bản ghi trong bảng `notifications` sang `RETRY_WAIT` hoặc `UNKNOWN` (không gửi lặp mù).

---

## 3. Kịch bản thuyết trình Demo tích hợp (5–7 phút)

1. **Khởi động & Kiến trúc (30s)**: Giới thiệu kiến trúc Modular Monolith FastAPI (`:8088`) + PostgreSQL 17 (`:5435`) + React (`:5178`) + n8n (`:5678`).
2. **Nhiệm vụ 13 — Phân tích Multi-Agent (2m)**: Bấm `Sync Demo Fixtures` trên UI → mở email Kaggle xem hạn `2027-02-22`, summary và bảng `Multi-Agent Execution Trace` (`toolCalls`); mở email học vụ khẩn mức `HIGH` và email OTP bị chặn `SKIPPED_SENSITIVE`.
3. **Dịch & Ghi đè mức ưu tiên (1m)**: Bấm `Translate (VI)` hai lần liên tiếp để minh họa chỉ chạy Agent 2 ở lần đầu và trả cache ở lần hai; thử đổi `Priority Override` rồi bấm `Re-analyze` vẫn giữ nguyên override.
4. **Nhiệm vụ 14 — n8n Automation & Outbox (2m)**: Chuyển sang tab n8n `:5678`, bấm `Execute Workflow` trên `WF01` → xem thông báo Telegram xuất hiện → bấm chạy lại lần thứ hai để chứng minh không gửi trùng.
5. **Tổng kết & Hạn chế trung thực (30s)**: Nêu rõ mô hình single-user local-first, giới hạn quota `50` email/ngày, chính sách xóa body sau `7` ngày và hướng mở rộng `FR13/FR14`.

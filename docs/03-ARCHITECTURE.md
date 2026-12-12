# 03 — System Architecture, Data Model & REST Contract (v0.3 Python-first)

## 1. Kiến trúc tổng thể

```mermaid
flowchart LR
    UI["React + Vite (:5178)"] --> API["FastAPI Backend (:8088)"]
    N8N["n8n Scheduler (:5678)"] -->|"Bearer Service Token"| API
    API -->|"HTTPX Readonly"| G["Gmail REST API v1"]
    API --> W["Postgres Job Worker"]
    W --> LG["LangGraph Workflow"]
    LG --> A1["Agent 1: Intelligence"]
    A1 -->|"Validated Pydantic State"| A2["Agent 2: Assistant"]
    A1 --> LLM["Google Gemini API"]
    A2 --> LLM
    API --> DB[("PostgreSQL 17 (:5435)")]
    W --> DB
    N8N --> T["Telegram Bot API"]
```

- **Backend FastAPI sở hữu toàn bộ nghiệp vụ và bảo mật**: Quản lý Google OAuth 2.0, mã hóa refresh token, đồng bộ Gmail, hàng đợi job trong PostgreSQL, điều phối workflow LangGraph 2 Agent và bảng outbox `notifications`.
- **Phân tách ranh giới rõ ràng**: n8n chỉ gọi `/api/v1/internal/*` bằng Bearer service token riêng, không giữ Gmail token và không kết nối trực tiếp vào PostgreSQL nghiệp vụ. Giao diện React chỉ giao tiếp với FastAPI qua `/api/v1/*`, không gọi thẳng Gemini hay Gmail.
- **Đơn giản hóa hạ tầng (Ponytail)**: Một tiến trình Python Modular Monolith + một PostgreSQL 17. Không dùng Redis, Celery, Kafka, vector database hay microservices trong MVP. n8n chạy container riêng với volume SQLite mặc định cho môi trường local.

## 2. Lựa chọn kỹ thuật & Gói thư viện tương thích (Python `3.11.9`)

Các phiên bản dưới đây đã được đối chiếu tính tương thích với `Python >= 3.11` trên PyPI và khóa chính xác qua `uv.lock` khi khởi tạo Phase 0:

| Nhóm | Gói Python (`pyproject.toml`) | Ràng buộc phiên bản đề xuất | Lý do lựa chọn & giản lược Pythonic |
|---|---|---|---|
| Web API | `fastapi`, `uvicorn[standard]` | `fastapi>=0.166,<1.0`, `uvicorn>=0.56,<1.0` | Tạo REST API nhanh, tích hợp sẵn Pydantic v2 và tài liệu OpenAPI |
| Multi-Agent & LLM | `langgraph`, `langchain-google-genai`, `langchain-core` | `langgraph>=1.3,<2.0`, `langchain-google-genai>=4.6,<5.0` | Đồ thị trạng thái tường minh cho 2 Agent, hỗ trợ tool calling với Gemini; không cài thêm framework Agent thứ hai |
| Schema & Config | `pydantic`, `pydantic-settings` | `pydantic>=2.14,<3.0`, `pydantic-settings>=2.16,<3.0` | Kiểm tra kiểu dữ liệu nghiêm ngặt cho config `.env`, REST payload và output của Agent |
| Database & Migration | `sqlalchemy`, `psycopg[binary]`, `alembic` | `sqlalchemy>=2.1,<3.0`, `psycopg[binary]>=3.3,<4.0`, `alembic>=1.20,<2.0` | Dùng duy nhất driver `psycopg` v3 (synchronous `Session`) cho cả FastAPI, background worker, Alembic và `pytest` — tránh lỗi `MissingGreenlet` và không phải cài song song `asyncpg` + `psycopg2` |
| HTTP & Gmail/HTML | `httpx`, `beautifulsoup4` | `httpx>=0.29,<1.0`, `beautifulsoup4>=4.15,<5.0` | Gọi trực tiếp Google OAuth 2.0 và Gmail REST API v1 qua `httpx` + stdlib `email`/`base64` (bỏ hẳn bộ SDK nặng `google-api-python-client` / `httplib2`); dễ mock bằng `httpx.MockTransport` |
| Bảo mật | `cryptography` (+ stdlib `hmac`, `secrets`, `hashlib`) | `cryptography>=51.0,<52.0` | Mã hóa refresh token chuẩn `AES-256-GCM` (`AESGCM`), ký/kiểm tra session, CSRF và so sánh service token hằng thời gian (`hmac.compare_digest`) |
| Kiểm thử & Chất lượng | `pytest`, `ruff` | `pytest>=9.2,<10.0`, `ruff>=0.17,<1.0` | Kiểm thử unit/integration và lint/format tốc độ cao trong một công cụ duy nhất |

## 3. Cấu trúc thư mục Pythonic tinh gọn

Không mô phỏng máy móc các tầng `Controller -> ServiceInterface -> ServiceImpl -> RepositoryInterface -> Mapper` của Java. Mã nguồn tổ chức trực tiếp theo miền nghiệp vụ thực tế:

```text
BTMailLens-AI/
├── backend/
│   ├── app/
│   │   ├── main.py              # Khởi tạo FastAPI, lifespan (DB check + worker), middleware requestId
│   │   ├── config.py            # Settings (pydantic-settings), kiểm tra cấu hình bắt buộc
│   │   ├── db.py                # SQLAlchemy 2.x Engine, SessionLocal, DeclarativeBase, get_db
│   │   ├── models.py            # SQLAlchemy 2.x Mapped models (9 bảng nghiệp vụ)
│   │   ├── schemas.py           # Pydantic v2 schemas cho REST API & structured output của 2 Agent
│   │   ├── security.py          # Cookie session, CSRF protection, internal Bearer auth, AES-GCM crypto
│   │   ├── worker.py            # PostgreSQL job polling worker (FOR UPDATE SKIP LOCKED + lease recovery)
│   │   ├── api/
│   │   │   ├── public.py        # Browser endpoints (/api/v1/health, /account, /auth/google/*, /settings, /sync, /jobs, /emails)
│   │   │   └── internal.py      # Internal endpoints cho n8n (/api/v1/internal/* — fail closed)
│   │   ├── gmail/
│   │   │   ├── oauth.py         # Google OAuth 2.0 (state + PKCE, token exchange/refresh/revoke)
│   │   │   ├── client.py        # Gmail REST v1 client (HTTPX) + FixtureAdapter cho demo/test
│   │   │   ├── parser.py        # Giải mã MIME, làm sạch HTML -> plain text, lọc nhạy cảm/rỗng
│   │   │   └── sync.py          # Đồng bộ batch INBOX, cursor/page_token checkpoint, dedupe, quota
│   │   └── agents/
│   │       ├── tools.py         # Server-bound tools tách riêng cho Agent 1 và Agent 2
│   │       ├── intelligence.py  # Agent 1 node + kiểm tra xác định (evidence, ngày tháng)
│   │       ├── assistant.py     # Agent 2 node (chế độ SUMMARY và TRANSLATE)
│   │       └── graph.py         # LangGraph StateGraph orchestration, bounded retry & trace recorder
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/            # 0001_init_schema.py
│   ├── alembic.ini
│   ├── tests/
│   │   ├── conftest.py          # Fixture PostgreSQL _test tách biệt, mock Gemini & HTTPX
│   │   └── fixtures/            # 10 synthetic email fixtures an toàn
│   ├── pyproject.toml
│   ├── uv.lock
│   └── Dockerfile
├── frontend/
│   └── src/{api,components,pages}
├── automation/
│   └── workflows/               # WF01-email-monitoring.json (không chứa credentials)
├── docs/
├── AGENTS.md
├── SKILLS_SETUP.md
├── PROGRESS.md
├── PROMPTS.md
├── README.md
├── .env.example
├── .gitignore
└── docker-compose.yml
```

## 4. Data Model (PostgreSQL 17 — UUID PK, UTC `timestamptz`)

Schema khởi tạo ngay trong Alembic revision đầu tiên (`0001_init_schema.py`), đã bao gồm đầy đủ các cột trạng thái, phân trang và outbox đã rà soát (`M02`):

| Bảng | Các cột chính & Ràng buộc (Constraints) |
|---|---|
| `accounts` | `id` (UUID PK), `google_subject` (TEXT UNIQUE), `email` (TEXT), `encrypted_refresh_token` (TEXT NULL), `cloud_llm_opt_in` (BOOL DEFAULT FALSE), `status` (`DISCONNECTED`/`CONNECTED`/`RECONNECT_REQUIRED`), `sync_cursor_at` (TIMESTAMPTZ NULL), `sync_page_token` (TEXT NULL), `sync_upper_bound_at` (TIMESTAMPTZ NULL), `created_at`, `updated_at` |
| `preferences` | `account_id` (UUID PK/FK -> `accounts.id` ON DELETE CASCADE), `language` (`vi`/`en` DEFAULT `'vi'`), `topics` (JSONB), `telegram_enabled` (BOOL DEFAULT FALSE), `timezone` (TEXT DEFAULT `'Asia/Ho_Chi_Minh'`), `daily_limit` (INT DEFAULT 50), `updated_at` |
| `emails` | `id` (UUID PK), `account_id` (FK), `gmail_message_id` (TEXT), `thread_id` (TEXT NULL), `sender` (TEXT), `subject` (TEXT), `received_at` (TIMESTAMPTZ), `body_text` (TEXT NULL), `body_hash` (TEXT), `truncated` (BOOL DEFAULT FALSE), `status` (`NEW`/`PROCESSING`/`PROCESSED`/`FAILED`/`SKIPPED_SENSITIVE`/`SKIPPED_EMPTY`), `created_at`, `updated_at`; **`UNIQUE(account_id, gmail_message_id)`** |
| `analyses` | `id` (UUID PK), `email_id` (UUID UNIQUE FK -> `emails.id` ON DELETE CASCADE), `category` (TEXT), `ai_priority` (`HIGH`/`MEDIUM`/`LOW`), `user_priority` (TEXT NULL), `requires_action` (BOOL DEFAULT FALSE), `reason` (TEXT), `summary` (JSONB), `action` (TEXT NULL), `evidence` (JSONB), `warnings` (JSONB), `safe_notification_text` (TEXT NULL), `model` (TEXT), `prompt_version` (TEXT), `updated_at` |
| `deadlines` | `id` (UUID PK), `analysis_id` (UUID FK -> `analyses.id` ON DELETE CASCADE), `raw_text` (TEXT), `date_value` (DATE NULL), `instant_value` (TIMESTAMPTZ NULL), `timezone` (TEXT NULL), `evidence` (TEXT), `needs_review` (BOOL DEFAULT FALSE) |
| `translations` | `id` (UUID PK), `email_id` (UUID FK -> `emails.id` ON DELETE CASCADE), `language` (`vi`/`en`), `body_hash` (TEXT), `translated_text` (TEXT), `created_at`; **`UNIQUE(email_id, language, body_hash)`** |
| `jobs` | `id` (UUID PK), `account_id` (UUID FK), `email_id` (UUID NULL FK), `type` (`SYNC`/`ANALYZE`/`TRANSLATE`), `status` (`QUEUED`/`RUNNING`/`SUCCEEDED`/`PARTIAL`/`RETRY_WAIT`/`FAILED`), `attempts` (INT DEFAULT 0), `summary_counts` (JSONB DEFAULT `'{}'`), `next_run_at` (TIMESTAMPTZ), `lease_until` (TIMESTAMPTZ NULL), `error_code` (TEXT NULL), `created_at`, `updated_at` |
| `agent_runs` | `id` (UUID PK), `job_id` (UUID FK -> `jobs.id` ON DELETE CASCADE), `email_id` (UUID NULL FK), `agent_name` (`INTELLIGENCE`/`ASSISTANT`), `mode` (`ANALYZE`/`SUMMARY`/`TRANSLATE`), `status` (`SUCCEEDED`/`FAILED`), `duration_ms` (INT), `model` (TEXT), `prompt_version` (TEXT), `tool_calls` (JSONB), `error_code` (TEXT NULL), `created_at` |
| `notifications` | `id` (UUID PK), `email_id` (UUID FK -> `emails.id` ON DELETE CASCADE), `type` (`HIGH_PRIORITY_ALERT`), `dedupe_key` (TEXT UNIQUE), `safe_text` (TEXT), `status` (`PENDING`/`CLAIMED`/`SENT`/`RETRY_WAIT`/`FAILED`/`UNKNOWN`), `claim_token` (TEXT NULL), `attempts` (INT DEFAULT 0), `lease_until` (TIMESTAMPTZ NULL), `next_run_at` (TIMESTAMPTZ), `sent_at` (TIMESTAMPTZ NULL), `provider_message_id` (TEXT NULL), `error_code` (TEXT NULL), `created_at` |

### Vòng đời trạng thái & Cơ chế Background Worker (PostgreSQL)

```text
Email:        NEW -> PROCESSING -> PROCESSED | FAILED | SKIPPED_SENSITIVE | SKIPPED_EMPTY
Job:          QUEUED -> RUNNING -> SUCCEEDED | PARTIAL | RETRY_WAIT | FAILED
Notification: PENDING -> CLAIMED -> SENT | RETRY_WAIT | FAILED | UNKNOWN
```

- **Không phụ thuộc `FastAPI BackgroundTasks` đơn lẻ**: Mọi tác vụ `SYNC`, `ANALYZE`, `TRANSLATE` đều ghi vào bảng `jobs` trước khi trả `202 Accepted`. Một background worker có kiểm soát khởi chạy trong `lifespan` của FastAPI (hoặc chạy độc lập `python -m app.worker`) quét bảng `jobs` định kỳ.
- **Claim nguyên tử & Phục hồi sau khởi động lại**: Worker dùng giao dịch ngắn `SELECT ... FROM jobs WHERE status IN ('QUEUED', 'RETRY_WAIT') AND next_run_at <= now() ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1`, cập nhật `status = 'RUNNING'` và `lease_until`, commit ngay rồi mới thực hiện gọi mạng (Gmail/Gemini). Nếu tiến trình bị tắt đột ngột, khi khởi động lại worker thu hồi các `jobs` có `status = 'RUNNING' AND lease_until < now()` về `RETRY_WAIT` (hoặc `FAILED` nếu vượt ngưỡng retry).
- **Không giữ transaction DB khi gọi mạng**: Mọi lời gọi HTTP tới Gmail hoặc Gemini đều diễn ra ngoài DB transaction. Kết quả `analyses + deadlines + notifications + emails.status` được ghi nguyên tử trong một transaction ngắn ở cuối bước. Với notification outbox, nếu `CLAIMED` bị hết hạn lease mà không nhận được `ack`/`fail`, chuyển sang `UNKNOWN` (không gửi lại mù).

## 5. REST API Contract (`/api/v1`)

| Method & Path | Auth | Request / Response chính |
|---|---|---|
| `GET /health` (và `/api/v1/health`) | Public local | `{status: "ok", database: "up", version: "0.3.0"}` |
| `GET /account` | Session | Trạng thái kết nối (`DISCONNECTED`/`CONNECTED`/`RECONNECT_REQUIRED`), masked email, CSRF token |
| `GET /auth/google/start` | Session | Khởi tạo `state` + `PKCE`, redirect trình duyệt sang Google OAuth (`openid email gmail.readonly`) |
| `GET /auth/google/callback` | Browser OAuth | Kiểm tra `state` + `PKCE`, đổi `code`, mã hóa refresh token, redirect về UI |
| `DELETE /account/connection` | Session + CSRF | Ngắt kết nối, revoke best-effort, xóa refresh token, trả `204` |
| `DELETE /account/data` | Session + CSRF | Yêu cầu cờ xác nhận tường minh (`{"confirm": "DELETE"}`), xóa toàn bộ dữ liệu đã lưu, trả `204` |
| `GET /settings` | Session | Trả cấu hình `preferences` + `cloudLlmOptIn` |
| `PUT /settings` | Session + CSRF | Cập nhật `language`, `topics`, `telegramEnabled`, `dailyLimit`, `cloudLlmOptIn` |
| `POST /sync` | Session + CSRF | Trả `202 {jobId, status}` (trả lại job hiện hữu nếu đang có sync chạy; hỗ trợ cờ `source="fixtures"` khi chạy demo giả lập) |
| `GET /jobs/{id}` | Session | `{id, type, status, attempts, summaryCounts, errorCode}` |
| `GET /emails` | Session | Phân trang `page`, `size<=50`, lọc `priority`, `category`, `status` |
| `GET /emails/{id}` | Session | Metadata, `bodyText` (plain text), `analysis`, `deadlines`, `translations`, `agentRuns`, link Gmail gốc |
| `POST /emails/{id}/analyze` | Session + CSRF | Trả `202 {jobId, status}` để thử lại hoặc phân tích lại |
| `POST /emails/{id}/translations` | Session + CSRF | `{"language": "vi" \| "en"}` → trả `200` nếu đã có cache khớp `body_hash`, hoặc `202 {jobId, status}` |
| `PATCH /emails/{id}/priority` | Session + CSRF | `{"priority": "HIGH" \| "MEDIUM" \| "LOW" \| null}` để đặt hoặc xóa user override |
| `POST /internal/sync` | Bearer Service Token | Kích hoạt đồng bộ định kỳ từ n8n; trả `202 {jobId, status}` |
| `GET /internal/jobs/{id}` | Bearer Service Token | Cho phép n8n poll trạng thái job (`status`, `summaryCounts`, `errorCode`) — đã đồng bộ theo `M01` |
| `POST /internal/notifications/claim` | Bearer Service Token | `{"limit": 10}` → trả danh sách `{notificationId, claimToken, safeText, dedupeKey}` |
| `POST /internal/notifications/{id}/ack` | Bearer Service Token | `{"claimToken": "...", "providerMessageId": "..."}` → đánh dấu `SENT` |
| `POST /internal/notifications/{id}/fail` | Bearer Service Token | `{"claimToken": "...", "outcome": "RETRYABLE" \| "PERMANENT" \| "UNKNOWN", "errorCode": "..."}` |

- **Chuẩn lỗi thống nhất**: `{ "code": "STRING_CODE", "message": "Mô tả an toàn", "requestId": "uuid" }` với HTTP status chuẩn (`400` dữ liệu sai, `401` chưa xác thực, `403` sai CSRF/token/quyền, `404` không tồn tại, `409` sai trạng thái, `429` vượt quota, `503` dịch vụ ngoài hoặc cấu hình internal token chưa sẵn sàng).
- **Bảo mật ranh giới API**:
  - Trình duyệt sử dụng session cookie `HttpOnly; SameSite=Lax` kết hợp kiểm tra header `X-CSRF-Token` cho mọi thao tác `POST`/`PUT`/`PATCH`/`DELETE`.
  - Nhánh `/api/v1/internal/*` chỉ chấp nhận `Authorization: Bearer <INTERNAL_SERVICE_TOKEN>` đối chiếu bằng `hmac.compare_digest` (không chấp nhận cookie trình duyệt) và bắt buộc **fail closed** (trả `503`/`401` nếu biến môi trường chưa cấu hình hoặc token sai).
  - Mọi truy vấn DB đều gắn điều kiện `account_id` của người dùng hiện tại.
  - Cổng mặc định local (`127.0.0.1`): PostgreSQL `5435`, FastAPI `8088`, Vite dev/preview `5178` (dùng Vite proxy `/api` → `http://127.0.0.1:8088`), n8n `5678`.

## 6. Thuật toán đồng bộ Gmail (`INBOX`)

1. Lần đồng bộ đầu tiên (`sync_cursor_at IS NULL`): truy vấn `INBOX` với mốc `now - 24h`, chụp mốc chặn trên `sync_upper_bound_at = now` tại thời điểm bắt đầu và phân trang tối đa theo kích thước batch cấu hình (`50` email).
2. Lưu từng trang email đã tải cùng `sync_page_token` trong một transaction ngắn; chỉ khi đã duyệt hết cửa sổ hiện tại (`nextPageToken` hết) mới tiến `sync_cursor_at = sync_upper_bound_at` và xóa `sync_page_token`. Nếu ứng dụng dừng giữa chừng, job kế tiếp tiếp tục từ `sync_page_token` (nếu token hết hạn thì quét lại cửa sổ có chặn trên mà không mất email nhờ `UNIQUE(account_id, gmail_message_id)`).
3. Các lần đồng bộ tiếp theo dùng `internalDate` với cửa sổ lùi overlap `5 phút` trước `sync_cursor_at` để tránh sót email ở ranh giới giây; không lọc chỉ email chưa đọc (`UNREAD`) để người dùng mở Gmail trước đó vẫn được phân tích đầy đủ.
4. Worker lần lượt xử lý các email `NEW` qua LangGraph trong phạm vi `daily_limit` (`50` email/ngày mặc định); số email vượt quota ngày giữ nguyên `NEW` để xử lý ở ngày tiếp theo.

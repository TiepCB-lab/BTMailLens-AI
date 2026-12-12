# BTMailLens AI

**Trợ lý email giúp bạn nhìn ra điều quan trọng, ngay trong hộp thư của mình.**

BTMailLens kết nối Gmail ở chế độ chỉ đọc, sử dụng hai AI agent để phân loại, tóm tắt và hỗ trợ xử lý email. Workflow n8n đồng bộ định kỳ; email quan trọng được hiển thị ngay trên giao diện BTMailLens.

[Khởi động nhanh](#khởi-động-nhanh) · [Cấu hình Gmail và Gemini](#gmail-gemini-và-n8n) · [Kiểm thử](#kiểm-thử) · [Tài liệu](#tài-liệu)

> **Trạng thái:** MVP đã có luồng Gmail, phân tích AI, giao diện và automation. P5 đang chờ nghiệm thu; hồ sơ bàn giao P6 chưa hoàn tất. Xem [tiến độ thực tế](PROGRESS.md) để biết bằng chứng và giới hạn.

## Tính năng

- **Hộp thư thông minh:** lọc theo chủ đề, mức ưu tiên và trạng thái xử lý; xem nội dung và mở thư gốc trong Gmail.
- **Hai AI agent:** phân loại email, tạo tóm tắt, gợi ý việc cần làm và trích xuất hạn chót có dẫn chứng.
- **Điều chỉnh theo nhu cầu:** thay đổi mức ưu tiên, dịch nội dung, chọn chủ đề quan tâm và giới hạn xử lý AI mỗi ngày.
- **Automation trên giao diện:** n8n kích hoạt đồng bộ và theo dõi job; danh sách email ưu tiên cao hiển thị trong BTMailLens. Không sử dụng Telegram.
- **Bảo vệ dữ liệu:** Gmail OAuth chỉ đọc, mã hóa refresh token, session/CSRF cho trình duyệt và Bearer token cho API nội bộ.

## Kiến trúc

```mermaid
flowchart LR
    Gmail[Gmail API · readonly] --> API[FastAPI + worker]
    UI[React + TypeScript] --> API
    N8N[n8n · lịch đồng bộ] --> API
    API --> Agents[LangGraph · 2 agents]
    Agents --> Gemini[Google Gemini]
    API --> DB[(PostgreSQL 17)]
```

| Thành phần | Công nghệ |
| --- | --- |
| Backend | Python 3.11+, FastAPI, SQLAlchemy, Alembic |
| AI | LangGraph, Google Gemini, Pydantic |
| Giao diện | React, TypeScript, Vite |
| Tự động hóa | n8n, workflow WF01 |
| Lưu trữ | PostgreSQL 17 |
| Kiểm thử | pytest, Ruff, Vitest |

## Khởi động nhanh

**Yêu cầu:** Docker Desktop và Docker Compose. Chạy kiểm thử trên máy cần thêm Python 3.11+, `uv`, Node.js 22.12+ trong nhánh 22.x hoặc Node 24.x và npm.

### 1. Tạo cấu hình local

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Mở `.env` và cấu hình mật khẩu PostgreSQL cùng các khóa session, Bearer và mã hóa. Chỉ bật `BOOTSTRAP_LOCAL_SESSION_ENABLED=true` trên máy local đáng tin cậy. Giữ `.env` ngoài Git và không chia sẻ khóa, token hoặc nội dung email.

### 2. Khởi động

```powershell
docker compose up -d --build
docker compose ps
```

| Dịch vụ | Địa chỉ local mặc định |
| --- | --- |
| BTMailLens | [127.0.0.1:5178](http://127.0.0.1:5178) |
| Backend / OpenAPI | [127.0.0.1:8088/docs](http://127.0.0.1:8088/docs) |
| n8n | [127.0.0.1:5678](http://127.0.0.1:5678) |
| PostgreSQL | `127.0.0.1:5435` |

Các cổng có thể thay đổi trong `.env`. Compose hiện phục vụ frontend bằng Vite development server và chỉ phù hợp cho môi trường local; không dùng nguyên cấu hình này để công khai Internet.

### 3. Thử với dữ liệu mẫu an toàn

Nút **Dùng dữ liệu mẫu** ghi email giả vào database của backend đang kết nối. Để tránh trộn với Gmail thật, hãy dùng stack fixture riêng:

```powershell
docker compose -f docker-compose.fixture.yml up -d --build
```

Mở [BTMailLens fixture](http://127.0.0.1:15179) hoặc [n8n fixture](http://127.0.0.1:15682). Stack này dùng database, cổng và credential giả riêng, không cấu hình Gmail/Gemini thật. Cách import WF01 và cấu hình Bearer giả có trong [hướng dẫn triển khai](docs/TRIEN_KHAI_VA_NGHIEM_THU.md).

Sau khi thử, dừng stack và giữ dữ liệu fixture:

```powershell
docker compose -f docker-compose.fixture.yml stop
```

## Gmail, Gemini và n8n

1. Trên Google Cloud, bật Gmail API, thiết lập OAuth consent, thêm tài khoản thử nghiệm và tạo OAuth client loại **Web application**. Redirect URI mặc định là `http://127.0.0.1:8088/api/v1/auth/google/callback`.
2. Điền `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GEMINI_API_KEY` và model được tài khoản hỗ trợ vào `.env`; chọn `LLM_PROVIDER=gemini` khi muốn dùng Gemini. Kết nối Gmail trong **Cài đặt** và chỉ bật gửi nội dung đã xử lý tới Gemini khi bạn đồng ý.
3. Import [workflow WF01](automation/workflows/WF01-email-monitoring.json) vào n8n. Tạo Bearer Auth khớp `INTERNAL_SERVICE_TOKEN` và chọn credential ở cả hai node HTTP trước khi kiểm thử hoặc bật lịch.

Xem hướng dẫn đầy đủ, cổng tùy chỉnh và cách xử lý lỗi tại [Triển khai và nghiệm thu](docs/TRIEN_KHAI_VA_NGHIEM_THU.md).

## Kiểm thử

> **Lưu ý:** pytest tạo lại schema `public` của database kiểm thử. Chỉ chạy khi `TEST_DATABASE_URL` trỏ tới database `_test` riêng đã được phép sử dụng; không dùng database đang vận hành.

```powershell
cd backend
python -m uv run --locked ruff check .
python -m uv run --locked ruff format --check .
python -m uv run --locked pytest

cd ../frontend
npm ci
npm test
npm run build
```

Test tự động mô phỏng Gmail và Gemini; kết quả test không thay thế kiểm tra dịch vụ thật. Bằng chứng T01–T20 và các giới hạn được ghi tại [ma trận P5](docs/development/P5_EVIDENCE.md).

## Cấu trúc dự án

```text
backend/                 FastAPI, agents, Gmail, worker, migrations và tests
frontend/                React + TypeScript
  src/                   Giao diện và kiểm thử

automation/workflows/    Workflow n8n WF01
docker/                  Khởi tạo database test
docs/                    Đặc tả, triển khai và nghiệm thu
docker-compose.yml       Stack local
docker-compose.fixture.yml  Stack dữ liệu giả tách biệt
```

## Tài liệu

- [Triển khai, cấu hình và nghiệm thu](docs/TRIEN_KHAI_VA_NGHIEM_THU.md)
- [Kiến trúc](docs/03-ARCHITECTURE.md) · [Thiết kế agents](docs/04-AGENTS.md) · [Automation](docs/05-AUTOMATION.md)
- [Bảo mật và kiểm thử](docs/06-SECURITY-TEST.md) · [Lộ trình](docs/07-ROADMAP.md) · [Tiến độ thực tế](PROGRESS.md)

## License

Xem [LICENSE](LICENSE).

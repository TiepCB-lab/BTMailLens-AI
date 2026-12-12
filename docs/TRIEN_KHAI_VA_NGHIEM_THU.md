# Hướng dẫn triển khai local và chuẩn bị nghiệm thu BTMailLens

Cập nhật theo mã nguồn và bằng chứng được ghi đến ngày 12/12/2026. Đây là hướng dẫn **chạy trên máy local**, chưa phải hướng dẫn triển khai Internet hoặc xác nhận dự án đã nghiệm thu 100%. Xem [PROGRESS.md](../PROGRESS.md) để biết trạng thái mới nhất.

## 1. Phạm vi và điều kiện

- Ứng dụng dùng FastAPI, PostgreSQL, React và n8n qua Docker Compose. Frontend dùng Vite development server; các cổng Compose bind `127.0.0.1`.
- Workflow WF01 kích hoạt đồng bộ và theo dõi job; email ưu tiên cao hiển thị trong BTMailLens. **Không sử dụng Telegram.**
- Cần Docker Desktop đang chạy, Docker Compose, kết nối tải image và đủ dung lượng. Chạy test trên máy cần Python 3.11+, `uv`, Node.js 22.12+ thuộc nhánh 22.x hoặc Node 24.x, và npm.
- Giữ `.env`, Bearer token, OAuth client secret, khóa Gemini và dữ liệu hộp thư trong môi trường riêng. Không đưa chúng vào Git, ảnh minh chứng hoặc chat.

## 2. Thiết lập cấu hình

Mở PowerShell tại thư mục gốc dự án. Chỉ tạo `.env` nếu chưa có, không ghi đè cấu hình đang dùng:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Mở `.env` bằng trình soạn thảo local và điền các giá trị cần thiết:

| Biến | Ý nghĩa |
|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Tài khoản và database ứng dụng; password phải khớp database đã khởi tạo trong volume. |
| `POSTGRES_PORT` | Cổng PostgreSQL trên máy, mặc định `5435`. |
| `SESSION_SECRET_KEY`, `INTERNAL_SERVICE_TOKEN` | Khóa phiên và Bearer token riêng, ngẫu nhiên, đủ dài; thay các giá trị `CHANGE_ME`. |
| `TOKEN_ENCRYPTION_KEY` | Khóa AES 32 byte được mã hóa Base64 URL-safe. Giữ ổn định để còn giải mã được refresh token đã lưu. |
| `BOOTSTRAP_LOCAL_SESSION_ENABLED` | `true` để tạo phiên local trên máy đáng tin cậy; không dùng chế độ này cho hệ thống mở Internet. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | OAuth Gmail readonly; URI mặc định là `http://127.0.0.1:8088/api/v1/auth/google/callback`. |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `LLM_PROVIDER` | Cấu hình Gemini khi được phép dùng dịch vụ thật; chọn model khả dụng với tài khoản. |
| `N8N_PORT`, `APP_PORT`, `FRONTEND_ORIGIN` | Cổng n8n, backend và origin UI. Mặc định lần lượt là `5678`, `8088`, `http://127.0.0.1:5178`. Máy hiện tại đã dùng n8n cổng `5679` trong các lần kiểm tra gần nhất. |
| `SYNC_SOURCE_DEFAULT` | `gmail` cho Gmail đã kết nối; `fixtures` chỉ dùng trong môi trường fixture đã tách biệt. |

Compose kết nối database qua service `postgres` bằng các biến `POSTGRES_*`, không dùng `DATABASE_URL` của host. `DATABASE_URL` và `TEST_DATABASE_URL` có ích khi chạy công cụ Python trên host; không được trỏ test vào database ứng dụng. Sau khi sửa `.env`, cần tạo lại service backend để nhận biến mới; việc này làm gián đoạn request đang chạy. Kiểm tra job đang xử lý trước khi thực hiện:

```powershell
docker compose up -d --no-deps --force-recreate backend
```

Đổi password hoặc khóa mã hóa sau khi đã lưu dữ liệu không tự cập nhật lại dữ liệu trong volume; cần quy trình chuyển đổi phù hợp. Không xóa hoặc tạo lại volume để xử lý lỗi cấu hình.

## 3. Khởi động và kiểm tra

Nếu stack đã có workflow n8n hoạt động, việc khởi động hoặc tạo lại service có thể tiếp tục xử lý Gmail theo cấu hình hiện có. Kiểm tra nguồn dữ liệu và trạng thái lịch trước khi thực hiện.

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Backend chờ PostgreSQL khỏe, chạy Alembic `upgrade head`, rồi mở API. Compose và image backend tắt Uvicorn access log để không ghi query OAuth; nếu tự chạy Uvicorn trên host, cũng cần thêm `--no-access-log`. Kiểm tra trên trình duyệt hoặc bằng PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8088/health
Invoke-WebRequest http://127.0.0.1:5178 -UseBasicParsing
```

Kết quả mong đợi: backend trả `status: ok`, `database: up`; frontend trả HTTP 200. Mở UI tại [http://127.0.0.1:5178](http://127.0.0.1:5178). Mở n8n tại `http://127.0.0.1:<N8N_PORT>`; trên máy đã kiểm tra là [http://127.0.0.1:5679](http://127.0.0.1:5679). Nếu đổi `APP_PORT` hoặc `FRONTEND_PORT`, đồng bộ origin và redirect URI với cấu hình thực tế.

`docker compose stop` dừng các service của project và giữ volume. Không dùng `down -v`, xóa volume hoặc reset database để xử lý sự cố nếu chưa có sự cho phép riêng và bản sao lưu phù hợp.

## 4. Kết nối Gmail và Gemini

1. Trong Google Cloud project của bạn, bật Gmail API, cấu hình màn hình OAuth và tài khoản thử nghiệm; tạo OAuth client loại web với redirect URI trùng chính xác `GOOGLE_REDIRECT_URI`.
2. Lưu client ID và client secret vào `.env` local, tạo lại backend như mục 2, rồi mở **Cài đặt** trong BTMailLens và chọn kết nối Google readonly. Chủ tài khoản tự đăng nhập và cấp quyền trong cửa sổ Google.
3. Nếu muốn Gemini xử lý Gmail thật, cấu hình key/model, tạo lại backend và tự bật tùy chọn cho phép gửi nội dung đã xử lý tới Gemini trong **Cài đặt**, sau đó lưu. Việc này cho phép gửi nội dung email phù hợp tới dịch vụ bên ngoài theo cấu hình ứng dụng.
4. Khi chủ tài khoản đã sẵn sàng, dùng **Đồng bộ Gmail**, xem trạng thái job và kiểm tra hộp thư cùng **Thông báo quan trọng**. Không dùng nội dung thư thật trong ảnh minh chứng.

Nếu OAuth báo không có quyền hoặc cần kết nối lại, kiểm tra tài khoản test, Gmail readonly và redirect URI trước khi kết nối lại; không yêu cầu người dùng đưa token vào chat.

## 5. Thiết lập workflow n8n

1. Trên đúng instance n8n, tạo tài khoản owner nếu chưa có. Nếu WF01 đã tồn tại và đang chạy, kiểm tra bản đó trước khi import để tránh hai lịch cùng hoạt động.
2. Import [WF01-email-monitoring.json](../automation/workflows/WF01-email-monitoring.json) nếu cần. Tạo credential **Bearer Auth** và nhập giá trị `INTERNAL_SERVICE_TOKEN` của backend trực tiếp trong n8n.
3. Gắn credential vừa tạo vào cả hai node **Trigger Internal Sync** và **Fetch Internal Job Status**. Xác nhận URL backend mà n8n sử dụng là địa chỉ trong cấu hình Compose (`BTMAILLENS_API_URL`), không phải `localhost` bên trong container n8n.
4. Chạy manual khi đã xác định đúng nguồn dữ liệu, xem kết quả job, sau đó mới bật schedule theo quyết định của owner. WF01 export cấu hình 10 phút, `Asia/Ho_Chi_Minh`, tối đa 5 lần poll; HTTP sync giới hạn 600 giây và workflow giới hạn 900 giây.
5. Theo dõi **Executions**, trạng thái job và UI. Trạng thái execution `success` xác nhận workflow hoàn tất, không tự chứng minh mọi email đã được phân tích thành công. Compose mặc định đặt không lưu dữ liệu execution thành công, nhưng export WF01 đặt lưu thành công và instance hiện tại thực tế có dữ liệu execution; một lượt được kiểm tra chứa thời điểm, `jobId`, trạng thái và số lần poll. Kiểm tra và che dữ liệu trước khi chia sẻ log, nhất là execution lỗi.

## 6. Kiểm thử an toàn và nghiệm thu

**Fixture không tự cô lập dữ liệu.** Nút đồng bộ demo và `SYNC_SOURCE_DEFAULT=fixtures` ghi vào database mà backend đang kết nối. Chỉ chạy trên stack/database fixture riêng đã kiểm tra URL, cổng và credentials giả lập; không bật chế độ fixture trên stack Gmail thật để lấy ảnh minh chứng. Không sử dụng `down -v` để dọn stack thử nếu chưa xác định và được phép xóa chính các volume đó.

Stack fixture mẫu ở `docker-compose.fixture.yml` dùng database `btmaillens_fixture_test`, runner local và thông tin đăng nhập giả; không cấu hình Gmail hay Gemini thật. Chạy từ thư mục gốc dự án:

```powershell
docker compose -f docker-compose.fixture.yml up -d --build
```

Mở giao diện thử tại `http://127.0.0.1:15179` và n8n thử tại `http://127.0.0.1:15682`. Đây là instance n8n riêng: lần đầu cần tạo tài khoản owner local, import `automation/workflows/WF01-email-monitoring.json`, tạo credential **Bearer Auth** với token giả `fixture-internal-token-for-local-tests-only` và chọn credential đó cho cả hai node HTTP của WF01. Chỉ dùng token này cho stack fixture. Nếu workflow đã được import trong lần thử trước, kiểm tra và chọn lại credential trên hai node khi cần. Nguồn đồng bộ mặc định là fixture, kể cả khi chạy theo lịch.

Chạy workflow hai lần và kiểm tra cả trạng thái job lẫn số bản ghi không trùng. Dừng stack thử khi hoàn tất bằng `docker compose -f docker-compose.fixture.yml stop`; lệnh này giữ lại dữ liệu thử trong volume riêng. Các cổng khác là backend `18090` và PostgreSQL `55438`; nếu trùng dịch vụ đang dùng, sửa cổng host của stack thử trước khi chạy. Không trỏ bài pytest xóa/reset schema vào database này: phạm vi reset được duyệt là `btmaillens_test`.

Checklist nghiệm thu trên môi trường phù hợp:

1. Kiểm tra health frontend/backend; kết nối Gmail readonly nếu nghiệm thu Gmail thật.
2. Trên môi trường fixture riêng, đồng bộ hai lần, kiểm tra không tăng số email trùng; OTP/email nhạy cảm không xuất hiện trong danh sách quan trọng.
3. Mở chi tiết, kiểm tra tóm tắt, hạn chót và bằng chứng; thử dịch hai lần và đổi ưu tiên, rồi phân tích lại để xác nhận lựa chọn người dùng còn được giữ.
4. Chạy manual WF01, kiểm tra ít nhất hai chu kỳ lịch và danh sách quan trọng; phân biệt lịch rút ngắn chỉ dành cho fixture với lịch 10 phút thật.
5. Kiểm tra không có Bearer token thì internal API bị từ chối; kiểm tra trạng thái lỗi và phục hồi kết nối trên fixture. Không ghi nội dung email hoặc token trong biên bản.

Chạy lại kiểm thử tự động chỉ trên database kiểm thử riêng đã được phép. **Pytest của dự án xóa và tạo lại schema `public` của database kiểm thử**. Kiểm tra `TEST_DATABASE_URL` thực tế trỏ localhost tới đúng `btmaillens_test` trước khi chạy; không sử dụng database ứng dụng, kể cả để thử nhanh.

```powershell
cd backend
python -m uv run --locked ruff check .
python -m uv run --locked ruff format --check .
python -m uv run --locked pytest --tb=short
cd ../frontend
npm test
npm run build
npm audit --audit-level=moderate
cd ..
```

`TEST_DATABASE_URL` phải được đặt trong môi trường tiến trình chạy pytest nếu không dùng cấu hình mặc định của test; chỉ dùng URL tới database kiểm thử đã được phép. Không in giá trị URL chứa password vào biên bản.

## 7. Sự cố thường gặp

| Hiện tượng | Kiểm tra trước |
|---|---|
| n8n lỗi kết nối backend | `docker compose ps`, backend `/health`, Docker Desktop và cổng `APP_PORT`; chờ backend khỏe sau migration rồi chạy lại theo quyền đã cấp. |
| `GMAIL_NOT_CONNECTED` hoặc yêu cầu kết nối lại | Trạng thái trong Cài đặt, OAuth test user, Gmail readonly và redirect URI. |
| `RETRY_WAIT` | Chờ worker thử lại theo giới hạn; kiểm tra trạng thái job, quota và cấu hình dịch vụ. Không liên tục tạo yêu cầu đồng bộ mới để ép chạy. |
| `EMAIL_BODY_UNAVAILABLE` | Nội dung có thể đã bị xóa theo chính sách lưu giữ hoặc không còn sẵn; mở bản gốc trong Gmail nếu phù hợp. |
| Lỗi xác thực internal | Kiểm tra credential Bearer gắn vào cả hai node và token khớp backend; không gửi token qua chat. |
| Không thể khởi động cổng | Kiểm tra tiến trình đang chiếm cổng; không dừng hoặc xóa container của dự án khác. |

## 8. Trạng thái và giới hạn nghiệm thu

- Lần kiểm tra gần nhất được ghi tại [PROGRESS.md](../PROGRESS.md): backend 69 tests, frontend 7 tests và build; test tự động dùng mock cho Gmail/Gemini. Các số này là bằng chứng tại thời điểm ghi, không thay thế lần chạy mới.
- Stack fixture riêng đã chạy từ database mới, WF01 manual hai lần đều có job thành công và 10 email giả không trùng. Hai chu kỳ n8n thật lúc 17:40 và 17:50 ngày 12/12 có workflow và job thành công sau bản backend mới nhất, không có nhóm email trùng.
- SonarQube local Quality Gate PASSED trên phạm vi mã nguồn và test được quét, có nhập báo cáo Python; xem [PROGRESS.md](../PROGRESS.md) để biết baseline và giới hạn coverage frontend.
- Ghi dữ liệu agent/OAuth của job có lease được kiểm tra attempt, nhưng request Gemini đã gửi không thể thu hồi khi lease mất; không khẳng định exactly-once với dịch vụ ngoài. P5 đang chờ owner review; P6 và toàn bộ dự án chưa được xác nhận hoàn thành.
- [08-HKDN.md](08-HKDN.md) có phần Telegram lịch sử không còn áp dụng. Minh chứng Nhiệm vụ 14 phải theo quyết định hiện tại: workflow n8n và thông báo trên UI.

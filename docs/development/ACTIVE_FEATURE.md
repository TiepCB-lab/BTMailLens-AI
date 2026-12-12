# Active Feature

## P5 — Kiểm tra hiện tại, 2026-12-12

- Đã tinh chỉnh bố cục sáng theo yêu cầu owner, dùng design-taste-frontend và impeccable: phân nhóm điều hướng, bộ lọc/hộp thư và chi tiết. Frontend 7 test/build đạt, kiểm tra fixture desktop, 768px, 390px; gate P5 vẫn chờ owner review.

- Theo yêu cầu owner, phần chi tiết email đã hiển thị rõ mức ưu tiên, danh mục, trạng thái, ngày nhận; email chưa phân tích có nhãn tương ứng. Frontend 7 test/build đạt, đã kiểm tra bằng email mẫu; gate P5 tiếp tục chờ owner review.

- Owner không chọn phương án pastel; đã khôi phục giao diện trước thay đổi và cập nhật container frontend. Frontend 7 test/build đạt; gate P5 tiếp tục chờ owner review.

- Stack nghiệm thu fixture `docker-compose.fixture.yml` đã được dựng mới, kiểm tra 4 service khỏe và chạy WF01 manual hai lần: 2 job thành công, 10 email giả/10 mã, không trùng. Stack đã dừng, giữ volume; hướng dẫn thao tác nằm trong tài liệu triển khai. Sau bản backend cuối, hai lịch thật lúc 17:40 và 17:50 đều có execution/job thành công, 0 nhóm email trùng. Chờ owner review gate P5.

- **Tài liệu triển khai local đã chuẩn bị**: [TRIEN_KHAI_VA_NGHIEM_THU.md](../TRIEN_KHAI_VA_NGHIEM_THU.md) và README đã được đối chiếu Compose, workflow và trạng thái thực tế; kiểm tra link, Compose config, health và secrets scan đạt. Đây là tài liệu để review, chưa thay thế đầy đủ bàn giao P6 hoặc nghiệm thu P5.

- **P5 đang chờ owner review**: transaction agent/OAuth cho job có lease đã được bảo vệ theo attempt; regex, log worker, access log OAuth và trạng thái ngắt kết nối khi refresh đã được sửa. Backend 69 tests, Python coverage 90%; frontend 7 tests/build và npm audit đạt. Sonar mã nguồn PASSED, `new_coverage=96%`, không bỏ qua điều kiện, 0 unresolved issues; coverage tổng phạm vi quét 82,1%, chưa nhập coverage frontend. Xem [ma trận T01–T20](P5_EVIDENCE.md) và `PROGRESS.md`.
- **Giới hạn**: request Gemini đã gửi không thể thu hồi khi lease mất, chưa chứng minh exactly-once đối với dịch vụ bên ngoài. Chưa có báo cáo coverage frontend; frontend Compose dùng Vite development server chỉ cho local. Chưa đánh dấu dự án 100% hoặc nghiệm thu P6.

## P4 — Cải thiện khả dụng, 2026-12-11

- **Mới nhất — READY FOR OWNER REVIEW**: đã Việt hóa chi tiết, cài đặt và lỗi; sửa thử lại phiên/chi tiết và trạng thái mất kết nối. Frontend 7 tests + build, backend 50 tests, Ruff/lock/secrets đạt; Sonar local theo hai file TSX 0 issue; Graphify 560 nodes/1627 edges. Thử trình duyệt fixture desktop/390px: sync, HIGH, override + reanalysis, dịch vi/en và cache, settings, mất kết nối + retry. Local runner mô phỏng dịch; chưa đánh giá chất lượng dịch Gemini thật; không có Quality Gate Sonar toàn project. Dừng tại gate P4 chờ owner review.
- Theo yêu cầu owner sau P3: cải thiện điều hướng và trạng thái đồng bộ, nhãn hộp thư tiếng Việt, vô hiệu thao tác đồng bộ trùng trong khi request đang chờ, bố cục mobile và nội dung thư dễ đọc. Frontend 4 tests passed, build đạt; Sonar local theo file 0 issue; kiểm tra trình duyệt dùng dữ liệu giả lập ở desktop và 390px.
- **Trạng thái**: `IN PROGRESS — OWNER REVIEW`; còn một số nhãn chi tiết/cài đặt tiếng Anh, chưa nghiệm thu đầy đủ P4. Không dùng ảnh/thư thật khi kiểm tra giao diện.
- P3 `READY FOR OWNER REVIEW`: 4 job `RETRY_WAIT` cũ đã chạy lại thành công, không còn job chờ; n8n manual và nhiều chu kỳ lịch thành công; Python 50 tests passed, Ruff/lock và secrets scan sạch, Sonar local theo file 0 issue. Chưa có Sonar Quality Gate toàn project; phân tích snippet không phải full scan. Xem PROGRESS.md để biết lệnh và giới hạn.

## P3 — SonarQube và cấu hình n8n, 2026-12-11

- **Mới nhất**: 10 email thất bại được phân tích lại thành công, tổng 17 `PROCESSED`, không có nhóm ID trùng. Fallback `Retry-After` thiếu/sai tăng 1→10 giây, header hợp lệ giữ nguyên, kiểm thử backend 50 passed; backend đã restart. Hai chu kỳ n8n thật 23:00 và 23:10 cùng manual CLI thành công; owner đã bật lịch. Sonar phân tích hai file Python trả 404, chưa đạt gate; secrets scan có cảnh báo auth/HTTP. Hai job `RETRY_WAIT` lịch sử còn tồn tại; worker tắt. UI cải tiến sau khi chức năng đạt gate.
- **Cập nhật mới nhất**: owner đã cấp quyền Gmail; sync live `PARTIAL`, 17 fetched, 7 processed, 10 failed, 0 skipped. Agent run ghi lỗi `LLM_RATE_LIMITED`/`LLM_UNAVAILABLE`; n8n 5679 inactive, chưa test credential qua execution. Cần xử lý lỗi và nghiệm thu chức năng trước khi cải tiến UI theo yêu cầu owner.
- **BLOCKING Gmail live**: owner chạy đồng bộ, `RETRY_WAIT` / `GMAIL_SYNC_INTERRUPTED`, fetched 0. Gmail API list HTTP 403 `insufficientPermissions`; tokeninfo xác nhận thiếu `gmail.readonly`. Worker tắt, không xác nhận tự retry. Cần owner cấp quyền và kiểm tra lại, chưa kích hoạt n8n.
- Owner đã kết nối OAuth và bật tùy chọn Gemini; backend xác nhận `CONNECTED` và `cloudLlmOptIn=true`. n8n 5679 có credential Bearer và hai HTTP node WF01 trỏ cùng credential tồn tại; workflow inactive. Chưa kiểm tra credential qua execution, chưa đồng bộ Gmail thật hoặc bật lịch trong lượt kiểm tra.
- Fixture tách biệt: backend 8090 loopback, `btmaillens_test`, local LLM, fixture source và token giả; bản sao inactive WF01 tại n8n test 5678 trỏ 8090 đã chạy CLI thành công hai lần; internal thiếu token 401. Chưa kiểm tra UI/Schedule trong setup này. n8n 5679 chưa có credential; Google OAuth client chưa cấu hình, chưa truy cập thư thật.
- Kiểm tra phục vụ nghiệm thu: backend `/health` OK, frontend 5178 HTTP 200; `pytest -q tests/test_phase3_automation.py --tb=short` 4 bài đạt (exit 0, DB `_test`), `npm test` 3 passed, internal job không token HTTP 401. Chưa kiểm thử n8n 5679 do chưa có credential; gate chưa đạt.
- Kiểm tra lại instance 5679: UI vẫn ở trang tạo owner; metadata credential rỗng; hai node WF01 còn tham chiếu ID mẫu, workflow inactive. Chưa xác nhận credential thực, chưa test workflow instance này; chờ owner kiểm tra đúng instance và lưu credential.
- Đã chạy tích hợp SonarQube cho Codex theo phê duyệt; MCP configured, Docker runtime ready và autoNetwork bật. Chưa xác minh MCP trong phiên mới hoặc phân tích file; CLI update 1.14.0 timeout, 1.12.0 vẫn dùng được. Sonar system status còn khuyến cáo kiểm tra đường mạng container.
- **Trạng thái**: `IN PROGRESS — GATE NOT MET` cho FR09–FR11, T11–T13, T18. Sonar local `UP`, auth kết nối, nhưng phân tích `frontend/src/App.tsx` qua CLI thất bại 404; chưa có phân tích file hoặc Quality Gate. Secrets scan không thấy secret, có cảnh báo xác thực/HTTP.
- **Instance n8n có lưu dữ liệu**: `http://127.0.0.1:5679`, volume riêng; WF01 `KjbMGWu80c8Z14su` đã import, 8 nodes/8 nguồn kết nối, `active=false`. Owner cần tự tạo account và credential Bearer Auth, rồi gắn credential vào hai HTTP node. Chưa test trên instance mới và chưa kích hoạt lịch hay xử lý mailbox thật. Instance fixture ở 5678 là môi trường riêng.
- **Bằng chứng trước đó**: n8n fixture thực tế và 2 chu kỳ Schedule đã thành công; vẫn còn giới hạn timeout đồng bộ 600 giây. Chưa nghiệm thu P3.

## P3 — Kết quả kiểm thử n8n thật, 2026-12-11

- **Trạng thái**: `READY FOR OWNER REVIEW WITH LIMITATIONS`; chưa coi phase hoàn thành khi Sonar phân tích file chưa khả dụng và chưa triển khai workflow vào instance vận hành.
- **Backend**: `.env` local đã được bổ sung cấu hình DB và khóa ngẫu nhiên, giữ Gemini key; bootstrap session local được bật. Backend thường đang chạy trên `127.0.0.1:8088`; health 200, session local hoạt động, internal fail closed.
- **n8n thật**: instance test cô lập với fixture và LLM local; 2 CLI runs thành công không trùng, UI thật hiển thị 2 HIGH. Schedule `trigger/success` lúc 16:20:10 và 16:30:10, lần sau fetched 0. Sau test đã tắt lịch, container test vẫn chạy và chỉ có credential giả lập.
- **Timeout/poll**: delay 23 giây thất bại với giới hạn 20 giây, sau tăng HTTP timeout 600 giây/workflow timeout 900 giây chạy thành công; poll 2 lần đến SUCCEEDED và dừng ở 5 lần khi vẫn RUNNING. Sync vẫn đồng bộ, batch trên 600 giây chưa được bảo đảm.
- **Quality gates**: backend `48 passed in 16.40s`, Ruff/format/lock sạch; frontend build và 3 tests đạt; secrets scan không phát hiện secret nhưng có cảnh báo xác thực; Graphify update không phát hiện thay đổi code topology. SonarQube local không khả dụng để phân tích từng file.

## Kiểm thử n8n thực tế — 2026-12-11

- **P3 đang kiểm thử**: backend local được cấu hình và xác thực; WF01 n8n thật chạy 2 lần CLI với fixtures không trùng; UI hiển thị 2 email HIGH qua backend kiểm thử. Không dùng mailbox thật, Gemini thật hay Telegram trong lượt này.
- Đã tăng timeout sync WF01 từ 20 lên 600 giây và workflow timeout lên 900 giây; mock chậm 23 giây đi qua n8n thật thành công, poll thành công và dừng ở 5 lượt khi job vẫn RUNNING. Giới hạn 600 giây vẫn còn với batch dài hơn.
- Chu kỳ Schedule đầu của WF01 cuối `trigger/success` lúc 16:20; đang chờ chu kỳ thứ hai khoảng 16:30. Full pytest sẽ chạy sau test lịch; SonarQube local chưa kết nối để phân tích từng file.

## Automation trên giao diện — 2026-12-11

- **Feature P3**: theo quyết định của chủ dự án, n8n đồng bộ và giao diện hiển thị email `PROCESSED`/`HIGH`; không dùng Telegram. WF01 export không có node Telegram; workflow cũ đã import nếu có không được tự động cập nhật.
- **Bằng chứng**: backend `48 passed in 26.40s` trên `btmaillens_test`; frontend build và `3 passed`. Test tích hợp hai lần sync fixture kiểm tra HIGH không trùng, OTP không xuất hiện. Giao diện hiển thị tối đa 20 mục, tự làm mới mỗi 15 giây khi mở, không có đã đọc/push.
- **BLOCKING**: chưa chạy Manual Trigger và hai chu kỳ Schedule trong n8n thật; chưa xác minh UI với backend thật do `127.0.0.1:8088` từ chối kết nối. Trigger có timeout 20 giây trong khi sync đồng bộ; cần kiểm chứng batch chậm. SonarQube local không kết nối để phân tích từng file.
- **Gates khác**: Ruff/format và lock sạch, secrets scan không phát hiện secret nhưng cảnh báo xác thực; Graphify `550 nodes, 1609 edges, 31 communities`. P1/P2 và P3 chưa được nghiệm thu hoàn toàn.

## Kiểm thử Gemini — 2026-12-11

- **P1**: ba synthetic fixtures Kaggle, học vụ, phỏng vấn đã có lượt `PROCESSED` bằng `gemini-3.5-flash-lite`, có trace hai agent và tool calls. Kaggle: `COMPETITION`, deadline `2027-02-22`, không suy diễn giờ; hai fixture còn lại `HIGH`.
- Đã gặp `429`, `503` và một lỗi SDK `RuntimeError` trong các lượt đầu; bổ sung retry giới hạn cho lỗi Gemini 500/502/503/504. Không khẳng định dịch vụ ổn định. Bộ pytest khóa provider local để không vô tình gửi request thật.
- `cd backend; python -m uv run --locked pytest --tb=short` → `48 passed in 26.93s`, Ruff/format và lock sạch. Pytest reset test DB nên hai trace học vụ/phỏng vấn trước đó không còn; đã chạy lại Kaggle sau pytest.
- **Gate**: chờ owner review; Sonar phân tích từng file chưa thực hiện được vì server local 9000 không kết nối. Secrets scan không phát hiện secret nhưng có cảnh báo xác thực. P3 vẫn chưa có n8n/Telegram live.

## Trạng thái hiện tại — 2026-12-11

- **Cập nhật sau**: Google đã ngừng `gemini-2.5-flash` và chuyển API sang `gemini-3.5-flash-lite`; model mới chưa được kiểm chứng live. Hai test workflow không cần DB đạt; Docker Desktop engine không kết nối được nên integration tests/n8n không chạy lại trong phiên kiểm tra này.
- **Feature**: `P3 — Automation & Telegram` trên fixture, theo yêu cầu ưu tiên automation; P1/P2 tiếp tục chưa nghiệm thu.
- **Trạng thái**: `IN PROGRESS — GATE NOT MET`. Phạm vi `FR09–FR11`, `T11–T13`, `T18`.
- **Đã sửa**: ack lặp chỉ chấp nhận đúng claim token (lưu hash sau SENT); classifier n8n xử lý từng item. Test P3 với fixture và JavaScript giả lập: 4 passed; chưa chạy workflow trong n8n.
- **BLOCKING**: Chưa có bằng chứng Manual Trigger, 2 chu kỳ Schedule hoặc Telegram thật.
- **Kiểm tra**: pytest `42 passed in 15.19s`; Ruff/format và lock đạt. Test P2 thời gian đã chỉnh đồng bộ dữ liệu giả lập sau khi thất bại do đổi ngày, không sửa logic Gmail. Secrets scan không thấy secret nhưng có cảnh báo xác thực; SonarQube local không kết nối. Graphify cập nhật `549 nodes, 1591 edges, 30 communities`.
- **Phụ thuộc**: P1 còn thiếu kiểm thử Gemini thật; P2 chưa nghiệm thu; n8n image chưa có local và credentials chưa cấu hình. Container PostgreSQL trên mạng Compose đã gọi thành công `/health` qua `host.docker.internal` nhưng không thay thế test từ n8n.

## Hồ sơ P1 trước đây

## Trạng thái hiện tại — 2026-12-10

- **Feature**: `P1 — Multi-Agent Core`; chủ dự án đã duyệt chuyển từ P0 sang P1 và cho phép reset schema `btmaillens_test`.
- **Trạng thái**: `IN PROGRESS — GATE NOT MET`; chưa chuyển phase tiếp theo.
- **Phạm vi**: `FR03` (chuẩn hóa/lọc nhạy cảm), `FR04–FR06`, `T04–T11`, `T14`.
- **Bằng chứng**: `cd backend; python -m uv run --locked pytest --tb=short` → `41 passed in 22.38s`; Ruff check/format sạch; `python -m uv lock --check` thành công. Test mock bao gồm giới hạn 3 lượt chạy agent/job, repair, `Retry-After` dạng giây/ngày HTTP và exception bọc.
- **BLOCKING**: Chưa có key Gemini để chạy 3 synthetic fixtures thật; chưa xác minh response/header thực tế. Một lượt chạy agent có thể bao gồm nhiều lời gọi model cho tool và structured output.
- **Công cụ**: Quét secrets báo `No secrets found` nhưng có cảnh báo xác thực; SonarQube local cổng 9000 không kết nối được. `graphify update .` → 545 nodes, 1589 edges, 25 communities, một số nhãn cần làm mới.
- **Tiếp theo**: khi có cấu hình Gemini, chạy live trên ít nhất 3 synthetic fixtures và ghi bằng chứng trước khi đề nghị nghiệm thu P1.

## Hồ sơ P0 trước đây

- **Feature vừa hoàn tất triển khai**: `P0 — Python Foundation`
- **Trạng thái**: `READY FOR OWNER REVIEW (P0 GATE)`
- **Phase / IDs**: `P0` (`AC-P0-01`..`AC-P0-05`, `NFR01`, `NFR02`, `NFR06`, khung xác thực fail-closed của `T16`)
- **Phạm vi đã thực hiện**:
  - Hạ tầng gốc: `.gitignore`, `.env.example`, `docker-compose.yml` (`postgres:17-alpine` bind `127.0.0.1:5435`, volume riêng `btmaillens_pgdata`), `docker/postgres/init-test-db.sql` (tạo sẵn database kiểm thử cô lập `btmaillens_test`).
  - Backend Python (`uv` `0.13.13`, `Python 3.11.9`): `backend/pyproject.toml`, `backend/uv.lock`, `backend/Dockerfile`, `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/0001_init_schema.py` (đầy đủ 9 bảng UUID + `timestamptz` + JSONB + unique/FK constraints).
  - Ứng dụng FastAPI & Bảo mật Fail-Closed: `backend/app/{config.py,db.py,models.py,schemas.py,security.py,main.py}` và `backend/app/api/{public.py,internal.py}` (`/health`, `/api/v1/health`, chuẩn lỗi `{code, message, requestId}`, `X-Request-ID`, cookie session + CSRF, Bearer service token `hmac.compare_digest` fail-closed cho `/api/v1/internal/*`, mã hóa `AES-256-GCM`).
  - Kiểm thử TDD (`pytest`): `backend/tests/{conftest.py,test_foundation.py}` (`6 passed`, có chốt chặn kiểm tra hậu tố `_test`).
- **Kết quả Acceptance Criteria**:
  - `AC-P0-01` (PASS): `docker compose config` hợp lệ; `btmaillens_postgres` lên `healthy` ở `127.0.0.1:5435`, không đụng container `mimp_*`.
  - `AC-P0-02` (PASS): Alembic `upgrade head` & `downgrade base` & `upgrade head` tạo đủ 9 bảng + constraints trên `btmaillens_test` và `btmaillens`.
  - `AC-P0-03` (PASS): `GET /health` và `GET /api/v1/health` trả `200 {"status":"ok","database":"up","version":"0.3.0"}` kèm `X-Request-ID`; lỗi chuẩn hóa `{code, message, requestId}`.
  - `AC-P0-04` (PASS): Toàn bộ `/api/v1/*` và `/api/v1/internal/*` đều fail closed (`401`/`403`/`503`) khi thiếu/sai session, CSRF, Bearer token hoặc chưa cấu hình biến bí mật.
  - `AC-P0-05` (PASS với ghi chú giới hạn Sonar CLI): `ruff check` sạch, `ruff format --check` sạch, `pytest` `6 passed`, `sonar analyze secrets` = `0 secrets found`, `graphify-out/graph.json` (`187 nodes, 421 edges`) đã khởi tạo và gitignored. *(Ghi chú: `sonar analyze --file` của `sonarqube-cli v1.12.0` trả `404` trên SonarQube Community Build `26.10.0` local do endpoint Vortex chỉ hỗ trợ Cloud/Enterprise; có thể dùng SonarQube for IDE hoặc `pysonar` scanner chuẩn ở các phase sau nếu cần).*
- **Blocker hiện tại**: Không có blocker ở P0. Trước khi sang **P1 — Multi-Agent Core**, cần chủ dự án nghiệm thu P0 và chuẩn bị `GEMINI_API_KEY` (nếu muốn chạy kiểm chứng Gemini thật song song với mock tests).

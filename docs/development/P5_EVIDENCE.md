# P5 — Đối chiếu kiểm thử và bằng chứng

Tài liệu làm việc phục vụ review gate P5. Kết quả mock, kiểm thử trên n8n thật và nghiệm thu của chủ dự án là các loại bằng chứng khác nhau; sự tồn tại của test không tự xác nhận nghiệm thu. Kết quả chạy và thời điểm cập nhật xem [PROGRESS.md](../../PROGRESS.md).

## Ma trận T01–T20

| ID | Bằng chứng hiện có | Giới hạn cần xem khi nghiệm thu |
|---|---|---|
| T01 | `test_t01_oauth_pkce_state_denied_encryption_and_expired_token`; đã có kết nối Gmail readonly thật theo PROGRESS. | Các nhánh lỗi test bằng HTTP giả lập; không ghi OAuth token vào minh chứng. |
| T02 | `test_t02_t03_t04_gmail_pagination_crash_recovery_dedupe_and_mime`; `test_concurrent_sync_requests_share_one_active_job` dùng hai session PostgreSQL đồng thời. | Đây là test DB riêng với dữ liệu giả; kiểm tra hai lượt lịch n8n thật ở T18. |
| T03 | Test T02–T04 mô phỏng gián đoạn phân trang và chạy tiếp, kiểm tra cursor và dedupe. | Gmail/HTTP giả lập; không tuyên bố đã tái hiện mọi kiểu lỗi mạng thật. |
| T04 | `test_t04_html_multipart_truncation_and_empty_normalization`, test T02–T04 và fixture rỗng. | Parser/MIME và dữ liệu giả lập. |
| T05 | `test_t05_t06_t07_t11_ten_fixtures_pipeline_and_traces`; từng có lượt fixture Kaggle chạy Gemini thật theo PROGRESS. | Test suite dùng runner local; phân biệt kết quả model thật với giả lập. |
| T06 | Test mười fixture kiểm tra học vụ HIGH và evidence; PROGRESS có bằng chứng fixture Gemini thật trước đây. | Không suy ra chất lượng ổn định của mọi email thật. |
| T07 | Test mười fixture kiểm tra newsletter và ngày mơ hồ. | Test bằng runner local. |
| T08 | `test_t08_invalid_output_repair_is_bounded` và `test_t08_t09_t14_hallucination_injection_and_bounded_retry`. | Lỗi schema/parser, repair và bằng chứng dùng đầu ra giả lập. |
| T09 | `test_t08_t09_t14_hallucination_injection_and_bounded_retry`; tool được giới hạn phía server. | Test tự động dùng runner giả lập; không chứng minh miễn nhiễm mọi prompt injection với Gemini thật. |
| T10 | `test_t10_t15_translation_cache_and_priority_override`; test frontend `T10, T15 & XSS`. | Kiểm tra cache/UI với dịch vụ giả lập; không đánh giá chất lượng bản dịch Gemini thật. |
| T11 | Test mười fixture và `test_important_email_list_after_two_fixture_syncs`: OTP bị skip và không xuất hiện trong HIGH. | Fixture giả lập; không gửi OTP thật làm minh chứng. |
| T12 | Theo quyết định chủ dự án, tiêu chí Telegram lịch sử được thay bằng hiển thị HIGH và không tạo email trùng; `test_important_email_list_after_two_fixture_syncs` và test UI HIGH. | Test outbox `claim/ack` cũ còn tồn tại để tương thích, không chứng minh gửi Telegram và không phải chức năng người dùng chọn. |
| T13 | Tiêu chí Telegram lịch sử được thay bằng kiểm tra lỗi tải/UI và không trùng; test UI `T17`, `test_important_email_list_after_two_fixture_syncs`. | Không áp dụng nghiệm thu timeout Telegram; không tuyên bố có gửi Telegram. |
| T14 | `test_t08_t09_t14_hallucination_injection_and_bounded_retry`, các test `Retry-After`, lỗi 500/502/503/504. | Lỗi và header được mô phỏng; giới hạn là lượt chạy agent, không đồng nhất với số lần gọi model nội bộ. |
| T15 | `test_t10_t15_translation_cache_and_priority_override`, test frontend `T10, T15 & XSS`. | Test tự động dùng runner/API giả lập. |
| T16 | `test_t16_strict_account_ownership_and_request_id_sanitization`; `test_browser_endpoints_fail_closed_and_enforce_csrf`, `test_internal_endpoints_fail_closed_and_reject_cookies`, bao gồm endpoint dọn retention. | Test các trường hợp được liệt kê; không thay thế kiểm thử xâm nhập đầy đủ. |
| T17 | Test frontend `T17: renders loading, empty inbox state, and API error state without crashing`; kiểm thử giao diện fixture đã ghi trong PROGRESS. | Vitest dùng API giả lập; kiểm thử browser lịch sử không phải bảo đảm trên mọi thiết bị. |
| T18 | WF01 fixture chạy hai chu kỳ schedule, `SUCCEEDED`, không trùng; sau backend cuối, n8n thật có hai execution thành công lúc 17:40 và 17:50 ngày 12/12, hai job tương ứng `SUCCEEDED`, 0 nhóm email trùng. | Đã đối chiếu job và bản ghi trùng; workflow `success` không tự chứng minh chất lượng phân tích của từng email. |
| T19 | `test_t19_t20_quota_retention_disconnect_and_purge`; `test_worker_lease_recovery_and_nfr09_expired_body_translation_guard`; `test_disconnect_during_oauth_refresh_remains_disconnected_after_retry`. | Xóa/dọn và ngắt kết nối trong lúc refresh được kiểm thử trên database test; không chạy xóa dữ liệu Gmail thật để nghiệm thu nếu chưa được phép. |
| T20 | `test_t19_t20_quota_retention_disconnect_and_purge`: quota 2 trên 4 email, phần còn lại xử lý ngày sau. | Gmail và thời gian giả lập; không chứng minh mọi đặc tính quota của API thật. |

## Ranh giới và quality gate

- Phạm vi mới nhất: n8n gọi sync, UI liệt kê email HIGH; không gửi Telegram. Các test outbox cũ không thay thế bằng chứng UI/WF01 mới.
- Các bài pytest reset schema của `btmaillens_test` được chủ dự án cho phép; không dùng database ứng dụng. Không lưu nội dung Gmail thật hoặc secret trong báo cáo.
- Sonar Quality Gate và coverage cần ghi đúng phạm vi, baseline, thời điểm chạy; Sonar không nhập coverage frontend trong lần quét đã ghi ở PROGRESS.
- Lease được kiểm tra trước transaction lưu và trước khi bắt đầu gọi agent trong job có lease. Request đã gửi tới Gemini không thể thu hồi; không khẳng định exactly-once với dịch vụ bên ngoài.
- Khi còn thiếu bằng chứng hoặc gate chưa được owner review, giữ trạng thái chưa nghiệm thu; không tự chuyển hạn chế thành ngoại lệ đã được phê duyệt.

## Kịch bản demo P5 (5–7 phút)

Chuẩn bị stack fixture tách biệt với database đang dùng, `SYNC_SOURCE_DEFAULT=fixtures`, runner local và credential Bearer giả lập trên n8n fixture. Xác nhận cổng, database và nguồn dữ liệu trước khi bắt đầu. Không chụp hoặc hiển thị nội dung Gmail thật, token hay file `.env`.

1. **Kiến trúc và sức khỏe — khoảng 45 giây:** giới thiệu frontend, FastAPI, PostgreSQL, n8n; kiểm tra `/health` và nêu rằng Gemini/Gmail trong demo này được mô phỏng.
2. **Đồng bộ và phân loại — khoảng 90 giây:** chạy đồng bộ fixture, mở Inbox, lọc ưu tiên cao, xem tóm tắt, bằng chứng và hạn chót; kiểm tra fixture OTP bị bỏ qua và không hiện trong danh sách quan trọng.
3. **Dịch và ưu tiên — khoảng 60 giây:** chọn một email fixture, dịch hai lần để minh họa cache; thay đổi mức ưu tiên và phân tích lại, sau đó kiểm tra mức người dùng chọn còn được giữ.
4. **Automation — khoảng 90 giây:** mở WF01 trên n8n fixture, giải thích schedule và hai node Bearer; chạy hai lần và kiểm tra trạng thái job cùng số bản ghi không trùng. Không hiển thị giá trị credential.
5. **Bảo mật và giới hạn — khoảng 60 giây:** minh họa internal API từ chối request thiếu token bằng test fixture; trình bày test/coverage/Sonar theo phạm vi thực, việc model thật có thể khác runner local, frontend chỉ chạy local và request Gemini đã gửi không thể thu hồi.

Không dùng lần chạy demo hay ảnh chụp làm bằng chứng nghiệm thu cho một điều kiện chưa được quan sát; ghi kết quả thực tế và các bước chủ dự án cần xác nhận riêng.

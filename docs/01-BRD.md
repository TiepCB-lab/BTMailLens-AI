# 01 — Business Requirements Document (v0.3)

> Quyết định mới của chủ dự án: không dùng Telegram; email `PROCESSED` có ưu tiên hiệu lực `HIGH` được hiển thị trong BTMailLens. Đề cập Telegram bên dưới là yêu cầu lịch sử, được thay thế bởi [05-AUTOMATION.md](05-AUTOMATION.md).

## Bối cảnh
Email học tập, tuyển dụng, cuộc thi và công nghệ dễ bị bỏ sót trong hộp thư hàng ngày. Người dùng cần đọc nhanh ý chính, hiểu chính xác email ngoại ngữ và chỉ nhận cảnh báo với những email thực sự quan trọng. Ví dụ mẫu từ email Kaggle: cuộc thi xây dựng agent chơi 32 game trình duyệt thuộc 10 thể loại, tổng giải thưởng 50.000 USD, hạn đăng ký `22/02/2027`; hệ thống không được tự suy diễn giờ đóng đăng ký hoặc điều kiện tham gia không có trong nguyên văn.

## Actors
- **Người dùng duy nhất**: kết nối Gmail, thiết lập chủ đề ưu tiên/ngôn ngữ/quota, xem danh sách và chi tiết phân tích, chỉnh mức ưu tiên, yêu cầu dịch.
- **Gmail**: nguồn dữ liệu chỉ đọc (`gmail.readonly`).
- **Hai AI Agent (LangGraph trong FastAPI backend)**: Agent 1 phân tích mức độ quan trọng & deadline; Agent 2 tóm tắt, gợi ý hành động, dịch và tạo văn bản thông báo an toàn.
- **n8n**: bộ điều phối lịch trình định kỳ độc lập bên ngoài backend.
- **Telegram**: kênh nhận thông báo tùy chọn (opt-in, tắt mặc định).

## Luồng nghiệp vụ chính
1. Người dùng cấp quyền Google OAuth chỉ đọc, thiết lập chủ đề quan tâm (học tập, tuyển dụng, cuộc thi, công nghệ), ngôn ngữ mặc định `vi` và lựa chọn cho phép xử lý qua Gemini / bật cảnh báo Telegram.
2. Đồng bộ kích hoạt thủ công hoặc định kỳ từ n8n. Backend đọc email `INBOX` mới, chuẩn hóa sang plain text an toàn, loại bỏ HTML/script nguy hiểm, kiểm tra nội dung rỗng hoặc nhạy cảm bằng quy tắc xác định, lưu metadata và định danh Gmail.
3. Trong workflow LangGraph: **Agent 1 (Email Intelligence Agent)** phân loại, chấm mức ưu tiên, xác định nhu cầu hành động và trích xuất deadline kèm bằng chứng nguyên văn. Sau khi output Agent 1 qua bước kiểm tra xác định bằng Python/Pydantic, **Agent 2 (Email Assistant Agent)** tóm tắt, đề xuất hành động tiếp theo và chuẩn bị nội dung thông báo an toàn (hoặc dịch khi người dùng yêu cầu).
4. Backend xác thực toàn bộ output, lưu nguyên tử kết quả phân tích + execution trace + bản ghi notification outbox nếu đủ điều kiện. n8n claim outbox và gửi Telegram khi người dùng bật. Người dùng luôn có link mở email gốc trên Gmail để đối chiếu.
5. Người dùng xem danh sách, lọc theo ưu tiên/nhóm/trạng thái, mở chi tiết, yêu cầu dịch `vi/en` hoặc ghi đè mức ưu tiên; mức ưu tiên do người dùng chỉnh không bị ghi đè khi phân tích lại.

## Quy tắc nghiệp vụ
| ID | Quy tắc |
|---|---|
| BR01 | Dedupe theo `(account_id, gmail_message_id)`, không theo `subject`; một thread có thể gồm nhiều message. |
| BR02 | Category gồm 7 nhãn: `ACADEMIC`, `CAREER`, `COMPETITION`, `TECHNOLOGY`, `PERSONAL`, `PROMOTION`, `OTHER`. |
| BR03 | Priority `HIGH` / `MEDIUM` / `LOW`; `HIGH` khi có nghĩa vụ rõ ràng, hạn gần hoặc khớp chủ đề ưu tiên cao theo cấu hình; newsletter không tự động `HIGH` chỉ vì có nhắc ngày tháng. |
| BR04 | Deadline chỉ lưu nếu có bằng chứng trích dẫn từ nội dung email; ngày không có giờ giữ nguyên kiểu `date`, tuyệt đối không bịa giờ hoặc timezone; mốc thời gian mơ hồ phải đánh dấu `needs_review = true`. |
| BR05 | Summary mặc định bằng tiếng Việt, gồm 2–5 ý; bản dịch đầy đủ chỉ thực hiện khi người dùng yêu cầu và không thay thế nội dung nguyên văn. |
| BR06 | Chỉ tạo thông báo khi mức ưu tiên hiệu lực là `HIGH`, đã phân tích thành công, không bị chặn bởi mâu thuẫn deadline chưa kiểm tra và người dùng đang bật Telegram; mặc định tối đa một cảnh báo cho mỗi email. |
| BR07 | Tuyệt đối không thay đổi hộp thư Gmail: không gửi, trả lời, chuyển tiếp, xóa, archive hay đánh dấu đã đọc. |
| BR08 | Email chứa OTP, mật khẩu, link đặt lại tài khoản, thanh toán hoặc dữ liệu nhạy cảm: chỉ lưu metadata tối thiểu với trạng thái `SKIPPED_SENSITIVE`; không gửi nội dung tới Gemini hay Telegram. Việc gửi email thật lên Gemini cần người dùng cho phép rõ ràng; bộ lọc tự động là lớp bảo vệ giảm rủi ro, không cam kết tuyệt đối 100%. |
| BR09 | Email gặp lỗi LLM hoặc lỗi validation không được đánh dấu đã phân tích (`PROCESSED`); áp dụng retry hữu hạn và cho phép người dùng bấm phân tích lại thủ công. |
| BR10 | Mọi deadline và hành động do AI trích xuất chỉ mang tính gợi ý hỗ trợ đọc; hệ thống không tự đăng ký, không tự mở URL hay tạo sự kiện lịch. |
| BR11 | Lần đồng bộ đầu tiên chỉ lấy email trong 24 giờ gần nhất; có phân trang và checkpoint nguyên tử để không bỏ sót; các lần tiếp theo áp dụng cửa sổ overlap (ví dụ 5 phút) kết hợp dedupe. |
| BR12 | Email không có nội dung body khả dụng: chỉ hiển thị metadata với trạng thái `SKIPPED_EMPTY`; không gọi LLM và không sinh tóm tắt giả. |

## Phạm vi
- **P0 (MVP bắt buộc)**: Gmail readonly OAuth, hai Agent trên LangGraph với tools riêng và Pydantic structured output, đồng bộ định kỳ 10 phút qua n8n, lưu trữ PostgreSQL, cảnh báo Telegram opt-in qua outbox, API/fixture demo và giao diện React 3 màn hình tối giản.
- **P1 (Mở rộng sau MVP)**: `FR13` daily digest buổi sáng, `FR14` nhắc deadline sắp tới, tìm kiếm từ khóa nâng cao.
- **P2 (Định hướng dài hạn)**: Đa tài khoản/nhà cung cấp mail, semantic search/RAG, tích hợp lịch, phân tích tệp đính kèm, soạn nháp phản hồi.
- **Ngoài phạm vi MVP**: Tự động gửi/xóa email, vector database, microservices, Celery/Kafka/Redis, đa framework Agent song song.

## KPI nghiệm thu mục tiêu (dùng để kiểm chứng, không phải số liệu đã đo)
- Bộ 10 synthetic fixtures đa dạng: 100% trả về Pydantic schema hợp lệ hoặc được ghi nhận mã lỗi/trạng thái skip đúng quy định.
- 0 deadline bịa đặt giờ/timezone trong toàn bộ tập kiểm thử; chạy đồng bộ lặp lại không sinh bản ghi trùng.
- Ít nhất 3 email giả lập an toàn chạy thực tế qua cả hai Agent với Google Gemini có ghi nhận tool call trace; tối thiểu 2 chu kỳ n8n liên tiếp có execution log chứng minh không gửi trùng.
- Đánh giá đối chiếu nhãn mức ưu tiên trên bộ 10 fixtures đạt mục tiêu `>= 8/10` khớp nhãn kỳ vọng.

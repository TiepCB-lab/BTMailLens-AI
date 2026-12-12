# Definition of Done (v0.3 Python-first)

Một feature hoặc phase chỉ được coi là hoàn thành khi đạt đầy đủ các tiêu chí sau:

- **Đạt Acceptance Criteria theo tầng**: Mọi tiêu chí nghiệm thu của feature đều có bằng chứng thực tế ở các tầng liên quan (unit test, integration test với PostgreSQL, REST API, giao diện React hoặc n8n workflow).
- **Quality Gates Python đạt thực chất**:
  - `uv run ruff check .` và `uv run ruff format --check .` không còn lỗi.
  - `uv run pytest` PASS thực tế; các test có thao tác ghi/xóa DB bắt buộc chạy trên database kiểm thử riêng (`*_test`), tuyệt đối không dùng database đang hoạt động của dự án hay của dự án khác trên máy.
  - Phụ thuộc được khóa nhất quán trong `pyproject.toml` và `uv.lock`.
- **Kiểm tra bảo mật, SonarQube & Graphify**:
  - Mọi ranh giới xác thực (session/CSRF, internal Bearer token, OAuth state/PKCE, ownership) hoạt động đúng và **fail closed**; không lộ secret hay dữ liệu nhạy cảm trong code/log (`sonar analyze secrets`).
  - Các file mã nguồn thay đổi được kiểm tra SonarQube nếu server local khả dụng và đồ thị mã nguồn `graphify` được cập nhật (`graphify update .`); nếu công cụ không truy cập được hoặc chỉ sửa Markdown thì ghi nhận trung thực, tuyệt đối không báo pass giả.
- **Review sạch sẽ trước bàn giao**: Toàn bộ `git status`, diff và untracked files đã được rà soát; không lẫn `.env`, token, dữ liệu email thật, `graphify-out/`, `.venv/` hay tài liệu cá nhân.
- **Quản lý lỗi minh bạch**: Không nghiệm thu khi còn bất kỳ lỗi `BLOCKING` nào. Lỗi `NON-BLOCKING` chỉ được hoãn khi chủ dự án phê duyệt rõ ràng kèm ghi nhận phạm vi, lý do, bằng chứng, người chịu trách nhiệm và việc còn lại.
- **Cập nhật hồ sơ trạng thái**: Đã ghi lệnh thực chạy, kết quả, hạn chế và danh sách minh chứng HKDN liên quan vào [PROGRESS.md](../../PROGRESS.md) và [ACTIVE_FEATURE.md](ACTIVE_FEATURE.md), sau đó dừng chờ chủ dự án review.

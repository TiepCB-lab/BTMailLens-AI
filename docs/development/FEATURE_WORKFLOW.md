# Feature Workflow (v0.3 Python-first)

1. **Đọc ngữ cảnh**: Kiểm tra [PROGRESS.md](../../PROGRESS.md), [ACTIVE_FEATURE.md](ACTIVE_FEATURE.md), [07-ROADMAP.md](../07-ROADMAP.md), [SKILLS_SETUP.md](../../SKILLS_SETUP.md) và [AGENTS.md](../../AGENTS.md).
2. **Chuẩn bị công cụ & phân tích ảnh hưởng**: Chỉ nạp các skill phục vụ phase hiện tại; kiểm tra cổng local và database; nếu đã có `graphify-out/graph.json` thì truy vấn `graphify query` / `graphify explain` kết hợp đọc mã nguồn và test liên quan trước khi sửa.
3. **Chốt kế hoạch phạm vi hẹp**: Nêu rõ mục tiêu, danh sách file dự kiến tạo/sửa, mã `FR`/`NFR`/`T`/`AC`, chiến lược `pytest` và blocker; xin duyệt chủ dự án nếu cần thay đổi phạm vi hoặc kiến trúc.
4. **Triển khai tối giản theo TDD & Ponytail**: Viết test trước, cài đặt mã nguồn Pythonic gọn nhất đáp ứng đầy đủ yêu cầu (không sinh tầng trung gian thừa, bảo đảm fail-closed ở ranh giới bảo mật).
5. **Chạy Quality Gates**: Thực thi `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` (chỉ chạy trên database `_test` tách biệt), quét secrets/SonarQube (ghi rõ giới hạn nếu server local tắt) và chạy `graphify extract . --code-only` hoặc `graphify update .` khi có thay đổi mã nguồn.
6. **Review Diff & Dừng tại Gate**: Kiểm tra `git status`, toàn bộ diff và untracked files; cập nhật bằng chứng thực chạy và vấn đề còn lại vào `PROGRESS.md` và `ACTIVE_FEATURE.md`; dừng chờ chủ dự án nghiệm thu, không tự động commit/push.

# Skill & Tool Setup — v0.3 (Python-first)

## 1. Nguyên tắc kiểm kê & sử dụng

Trước mỗi phase hoặc khi chuyển môi trường giữa **Antigravity** và **OpenAI Codex**, agent phải kiểm kê các skill thực sự nạp được trong phiên hiện tại, đọc `SKILL.md` liên quan và xác minh phiên bản CLI trong `PATH`. Không giả định skill cài ở IDE/harness này tự động xuất hiện ở harness kia.

- **Ưu tiên tái sử dụng**: Dùng lại các skill quy trình/chất lượng sẵn có (`ponytail`, `graphify`, `superpowers`, `impeccable`, `design-taste-frontend`, `break-ui`) kết hợp tài liệu chính thức của thư viện. Không cài skill riêng lẻ cho từng thư viện Python khi tài liệu chính thức đã rõ ràng.
- **Cài đúng thời điểm (Just-in-time)**: Chỉ cài skill phục vụ phase chuẩn bị triển khai, từ nguồn chính thức đã xác minh commit/phiên bản và được chủ dự án phê duyệt. Không tự sửa cấu hình global, không bật MCP ngoài phạm vi hoặc gửi mã nguồn ra dịch vụ cloud bên ngoài.
- **Loại bỏ phụ thuộc Java cũ (từ v0.3)**: Không cài và không yêu cầu `java-springboot`, `spring-security`, Spring AI skills, Maven/Flyway/JUnit workflow, hay `gitnexus` (trùng chức năng với Graphify).

## 2. Kiểm kê Skill & Công cụ hiện có trên máy (Verified)

| Tên | Loại | Nguồn | Phiên bản / Hash | Trạng thái thực tế | Phase sử dụng | Lệnh kiểm tra |
|---|---|---|---|---|---|---|
| `ponytail`, `ponytail-review`, `ponytail-audit`, `ponytail-debt` | Skill | `DietrichGebert/ponytail` | `e8d3fa76e7ff` | Sẵn sàng trong Antigravity & `~/.agents/skills` (cần đồng bộ sang `~/.codex/skills` nếu chạy Codex) | Mọi phase | Đọc `SKILL.md` |
| `graphify` | CLI + Skill | Local venv (`graphify.cmd`) | `0.9.108` | CLI sẵn sàng trong `PATH`; skill có ở `~/.codex/skills/graphify` (cần đồng bộ nếu muốn gọi `/graphify` trong Antigravity) | P0–P6 (khi có code) | `graphify --version` |
| `superpowers` (`test-driven-development`, `verification-before-completion`, `systematic-debugging`, `writing-plans`, `executing-plans`) | Skill | `obra/superpowers` | Installed | Sẵn sàng ở cả Antigravity và `~/.codex/skills` | Mọi phase | Đọc `SKILL.md` |
| `impeccable`, `design-taste-frontend`, `break-ui` | Skill | Built-in / `Leonxlnx/taste-skill` (`2a224522`) / `emilkowalski/skills` | `4.7.1` | Sẵn sàng trong Antigravity & `~/.agents/skills`; tái sử dụng cho UI tối giản | P4 | Đọc `SKILL.md` |
| Python & `pip` | CLI | Python Software Foundation | `3.11.9` | Sẵn sàng trong `PATH` (64-bit Windows) | P0–P6 | `python --version` |
| `uv`, `ruff`, `pytest`, `alembic` | CLI | Astral / PyPA / SQLAlchemy | Chưa cài (`MISSING`) | Cài đặt `uv` ở đầu P0; `ruff`, `pytest`, `alembic` quản lý trong `.venv` qua `uv.lock` | P0–P5 | `uv --version`, `uv run ruff --version` |
| Docker & Docker Compose | CLI | Docker Desktop | Engine `29.1.3` / Compose `v5.0.0` | Đang hoạt động tốt | P0, P3, P5 | `docker compose version` |
| Node.js & `npm` / `npx` | CLI | Node.js | Node `v24.11.1` / npm `11.6.2` | Sẵn sàng | P3–P5 | `node -v`, `npm -v` |
| `sonar` CLI + `sonar-secrets` | CLI | SonarSource | CLI `1.12.0` / Secrets `2.54.0` | `sonar analyze secrets` chạy offline; `sonar analyze --file` cần bật container SonarQube local `127.0.0.1:9000` | P0–P5 | `sonar system status` |

## 3. Đề xuất Skill & Công cụ cần bổ sung theo Phase (Chờ lệnh triển khai từng Phase)

| Tên chính xác | Nguồn chính thức | Phiên bản / Commit | Mục đích & Lý do cần thiết | Phase | Lệnh cài đặt đã kiểm tra |
|---|---|---|---|---|---|
| `uv` (Package & Env Manager CLI) | PyPI [`uv`](https://pypi.org/project/uv/) (Astral) | `0.13.13` (PyPI latest verified) | Khởi tạo `.venv`, khóa dependency `uv.lock`, chạy `ruff`/`pytest`/`alembic` nhất quán trên Python `3.11.9` | P0–P5 | `python -m pip install --user uv==0.13.13` |
| `modern-python` | [`trailofbits/skills`](https://github.com/trailofbits/skills) (`plugins/modern-python/skills/modern-python`) | Branch `main` @ `149d7b21f406` | Chuẩn hóa cấu trúc Python 3.11+, `pyproject.toml`, `uv`, `ruff`, `pytest` gọn nhẹ trong một skill duy nhất | P0–P5 | `npx skills add trailofbits/skills --skill modern-python` |
| `security-review` | [`github/awesome-copilot`](https://github.com/github/awesome-copilot) (`skills/security-review`) | Branch `main` @ `ddc1b0bf3722` | Kiểm tra bảo mật FastAPI: OAuth state/PKCE, cookie/CSRF, AES-GCM token, fail-closed internal API, XSS/SQLi | P0–P5 | `npx skills add github/awesome-copilot --skill security-review` |
| `agent-owasp-compliance` | [`github/awesome-copilot`](https://github.com/github/awesome-copilot) (`skills/agent-owasp-compliance`) | Branch `main` @ `ddc1b0bf3722` | Đối chiếu hệ thống 2 Agent LangGraph với OWASP Top 10 for Agentic Applications (prompt injection, tool boundary, untrusted email) | P1, P5 | `npx skills add github/awesome-copilot --skill agent-owasp-compliance` |
| `n8n-workflow-lifecycle-official`, `n8n-node-configuration-official`, `n8n-credentials-and-security-official` | [`n8n-io/skills`](https://github.com/n8n-io/skills) (`skills/*`) | Branch `main` @ `626f50fdf293` | Bộ skill chính chủ của n8n hỗ trợ cấu hình Schedule/HTTP/Telegram node, xử lý lỗi/timeout và tách credential khỏi JSON export | P3 | `npx skills add n8n-io/skills --skill n8n-workflow-lifecycle-official --skill n8n-node-configuration-official --skill n8n-credentials-and-security-official` |
| `playwright-cli` | [`microsoft/playwright-cli`](https://github.com/microsoft/playwright-cli) (`skills/playwright-cli`) | Branch `main` @ `57a222af808c` | Hỗ trợ kiểm thử giao diện E2E với dữ liệu fixture ở giai đoạn hoàn thiện UI (không đăng nhập Gmail thật tự động) | P4–P5 (nếu cần E2E) | `npx skills add microsoft/playwright-cli --skill playwright-cli` |

### Ghi chú về các thư viện dùng trực tiếp tài liệu chính thức (không cài skill rời)

Qua tra cứu GitHub API, các tổ chức chính chủ `fastapi` và `langchain-ai` không phát hành repo `SKILL.md` chính thức; việc cài các skill cộng đồng ít sao tiềm ẩn nguy cơ áp dụng cú pháp cũ (Pydantic v1, SQLAlchemy 1.4 hoặc LangChain 0.1). Vì vậy dự án bám trực tiếp tài liệu chính thức tương ứng phiên bản đã khóa trong `uv.lock`:

- FastAPI: https://fastapi.tiangolo.com/
- LangGraph: https://langchain-ai.github.io/langgraph/
- LangChain Google GenAI (Gemini): https://python.langchain.com/docs/integrations/chat/google_generative_ai/
- Pydantic v2 & Settings: https://docs.pydantic.dev/latest/
- SQLAlchemy 2.0 & Alembic: https://docs.sqlalchemy.org/en/20/ ; https://alembic.sqlalchemy.org/
- Gmail REST API & Google OAuth 2.0: https://developers.google.com/gmail/api/reference/rest
- Ruff & Pytest: https://docs.astral.sh/ruff/ ; https://docs.pytest.org/
- n8n & Playwright & Docker Compose: https://docs.n8n.io/ ; https://playwright.dev/ ; https://docs.docker.com/compose/

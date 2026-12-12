import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("BTMailLens Minimal React UI (T10, T15, T17 & XSS escape)", () => {
  it("reconnects the session when the initial backend request fails", async () => {
    let accountCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/account")) {
        accountCalls++;
        return accountCalls === 1
          ? jsonResponse({ code: "SERVICE_UNAVAILABLE" }, 503)
          : jsonResponse({ status: "CONNECTED", maskedEmail: "u***@example.test", csrfToken: "test" });
      }
      if (url.includes("/api/v1/emails?")) return jsonResponse({ items: [], page: 1, size: 20, total: 0 });
      return jsonResponse({}, 200);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Dịch vụ tạm thời không khả dụng");
    expect(screen.getByText("Chưa thể tải hộp thư")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dùng dữ liệu mẫu" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
    expect(await screen.findByText(/Đã kết nối Gmail/)).toBeInTheDocument();
    expect(accountCalls).toBe(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
  it("loads and saves Gmail preferences in Vietnamese", async () => {
    let saved: Record<string, unknown> | null = null;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/account")) return jsonResponse({ status: "CONNECTED", maskedEmail: "u***@example.test", csrfToken: "test" });
      if (url.includes("/api/v1/emails?")) return jsonResponse({ items: [], page: 1, size: 20, total: 0 });
      if (url.endsWith("/api/v1/settings")) {
        if (init?.method === "PUT") saved = JSON.parse(String(init.body));
        return jsonResponse({ language: "vi", topics: ["ACADEMIC"], telegramEnabled: false, timezone: "Asia/Ho_Chi_Minh", dailyLimit: 50, cloudLlmOptIn: false, ...saved });
      }
      return jsonResponse({}, 200);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Cài đặt" }));
    const consent = await screen.findByLabelText(/Cho phép gửi nội dung Gmail/i);
    fireEvent.click(consent);
    fireEvent.click(screen.getByRole("button", { name: "Lưu cài đặt" }));
    expect(await screen.findByText("Đã lưu cài đặt.")).toBeInTheDocument();
    expect(saved).toMatchObject({ cloudLlmOptIn: true, telegramEnabled: false });
  });

  it("offers the correct retry when loading email details fails", async () => {
    let detailCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/account")) return jsonResponse({ status: "DISCONNECTED", maskedEmail: null, csrfToken: "test" });
      if (url.includes("/api/v1/emails?")) return jsonResponse({ items: [{ id: "missing", subject: "Email mẫu", sender: "test@example.test", receivedAt: "2026-12-11T00:00:00Z", status: "NEW" }], page: 1, size: 20, total: 1 });
      if (url.endsWith("/api/v1/emails/missing")) { detailCalls++; return jsonResponse({ code: "SERVICE_UNAVAILABLE" }, 503); }
      return jsonResponse({}, 200);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Email mẫu" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Dịch vụ tạm thời không khả dụng");
    expect(screen.queryByText("Đang tải chi tiết email...")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
    await waitFor(() => expect(detailCalls).toBe(2));
  });
  it("shows sync progress and prevents duplicate clicks while the request is pending", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/account")) {
        return jsonResponse({ status: "CONNECTED", maskedEmail: "u***@example.test", csrfToken: "test" });
      }
      if (url.includes("/api/v1/emails?")) {
        return jsonResponse({ items: [], page: 1, size: 20, total: 0 });
      }
      if (url.endsWith("/api/v1/sync")) {
        return new Promise<Response>(() => {});
      }
      return jsonResponse({}, 200);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    const sync = await screen.findByRole("button", { name: "Đồng bộ Gmail" });
    fireEvent.click(sync);
    expect(await screen.findByText("Đang đồng bộ Gmail...")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Đồng bộ Gmail" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Dùng dữ liệu mẫu" })).toBeDisabled();
  });
  it("shows high priority notifications from the server without Telegram", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/account")) {
        return jsonResponse({ status: "DISCONNECTED", maskedEmail: null, csrfToken: "test" });
      }
      if (url.includes("/api/v1/emails?")) {
        const priority = new URL(url, "http://localhost").searchParams.get("priority");
        return jsonResponse({
          items: priority === "HIGH" ? [{ id: "urgent-1", subject: "Hạn nộp hồ sơ", sender: "school@example.test", receivedAt: "2026-12-11T00:00:00Z", status: "PROCESSED", effectivePriority: "HIGH", summaryPreview: "Cần nộp hồ sơ." }] : [],
          page: 1, size: 20, total: priority === "HIGH" ? 1 : 0,
        });
      }
      return jsonResponse({ code: "NOT_FOUND", message: "Not found" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /Thông báo quan trọng/i }));
    expect(await screen.findByText("Hạn nộp hồ sơ")).toBeInTheDocument();
    expect(screen.getByText("Cần nộp hồ sơ.")).toBeInTheDocument();
  });
  it("T17: renders loading, empty inbox state, and API error state without crashing", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/account")) {
        return jsonResponse({
          status: "DISCONNECTED",
          maskedEmail: null,
          csrfToken: "csrf-ui-1",
        });
      }
      if (url.includes("/api/v1/emails")) {
        return jsonResponse({ items: [], page: 1, size: 20, total: 0 });
      }
      return jsonResponse({ code: "NOT_FOUND", message: "Not found", requestId: "r1" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    expect(screen.getByText(/Đang tải không gian làm việc/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText(/Chưa có email phù hợp/i)).toBeInTheDocument();
    });

    // Simulate API error on sync
    fetchMock.mockImplementationOnce(async () =>
      jsonResponse(
        { code: "SERVICE_UNAVAILABLE", message: "Backend unavailable", requestId: "r2" },
        503,
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Dùng dữ liệu mẫu" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Dịch vụ tạm thời không khả dụng");
    });
  });

  it("T10, T15 & XSS: renders escaped hostile text, displays traces, overrides priority, and caches translation", async () => {
    let userPriority: string | null = null;
    let detailFetchCount = 0;
    let translations: Array<{
      id: string;
      language: string;
      bodyHash: string;
      translatedText: string;
      createdAt: string;
    }> = [];

    const hostileSubject = "Kaggle Competition <img src=x onerror=alert(1)>";
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();

      if (url.endsWith("/api/v1/account")) {
        return jsonResponse({
          status: "DISCONNECTED",
          maskedEmail: null,
          csrfToken: "csrf-ui-2",
        });
      }
      if (url.includes("/api/v1/emails?")) {
        return jsonResponse({
          items: [
            {
              id: "em-kaggle-1",
              gmailMessageId: "fixture-01-kaggle",
              threadId: "th-1",
              sender: "Kaggle <noreply@kaggle.example>",
              subject: hostileSubject,
              receivedAt: "2026-12-09T08:00:00Z",
              status: "PROCESSED",
              truncated: false,
              category: "COMPETITION",
              effectivePriority: userPriority || "MEDIUM",
              summaryPreview: "Kaggle mời tham gia cuộc thi AI agent.",
              hasDeadline: true,
            },
          ],
          page: 1,
          size: 20,
          total: 1,
        });
      }
      if (url.endsWith("/api/v1/emails/em-kaggle-1") && method === "GET") {
        detailFetchCount++;
        return jsonResponse({
          id: "em-kaggle-1",
          gmailMessageId: "fixture-01-kaggle",
          threadId: "th-1",
          sender: "Kaggle <noreply@kaggle.example>",
          subject: hostileSubject,
          receivedAt: "2026-12-09T08:00:00Z",
          bodyText: "Entry Deadline: February 22, 2027 <script>window.hacked=true</script>",
          truncated: false,
          status: "PROCESSED",
          gmailLink: "https://mail.google.com/mail/u/0/#inbox/fixture-01-kaggle",
          analysis: {
            category: "COMPETITION",
            aiPriority: "MEDIUM",
            userPriority,
            effectivePriority: userPriority || "MEDIUM",
            requiresAction: false,
            reason: "Cuộc thi AI phù hợp chủ đề.",
            summary: [
              "Kaggle mời tham gia cuộc thi 32 game trình duyệt.",
              "Tổng giải thưởng 50.000 USD; hạn 22/02/2027.",
            ],
            suggestedAction: "Xem thể lệ cuộc thi.",
            evidence: ["Entry Deadline: February 22, 2027"],
            warnings: [],
            model: "deterministic-local-fixture-v0.3",
            promptVersion: "v0.3.1",
            updatedAt: "2026-12-09T08:01:00Z",
          },
          deadlines: [
            {
              id: "dl-1",
              rawText: "February 22, 2027",
              date: "2027-02-22",
              instant: null,
              timezone: null,
              evidence: "Entry Deadline: February 22, 2027",
              needsReview: false,
            },
          ],
          translations,
          agentRuns: [
            {
              id: "run-1",
              jobId: "job-1",
              agentName: "INTELLIGENCE",
              mode: "ANALYZE",
              status: "SUCCEEDED",
              durationMs: 12,
              model: "deterministic-local-fixture-v0.3",
              promptVersion: "v0.3.1",
              toolCalls: [{ name: "get_priority_policy", status: "ok" }],
              errorCode: null,
              createdAt: "2026-12-09T08:00:01Z",
            },
            {
              id: "run-2",
              jobId: "job-1",
              agentName: "ASSISTANT",
              mode: "SUMMARY",
              status: "SUCCEEDED",
              durationMs: 10,
              model: "deterministic-local-fixture-v0.3",
              promptVersion: "v0.3.1",
              toolCalls: [{ name: "get_analysis_context", status: "ok" }],
              errorCode: null,
              createdAt: "2026-12-09T08:00:02Z",
            },
          ],
        });
      }
      if (url.endsWith("/api/v1/emails/em-kaggle-1/priority") && method === "PATCH") {
        userPriority = "HIGH";
        return jsonResponse({
          emailId: "em-kaggle-1",
          aiPriority: "MEDIUM",
          userPriority: "HIGH",
          effectivePriority: "HIGH",
        });
      }
      if (url.endsWith("/api/v1/emails/em-kaggle-1/translations") && method === "POST") {
        const alreadyCached = translations.length > 0;
        if (!alreadyCached) {
          translations = [
            {
              id: "tr-1",
              language: "vi",
              bodyHash: "h1",
              translatedText: "[ Bản dịch Tiếng Việt ] Hạn đăng ký 22/02/2027",
              createdAt: "2026-12-09T08:02:00Z",
            },
          ];
        }
        return jsonResponse(
          {
            jobId: alreadyCached ? null : "job-tr-1",
            status: "SUCCEEDED",
            cached: alreadyCached,
            language: "vi",
            translatedText: translations[0].translatedText,
          },
          alreadyCached ? 200 : 202,
        );
      }
      return jsonResponse({}, 200);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<App />);
    await waitFor(() => {
      expect(screen.getByText(hostileSubject)).toBeInTheDocument();
    });

    // XSS verification: zero <img> tags injected in DOM
    expect(container.querySelectorAll("img").length).toBe(0);

    fireEvent.click(screen.getByText(hostileSubject));
    await waitFor(() => {
      expect(screen.getByText("2027-02-22")).toBeInTheDocument();
      expect(screen.getByText("get_priority_policy")).toBeInTheDocument();
    });
    const overview = screen.getByLabelText("Thông tin phân loại email");
    expect(overview).toHaveTextContent(/Mức ưu tiên\s*Trung bình/);
    expect(overview).toHaveTextContent(/Danh mục\s*Cuộc thi/);
    expect(overview).toHaveTextContent(/Trạng thái\s*Đã xử lý/);

    // T15: Priority override to HIGH
    fireEvent.change(screen.getByLabelText("Điều chỉnh mức ưu tiên"), {
      target: { value: "HIGH" },
    });
    await waitFor(() => {
      expect(screen.getByText(/Mức ưu tiên hiện tại \(Cao\)/i)).toBeInTheDocument();
      expect(overview).toHaveTextContent(/Mức ưu tiên\s*Cao/);
    });
    const beforeReanalysis = detailFetchCount;
    fireEvent.click(screen.getByRole("button", { name: "Phân tích lại" }));
    await waitFor(() => expect(detailFetchCount).toBeGreaterThan(beforeReanalysis));
    expect(screen.getByText(/Mức ưu tiên hiện tại \(Cao\)/i)).toBeInTheDocument();

    // T10: Translate twice -> second call shows "Served from Cache"
    fireEvent.click(screen.getByRole("button", { name: /Dịch sang tiếng Việt/i }));
    await waitFor(() => {
      expect(screen.getByText(/Hạn đăng ký 22\/02\/2027/i)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Dịch sang tiếng Việt/i }));
    await waitFor(() => {
      expect(screen.getByText(/Dùng bản dịch đã lưu/i)).toBeInTheDocument();
    });
  });
});

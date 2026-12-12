import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  disconnectGmail,
  fetchEmailDetail,
  fetchEmails,
  fetchJobStatus,
  fetchSettings,
  initializeAccountSession,
  purgeAllData,
  requestTranslation,
  saveSettings,
  triggerReanalyze,
  triggerSync,
  updatePriorityOverride,
} from "./api";
import type {
  AccountStatus,
  CategoryType,
  EmailDetail,
  JobStatus,
  LanguageType,
  PagedEmails,
  PriorityType,
  SettingsData,
} from "./types";

const ALL_CATEGORIES: CategoryType[] = [
  "ACADEMIC",
  "CAREER",
  "COMPETITION",
  "TECHNOLOGY",
  "PERSONAL",
  "PROMOTION",
  "OTHER",
];

const CATEGORY_LABELS: Record<string, string> = {
  ACADEMIC: "Học tập", CAREER: "Nghề nghiệp", COMPETITION: "Cuộc thi",
  TECHNOLOGY: "Công nghệ", PERSONAL: "Cá nhân", PROMOTION: "Khuyến mãi", OTHER: "Khác",
};
const PRIORITY_LABELS: Record<string, string> = { HIGH: "Cao", MEDIUM: "Trung bình", LOW: "Thấp" };
const STATUS_LABELS: Record<string, string> = {
  NEW: "Mới", PROCESSING: "Đang xử lý", PROCESSED: "Đã xử lý", FAILED: "Lỗi",
  SKIPPED_SENSITIVE: "Đã bỏ qua: nhạy cảm", SKIPPED_EMPTY: "Đã bỏ qua: rỗng",
  QUEUED: "Đang chờ", RUNNING: "Đang xử lý", RETRY_WAIT: "Chờ thử lại",
  SUCCEEDED: "Hoàn tất", PARTIAL: "Hoàn tất một phần",
};
const AGENT_LABELS: Record<string, string> = {
  INTELLIGENCE: "Phân loại email", ASSISTANT: "Trợ lý email",
};
const RUN_MODE_LABELS: Record<string, string> = {
  ANALYZE: "Phân tích", SUMMARY: "Tóm tắt", TRANSLATE: "Dịch",
};

const ERROR_LABELS: Record<string, string> = {
  SERVICE_UNAVAILABLE: "Dịch vụ tạm thời không khả dụng. Hãy thử lại sau.",
  GMAIL_NOT_CONNECTED: "Gmail chưa được kết nối. Hãy kết nối Gmail trong Cài đặt.",
  UNAUTHENTICATED: "Phiên làm việc không hợp lệ. Hãy tải lại trang.",
  SESSION_EXPIRED: "Phiên làm việc đã hết hạn. Hãy tải lại trang.",
  CSRF_VALIDATION_FAILED: "Phiên xác thực đã thay đổi. Hãy tải lại trang và thử lại.",
  EMAIL_NOT_FOUND: "Không tìm thấy email hoặc bạn không có quyền truy cập.",
  JOB_NOT_FOUND: "Không tìm thấy tác vụ hoặc bạn không có quyền truy cập.",
  EMAIL_NOT_ANALYZED: "Hãy phân tích email trước khi thay đổi mức ưu tiên.",
  EMAIL_BODY_UNAVAILABLE: "Nội dung email không còn để dịch.",
  CLOUD_LLM_OPT_IN_REQUIRED: "Cần cho phép sử dụng Gemini trong Cài đặt trước khi phân tích Gmail.",
};

function describeError(error: unknown, fallback: string): string {
  if (error instanceof ApiClientError) {
    return ERROR_LABELS[error.code] || `${fallback} (Mã lỗi: ${error.code})`;
  }
  return fallback;
}

type ActiveTab = "inbox" | "notifications" | "detail" | "settings";

export default function App() {
  const [tab, setTab] = useState<ActiveTab>("inbox");
  const [account, setAccount] = useState<AccountStatus | null>(null);
  const [bootLoading, setBootLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [noticeMessage, setNoticeMessage] = useState<string | null>(null);
  const [importantEmails, setImportantEmails] = useState<PagedEmails | null>(null);
  const [notificationError, setNotificationError] = useState<string | null>(null);

  // Inbox filters & list state
  const [page, setPage] = useState<number>(1);
  const [priorityFilter, setPriorityFilter] = useState<string>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [inboxLoading, setInboxLoading] = useState<boolean>(false);
  const [emailsPage, setEmailsPage] = useState<PagedEmails>({
    items: [],
    page: 1,
    size: 20,
    total: 0,
  });

  // Active background job polling (3s NFR05)
  const [activeJob, setActiveJob] = useState<JobStatus | null>(null);
  const [syncPending, setSyncPending] = useState<"gmail" | "fixtures" | null>(null);

  // Detail state
  const [selectedEmailId, setSelectedEmailId] = useState<string | null>(null);
  const [detail, setDetail] = useState<EmailDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [translationCacheFlag, setTranslationCacheFlag] = useState<boolean | null>(null);

  // Settings state
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [settingsSaving, setSettingsSaving] = useState<boolean>(false);

  const loadInbox = useCallback(async () => {
    setInboxLoading(true);
    setErrorMessage(null);
    try {
      const res = await fetchEmails({
        page,
        size: 20,
        priority: priorityFilter || undefined,
        category: categoryFilter || undefined,
        status: statusFilter || undefined,
      });
      setEmailsPage(res);
    } catch (err) {
      setErrorMessage(describeError(err, "Không tải được hộp thư. Hãy thử lại."));
    } finally {
      setInboxLoading(false);
    }
  }, [page, priorityFilter, categoryFilter, statusFilter]);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      setBootLoading(true);
      try {
        const acc = await initializeAccountSession();
        if (!cancelled) {
          setAccount(acc);
        }
      } catch (err) {
        if (!cancelled) {
          setErrorMessage(
            describeError(err, "Không kết nối được ứng dụng. Hãy kiểm tra backend và tải lại trang."),
          );
        }
      } finally {
        if (!cancelled) setBootLoading(false);
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (account) {
      void loadInbox();
    }
  }, [account, loadInbox]);

  useEffect(() => {
    if (!account || tab !== "notifications") return;
    let cancelled = false;
    async function refresh() {
      try {
        const result = await fetchEmails({ page: 1, size: 20, priority: "HIGH", status: "PROCESSED" });
        if (!cancelled) {
          setImportantEmails(result);
          setNotificationError(null);
        }
      } catch {
        if (!cancelled) setNotificationError("Không tải được thông báo. Đang thử lại.");
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 15000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [account, tab]);

  // NFR05: Poll active job every 3 seconds until terminal state
  useEffect(() => {
    if (!activeJob || !["QUEUED", "RUNNING"].includes(activeJob.status)) {
      return;
    }
    const timer = window.setInterval(async () => {
      try {
        const updated = await fetchJobStatus(activeJob.id);
        setActiveJob(updated);
        if (!["QUEUED", "RUNNING"].includes(updated.status)) {
          await loadInbox();
          if (selectedEmailId) {
            const refreshed = await fetchEmailDetail(selectedEmailId);
            setDetail(refreshed);
          }
        }
      } catch {
        // Keep last status visible
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [activeJob, loadInbox, selectedEmailId]);

  async function handleSync(source: "gmail" | "fixtures") {
    if (syncPending) return;
    setSyncPending(source);
    setErrorMessage(null);
    setNoticeMessage(null);
    try {
      const accepted = await triggerSync(source);
      const jobInfo = await fetchJobStatus(accepted.jobId);
      setActiveJob(jobInfo);
      await loadInbox();
      setNoticeMessage(jobInfo.status === "SUCCEEDED" ? "Đồng bộ hoàn tất." : null);
    } catch (err) {
      setErrorMessage(describeError(err, "Không thể bắt đầu đồng bộ. Hãy thử lại."));
    } finally {
      setSyncPending(null);
    }
  }

  async function openEmailDetail(emailId: string) {
    setSelectedEmailId(emailId);
    setTab("detail");
    setDetailLoading(true);
    setDetail(null);
    setTranslationCacheFlag(null);
    setErrorMessage(null);
    try {
      const d = await fetchEmailDetail(emailId);
      setDetail(d);
    } catch (err) {
      setErrorMessage(describeError(err, "Không tải được chi tiết email. Hãy thử lại."));
    } finally {
      setDetailLoading(false);
    }
  }

  async function handleTranslate(lang: LanguageType) {
    if (!detail) return;
    setErrorMessage(null);
    try {
      const tr = await requestTranslation(detail.id, lang);
      setTranslationCacheFlag(tr.cached);
      const updated = await fetchEmailDetail(detail.id);
      setDetail(updated);
    } catch (err) {
      setErrorMessage(describeError(err, "Không thể dịch email. Hãy thử lại."));
    }
  }

  async function handlePriorityChange(val: string) {
    if (!detail) return;
    setErrorMessage(null);
    const prio = val === "" ? null : (val as PriorityType);
    try {
      await updatePriorityOverride(detail.id, prio);
      const updated = await fetchEmailDetail(detail.id);
      setDetail(updated);
      await loadInbox();
    } catch (err) {
      setErrorMessage(describeError(err, "Không thể cập nhật mức ưu tiên. Hãy thử lại."));
    }
  }

  async function handleReanalyze() {
    if (!detail) return;
    setErrorMessage(null);
    try {
      await triggerReanalyze(detail.id);
      const updated = await fetchEmailDetail(detail.id);
      setDetail(updated);
      await loadInbox();
    } catch (err) {
      setErrorMessage(describeError(err, "Không thể phân tích lại. Hãy thử lại."));
    }
  }

  async function openSettingsTab() {
    setTab("settings");
    setErrorMessage(null);
    try {
      const s = await fetchSettings();
      setSettings(s);
    } catch (err) {
      setErrorMessage(describeError(err, "Không tải được cài đặt. Hãy thử lại."));
    }
  }

  async function retryInitialSession() {
    setBootLoading(true);
    setErrorMessage(null);
    try {
      setAccount(await initializeAccountSession());
    } catch (err) {
      setErrorMessage(describeError(err, "Không kết nối được ứng dụng. Hãy kiểm tra backend và tải lại trang."));
    } finally {
      setBootLoading(false);
    }
  }

  async function handleSaveSettings(e: React.FormEvent) {
    e.preventDefault();
    if (!settings) return;
    setSettingsSaving(true);
    setErrorMessage(null);
    setNoticeMessage(null);
    try {
      const saved = await saveSettings({
        language: settings.language,
        topics: settings.topics,
        telegramEnabled: false,
        dailyLimit: settings.dailyLimit,
        cloudLlmOptIn: settings.cloudLlmOptIn,
      });
      setSettings(saved);
      setNoticeMessage("Đã lưu cài đặt.");
    } catch (err) {
      setErrorMessage(describeError(err, "Không lưu được cài đặt. Hãy thử lại."));
    } finally {
      setSettingsSaving(false);
    }
  }

  async function handleDisconnect() {
    setErrorMessage(null);
    try {
      await disconnectGmail();
      const acc = await initializeAccountSession();
      setAccount(acc);
      setNoticeMessage("Đã ngắt kết nối Gmail và xóa token đã lưu.");
    } catch (err) {
      setErrorMessage(describeError(err, "Không thể ngắt kết nối Gmail. Hãy thử lại."));
    }
  }

  async function handlePurge() {
    setErrorMessage(null);
    try {
      await purgeAllData();
      setDetail(null);
      await loadInbox();
      setNoticeMessage("Đã xóa dữ liệu email và kết quả phân tích đã lưu.");
    } catch (err) {
      setErrorMessage(describeError(err, "Không thể xóa dữ liệu. Hãy thử lại."));
    }
  }

  if (bootLoading) {
    return (
      <main className="app-shell">
        <p role="status">Đang tải không gian làm việc BTMailLens AI...</p>
      </main>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-block">
          <h1>BTMailLens AI</h1>
          <div className="brand-meta">
            {!account
              ? "Chưa xác định được trạng thái kết nối"
              : account.status === "CONNECTED"
              ? `Đã kết nối Gmail (${account.maskedEmail || "chỉ đọc"})`
              : account?.status === "RECONNECT_REQUIRED"
                ? "Cần kết nối lại Gmail"
                : "Chưa kết nối Gmail · Có thể dùng dữ liệu mẫu"}
          </div>
        </div>
        <nav className="nav-actions" aria-label="Điều hướng chính">
          <button
            type="button"
            className={`btn ${tab === "inbox" ? "btn-active" : ""}`}
            aria-current={tab === "inbox" ? "page" : undefined}
            onClick={() => setTab("inbox")}
          >
            Hộp thư
          </button>
          <button
            type="button"
            className={`btn ${tab === "notifications" ? "btn-active" : ""}`}
            aria-current={tab === "notifications" ? "page" : undefined}
            onClick={() => setTab("notifications")}
          >
            Thông báo quan trọng
          </button>
          <button
            type="button"
            className={`btn ${tab === "settings" ? "btn-active" : ""}`}
            aria-current={tab === "settings" ? "page" : undefined}
            onClick={() => void openSettingsTab()}
          >
            Cài đặt
          </button>
        </nav>
        <div className="topbar-actions">
          <button
            type="button"
            className="btn btn-demo"
            disabled={syncPending !== null || !account}
            onClick={() => void handleSync("fixtures")}
          >
            Dùng dữ liệu mẫu
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={syncPending !== null || account?.status !== "CONNECTED"}
            onClick={() => void handleSync("gmail")}
          >
            Đồng bộ Gmail
          </button>
        </div>
      </header>

      {syncPending && <div className="banner banner-progress" role="status">{syncPending === "gmail" ? "Đang đồng bộ Gmail..." : "Đang đồng bộ dữ liệu mẫu..."}</div>}

      {errorMessage && (
        <div className="banner banner-error" role="alert">
          <span>{errorMessage}</span>
          <button type="button" className="btn" onClick={() => {
            if (!account) void retryInitialSession();
            else if (tab === "detail" && selectedEmailId) void openEmailDetail(selectedEmailId);
            else if (tab === "settings") void openSettingsTab();
            else void loadInbox();
          }}>
            Thử lại
          </button>
        </div>
      )}

      {noticeMessage && (
        <div className="banner" role="status">
          <span>{noticeMessage}</span>
        </div>
      )}

      {activeJob && (
        <div className="banner" role="status">
          <span>
            Trạng thái đồng bộ: <strong>{STATUS_LABELS[activeJob.status] || activeJob.status}</strong> — Đã xử lý:{" "}
            {activeJob.summaryCounts.processed ?? 0}, Đã bỏ qua:{" "}
            {activeJob.summaryCounts.skipped ?? 0}, Lỗi: {activeJob.summaryCounts.failed ?? 0}
          </span>
        </div>
      )}

      {tab === "notifications" && (
        <section className="surface-panel" aria-labelledby="notifications-heading">
          <h2 id="notifications-heading">Thông báo quan trọng</h2>
          <p>Những email đã phân tích và có mức ưu tiên cao. Danh sách tự cập nhật khi mở.</p>
          {notificationError && <p role="alert">{notificationError}</p>}
          {!account && <p>Không thể tải thông báo khi chưa kết nối được backend.</p>}
          {account && !importantEmails && !notificationError && <p role="status">Đang tải thông báo...</p>}
          {importantEmails && importantEmails.items.length === 0 && !notificationError && (
            <p>Chưa có email quan trọng.</p>
          )}
          {importantEmails && importantEmails.items.length > 0 && (
            <>
              <ul className="email-list">
                {importantEmails.items.map((item) => (
                  <li key={item.id} className="email-row">
                    <button type="button" className="email-title-btn" onClick={() => void openEmailDetail(item.id)}>
                      {item.subject}
                    </button>
                    <div className="email-meta">{item.sender} · {new Date(item.receivedAt).toLocaleString("vi-VN")}</div>
                    {item.summaryPreview && <p className="email-preview">{item.summaryPreview}</p>}
                  </li>
                ))}
              </ul>
              {importantEmails.total > importantEmails.items.length && (
                <p>Hiển thị {importantEmails.items.length} trong {importantEmails.total} email quan trọng. Xem thêm trong Hộp thư với bộ lọc ưu tiên cao.</p>
              )}
            </>
          )}
        </section>
      )}

      {tab === "inbox" && (
        <section className="inbox-section" aria-labelledby="inbox-heading">
          <div className="section-heading"><div><h2 id="inbox-heading">Hộp thư</h2><p>Lọc và xem các email đã đồng bộ.</p></div><span>{emailsPage.total} email</span></div>
          <form
            className="filter-bar"
            onSubmit={(e) => {
              e.preventDefault();
              setPage(1);
              void loadInbox();
            }}
          >
            <div className="field-group">
              <label htmlFor="filter-priority">Mức ưu tiên</label>
              <select
                id="filter-priority"
                value={priorityFilter}
                onChange={(e) => {
                  setPriorityFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">Tất cả mức ưu tiên</option>
                <option value="HIGH">Cao</option>
                <option value="MEDIUM">Trung bình</option>
                <option value="LOW">Thấp</option>
              </select>
            </div>

            <div className="field-group">
              <label htmlFor="filter-category">Chủ đề</label>
              <select
                id="filter-category"
                value={categoryFilter}
                onChange={(e) => {
                  setCategoryFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">Tất cả chủ đề</option>
                {ALL_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {CATEGORY_LABELS[c]}
                  </option>
                ))}
              </select>
            </div>

            <div className="field-group">
              <label htmlFor="filter-status">Trạng thái xử lý</label>
              <select
                id="filter-status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">Tất cả trạng thái</option>
                <option value="PROCESSED">Đã xử lý</option>
                <option value="NEW">Mới</option>
                <option value="FAILED">Lỗi</option>
                <option value="SKIPPED_SENSITIVE">Đã bỏ qua: nhạy cảm</option>
                <option value="SKIPPED_EMPTY">Đã bỏ qua: rỗng</option>
              </select>
            </div>
          </form>

          {!account ? (
            <div className="surface-panel">
              <h3>Chưa thể tải hộp thư</h3>
              <p>Hãy kiểm tra kết nối và thử lại.</p>
            </div>
          ) : inboxLoading ? (
            <div className="surface-panel" role="status">
              Đang tải email...
            </div>
          ) : emailsPage.items.length === 0 ? (
            <div className="surface-panel">
              <h3>Chưa có email phù hợp</h3>
              <p>Thử thay đổi bộ lọc, đồng bộ Gmail hoặc dùng dữ liệu mẫu để trải nghiệm.</p>
            </div>
          ) : (
            <>
              <ul className="email-list" aria-label="Danh sách email">
                {emailsPage.items.map((item) => (
                  <li key={item.id} className="email-row">
                    <div className="email-row-top">
                      <button
                        type="button"
                        className="email-title-btn"
                        onClick={() => void openEmailDetail(item.id)}
                      >
                        {item.subject}
                      </button>
                      <div className="pill-group">
                        {item.effectivePriority && (
                          <span className={`pill pill-${item.effectivePriority}`}>
                            {PRIORITY_LABELS[item.effectivePriority] || item.effectivePriority}
                          </span>
                        )}
                        {item.category && (
                          <span className="pill pill-neutral">{CATEGORY_LABELS[item.category] || item.category}</span>
                        )}
                        {item.hasDeadline && <span className="pill pill-warn">Có hạn chót</span>}
                        <span className="pill pill-neutral">{STATUS_LABELS[item.status] || item.status}</span>
                      </div>
                    </div>
                    <div className="email-meta">
                      Từ: {item.sender} · Nhận: {new Date(item.receivedAt).toLocaleString("vi-VN")}
                    </div>
                    {item.summaryPreview && (
                      <p className="email-preview">{item.summaryPreview}</p>
                    )}
                  </li>
                ))}
              </ul>

              <div className="pagination-bar">
                <span>
                  Hiển thị {emailsPage.items.length} / {emailsPage.total} email · Trang {emailsPage.page}
                </span>
                <div className="nav-actions">
                  <button
                    type="button"
                    className="btn"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    Trước
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={page * emailsPage.size >= emailsPage.total}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Tiếp
                  </button>
                </div>
              </div>
            </>
          )}
        </section>
      )}

      {tab === "detail" && (
        <section className="surface-panel" aria-label="Chi tiết phân tích email">
          <div className="email-row-top">
            <button type="button" className="btn" onClick={() => setTab("inbox")}>
              Quay lại hộp thư
            </button>
            {detail && (
              <a
                href={detail.gmailLink}
                target="_blank"
                rel="noopener noreferrer"
                className="btn"
              >
                Mở thư gốc trong Gmail
              </a>
            )}
          </div>

          {detailLoading ? (
            <p role="status">Đang tải chi tiết email...</p>
          ) : detail ? (
            <>
              <h2>{detail.subject}</h2>
              <div className="email-meta">
                Người gửi: {detail.sender} · Trạng thái: <strong>{STATUS_LABELS[detail.status] || detail.status}</strong>
                {detail.truncated ? " · Đã rút gọn ở 12.000 ký tự" : ""}
              </div>

              <dl className="detail-overview" aria-label="Thông tin phân loại email">
                <div>
                  <dt>Mức ưu tiên</dt>
                  <dd>
                    {detail.analysis ? (
                      <span className={`pill pill-${detail.analysis.effectivePriority}`}>
                        {PRIORITY_LABELS[detail.analysis.effectivePriority] || detail.analysis.effectivePriority}
                      </span>
                    ) : "Chưa phân tích"}
                  </dd>
                </div>
                <div>
                  <dt>Danh mục</dt>
                  <dd>{detail.analysis ? CATEGORY_LABELS[detail.analysis.category] || detail.analysis.category : "Chưa phân tích"}</dd>
                </div>
                <div>
                  <dt>Trạng thái</dt>
                  <dd>{STATUS_LABELS[detail.status] || detail.status}</dd>
                </div>
                <div>
                  <dt>Ngày nhận</dt>
                  <dd>{new Date(detail.receivedAt).toLocaleString("vi-VN")}</dd>
                </div>
              </dl>

              {detail.status === "SKIPPED_SENSITIVE" && (
                <div className="banner banner-warn">
                  Nội dung bảo mật nhạy cảm (mã OTP / đặt lại mật khẩu) đã được lọc trên máy và không gửi đến Gemini.
                </div>
              )}

              {detail.analysis && (
                <div className="detail-grid">
                  <div>
                    <h3>Tóm tắt ({CATEGORY_LABELS[detail.analysis.category] || detail.analysis.category})</h3>
                    <ul>
                      {detail.analysis.summary.map((pt, idx) => (
                        <li key={idx}>{pt}</li>
                      ))}
                    </ul>
                    {detail.analysis.suggestedAction && (
                      <p>
                        <strong>Việc nên làm:</strong> {detail.analysis.suggestedAction}
                      </p>
                    )}
                    <p className="email-meta">
                      <strong>Lý do phân loại:</strong> {detail.analysis.reason}
                    </p>

                    {detail.analysis.warnings.length > 0 && (
                      <div className="banner banner-warn">
                        <span>{detail.analysis.warnings.join(" ")}</span>
                      </div>
                    )}

                    <h3>Hạn chót được tìm thấy</h3>
                    {detail.deadlines.length === 0 ? (
                      <p className="email-meta">Không tìm thấy hạn chót đã xác minh.</p>
                    ) : (
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Ngày</th>
                            <th>Cụm từ gốc</th>
                            <th>Bằng chứng</th>
                            <th>Xác minh</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.deadlines.map((d) => (
                            <tr key={d.id}>
                              <td>{d.date || d.instant || "Chưa xác định"}</td>
                              <td>{d.rawText}</td>
                              <td>{d.evidence}</td>
                              <td>
                                {d.needsReview ? (
                                  <span className="pill pill-warn">Cần kiểm tra</span>
                                ) : (
                                  <span className="pill pill-ok">Có căn cứ</span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>

                  <div>
                    <div className="field-group">
                      <label htmlFor="priority-override-select">
                        Mức ưu tiên hiện tại ({PRIORITY_LABELS[detail.analysis.effectivePriority] || detail.analysis.effectivePriority})
                      </label>
                      <select
                        id="priority-override-select"
                        aria-label="Điều chỉnh mức ưu tiên"
                        value={detail.analysis.userPriority || ""}
                        onChange={(e) => void handlePriorityChange(e.target.value)}
                      >
                        <option value="">Tự động (AI: {PRIORITY_LABELS[detail.analysis.aiPriority] || detail.analysis.aiPriority})</option>
                        <option value="HIGH">Cao</option>
                        <option value="MEDIUM">Trung bình</option>
                        <option value="LOW">Thấp</option>
                      </select>
                    </div>

                    <div className="nav-actions" style={{ marginTop: "0.75rem" }}>
                      <button type="button" className="btn" onClick={() => void handleReanalyze()}>
                        Phân tích lại
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => void handleTranslate("vi")}
                      >
                        Dịch sang tiếng Việt
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => void handleTranslate("en")}
                      >
                        Dịch sang tiếng Anh
                      </button>
                    </div>

                    <h3>Bằng chứng từ email</h3>
                    <ul>
                      {detail.analysis.evidence.map((ev, i) => (
                        <li key={i}>{ev}</li>
                      ))}
                    </ul>

                    <h3>Chi tiết lượt phân tích</h3>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Tác nhân</th>
                          <th>Chế độ</th>
                          <th>Công cụ đã gọi</th>
                          <th>Thời gian</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.agentRuns.map((run) => (
                          <tr key={run.id}>
                            <td>{AGENT_LABELS[run.agentName] || run.agentName}</td>
                            <td>{RUN_MODE_LABELS[run.mode] || run.mode}</td>
                            <td>
                              {run.toolCalls.map((t) => t.name).join(", ") || "Không có"}
                            </td>
                            <td>{run.durationMs} ms</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {detail.translations.length > 0 && (
                <div style={{ marginTop: "1rem" }}>
                  <h3>
                    Bản dịch{" "}
                    {translationCacheFlag ? (
                      <span className="pill pill-ok">Dùng bản dịch đã lưu</span>
                    ) : null}
                  </h3>
                  {detail.translations.map((tr) => (
                    <div key={tr.id} style={{ marginBottom: "0.75rem" }}>
                      <strong>Ngôn ngữ: {tr.language === "vi" ? "Tiếng Việt" : "Tiếng Anh"}</strong>
                      <pre className="plain-body">{tr.translatedText}</pre>
                    </div>
                  ))}
                </div>
              )}

              {detail.bodyText && (
                <div style={{ marginTop: "1rem" }}>
                  <h3>Nội dung email</h3>
                  <pre className="plain-body">{detail.bodyText}</pre>
                </div>
              )}
            </>
          ) : null}
        </section>
      )}

      {tab === "settings" && (
        <section className="surface-panel" aria-label="Cài đặt không gian làm việc">
          <h2>Kết nối Gmail và tùy chọn AI</h2>
          <div className="nav-actions" style={{ marginBottom: "1.25rem" }}>
            <a href="/api/v1/auth/google/start" className="btn btn-primary">
              Kết nối Gmail (chỉ đọc)
            </a>
            <button type="button" className="btn" onClick={() => void handleDisconnect()}>
              Ngắt kết nối Gmail
            </button>
            <button type="button" className="btn btn-danger" onClick={() => void handlePurge()}>
              Xóa dữ liệu email đã lưu
            </button>
          </div>

          {settings && (
            <form onSubmit={(e) => void handleSaveSettings(e)}>
              <div className="filter-bar" style={{ marginTop: 0 }}>
                <div className="field-group">
                  <label htmlFor="pref-language">Ngôn ngữ tóm tắt mặc định</label>
                  <select
                    id="pref-language"
                    value={settings.language}
                    onChange={(e) =>
                      setSettings({ ...settings, language: e.target.value as LanguageType })
                    }
                  >
                    <option value="vi">Tiếng Việt (vi)</option>
                    <option value="en">Tiếng Anh (en)</option>
                  </select>
                </div>

                <div className="field-group">
                  <label htmlFor="pref-daily-limit">Giới hạn email AI mỗi ngày</label>
                  <input
                    id="pref-daily-limit"
                    type="number"
                    min={1}
                    max={500}
                    value={settings.dailyLimit}
                    onChange={(e) =>
                      setSettings({ ...settings, dailyLimit: Number(e.target.value) || 50 })
                    }
                  />
                </div>
              </div>

              <div style={{ marginTop: "1rem" }}>
                <strong>Chủ đề cần ưu tiên</strong>
                <div className="topic-grid">
                  {ALL_CATEGORIES.map((topic) => (
                    <label key={topic}>
                      <input
                        type="checkbox"
                        checked={settings.topics.includes(topic)}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...settings.topics, topic]
                            : settings.topics.filter((t) => t !== topic);
                          setSettings({ ...settings, topics: next });
                        }}
                      />{" "}
                      {CATEGORY_LABELS[topic] || topic}
                    </label>
                  ))}
                </div>
              </div>

              <div style={{ marginTop: "1rem", display: "grid", gap: "0.5rem" }}>
                <label>
                  <input
                    type="checkbox"
                    checked={settings.cloudLlmOptIn}
                    onChange={(e) =>
                      setSettings({ ...settings, cloudLlmOptIn: e.target.checked })
                    }
                  />{" "}
                  Cho phép gửi nội dung Gmail không nhạy cảm đã qua xử lý tới Google Gemini API
                </label>
              </div>

              <div style={{ marginTop: "1.25rem" }}>
                <button type="submit" className="btn btn-primary" disabled={settingsSaving}>
                  {settingsSaving ? "Đang lưu..." : "Lưu cài đặt"}
                </button>
              </div>
            </form>
          )}
        </section>
      )}
    </div>
  );
}

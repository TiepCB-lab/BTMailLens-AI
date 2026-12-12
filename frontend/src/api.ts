import type {
  AccountStatus,
  EmailDetail,
  JobAccepted,
  JobStatus,
  LanguageType,
  PagedEmails,
  PriorityType,
  SettingsData,
  TranslationResult,
} from "./types";

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let csrfTokenMemory = "";

export function setCsrfToken(token: string): void {
  csrfTokenMemory = token;
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers || {});
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && csrfTokenMemory) {
    headers.set("X-CSRF-Token", csrfTokenMemory);
  }

  const resp = await fetch(path, {
    ...init,
    method,
    headers,
    credentials: "same-origin",
  });

  if (resp.status === 204) {
    return undefined as T;
  }

  let data: unknown = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }

  if (!resp.ok) {
    const errObj = (data && typeof data === "object" ? data : {}) as Record<string, string>;
    throw new ApiClientError(
      resp.status,
      errObj.code || `HTTP_${resp.status}`,
      errObj.message || `Request failed with status ${resp.status}.`,
    );
  }
  return data as T;
}

export async function initializeAccountSession(): Promise<AccountStatus> {
  try {
    const acc = await requestJson<AccountStatus>("/api/v1/account");
    setCsrfToken(acc.csrfToken);
    return acc;
  } catch (err) {
    if (err instanceof ApiClientError && err.status === 401) {
      const boot = await requestJson<AccountStatus>("/api/v1/auth/local-session", {
        method: "POST",
      });
      setCsrfToken(boot.csrfToken);
      return boot;
    }
    throw err;
  }
}

export function fetchEmails(params: {
  page: number;
  size: number;
  priority?: string;
  category?: string;
  status?: string;
}): Promise<PagedEmails> {
  const qs = new URLSearchParams({
    page: String(params.page),
    size: String(params.size),
  });
  if (params.priority) qs.set("priority", params.priority);
  if (params.category) qs.set("category", params.category);
  if (params.status) qs.set("status", params.status);
  return requestJson<PagedEmails>(`/api/v1/emails?${qs.toString()}`);
}

export function fetchEmailDetail(emailId: string): Promise<EmailDetail> {
  return requestJson<EmailDetail>(`/api/v1/emails/${emailId}`);
}

export function triggerSync(source: "gmail" | "fixtures"): Promise<JobAccepted> {
  return requestJson<JobAccepted>("/api/v1/sync", {
    method: "POST",
    body: JSON.stringify({ source }),
  });
}

export function fetchJobStatus(jobId: string): Promise<JobStatus> {
  return requestJson<JobStatus>(`/api/v1/jobs/${jobId}`);
}

export function triggerReanalyze(emailId: string): Promise<JobAccepted> {
  return requestJson<JobAccepted>(`/api/v1/emails/${emailId}/analyze`, {
    method: "POST",
  });
}

export function requestTranslation(
  emailId: string,
  language: LanguageType,
): Promise<TranslationResult> {
  return requestJson<TranslationResult>(`/api/v1/emails/${emailId}/translations`, {
    method: "POST",
    body: JSON.stringify({ language }),
  });
}

export function updatePriorityOverride(
  emailId: string,
  priority: PriorityType | null,
): Promise<{ effectivePriority: string; userPriority: string | null }> {
  return requestJson(`/api/v1/emails/${emailId}/priority`, {
    method: "PATCH",
    body: JSON.stringify({ priority }),
  });
}

export function fetchSettings(): Promise<SettingsData> {
  return requestJson<SettingsData>("/api/v1/settings");
}

export function saveSettings(payload: Omit<SettingsData, "timezone">): Promise<SettingsData> {
  return requestJson<SettingsData>("/api/v1/settings", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function disconnectGmail(): Promise<void> {
  return requestJson<void>("/api/v1/account/connection", { method: "DELETE" });
}

export function purgeAllData(): Promise<void> {
  return requestJson<void>("/api/v1/account/data", {
    method: "DELETE",
    body: JSON.stringify({ confirm: "DELETE" }),
  });
}

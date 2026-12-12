export type CategoryType =
  | "ACADEMIC"
  | "CAREER"
  | "COMPETITION"
  | "TECHNOLOGY"
  | "PERSONAL"
  | "PROMOTION"
  | "OTHER";

export type PriorityType = "HIGH" | "MEDIUM" | "LOW";
export type LanguageType = "vi" | "en";

export interface AccountStatus {
  status: "DISCONNECTED" | "CONNECTED" | "RECONNECT_REQUIRED";
  maskedEmail: string | null;
  csrfToken: string;
}

export interface SettingsData {
  language: LanguageType;
  topics: CategoryType[];
  telegramEnabled: boolean;
  timezone: string;
  dailyLimit: number;
  cloudLlmOptIn: boolean;
}

export interface JobAccepted {
  jobId: string;
  status: string;
}

export interface JobStatus {
  id: string;
  type: string;
  status: string;
  attempts: number;
  summaryCounts: Record<string, number>;
  errorCode: string | null;
}

export interface EmailListItem {
  id: string;
  gmailMessageId: string;
  threadId: string | null;
  sender: string;
  subject: string;
  receivedAt: string;
  status: string;
  truncated: boolean;
  category: string | null;
  effectivePriority: string | null;
  summaryPreview: string | null;
  hasDeadline: boolean;
}

export interface PagedEmails {
  items: EmailListItem[];
  page: number;
  size: number;
  total: number;
}

export interface DeadlineItem {
  id: string;
  rawText: string;
  date: string | null;
  instant: string | null;
  timezone: string | null;
  evidence: string;
  needsReview: boolean;
}

export interface AnalysisData {
  category: string;
  aiPriority: string;
  userPriority: string | null;
  effectivePriority: string;
  requiresAction: boolean;
  reason: string;
  summary: string[];
  suggestedAction: string | null;
  evidence: string[];
  warnings: string[];
  model: string;
  promptVersion: string;
  updatedAt: string;
}

export interface TranslationItem {
  id: string;
  language: string;
  bodyHash: string;
  translatedText: string;
  createdAt: string;
}

export interface AgentRunItem {
  id: string;
  jobId: string;
  agentName: string;
  mode: string;
  status: string;
  durationMs: number;
  model: string;
  promptVersion: string;
  toolCalls: Array<{ name: string; status: string }>;
  errorCode: string | null;
  createdAt: string;
}

export interface EmailDetail {
  id: string;
  gmailMessageId: string;
  threadId: string | null;
  sender: string;
  subject: string;
  receivedAt: string;
  bodyText: string | null;
  truncated: boolean;
  status: string;
  gmailLink: string;
  analysis: AnalysisData | null;
  deadlines: DeadlineItem[];
  translations: TranslationItem[];
  agentRuns: AgentRunItem[];
}

export interface TranslationResult {
  jobId: string | null;
  status: string;
  cached: boolean;
  language: LanguageType;
  translatedText: string | null;
}

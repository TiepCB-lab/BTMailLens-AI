from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

CategoryType = Literal[
    "ACADEMIC",
    "CAREER",
    "COMPETITION",
    "TECHNOLOGY",
    "PERSONAL",
    "PROMOTION",
    "OTHER",
]
PriorityType = Literal["HIGH", "MEDIUM", "LOW"]
LanguageType = Literal["vi", "en"]


class ApiErrorResponse(BaseModel):
    code: str
    message: str
    requestId: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["up", "down"]
    version: str


class AccountStatusResponse(BaseModel):
    status: Literal["DISCONNECTED", "CONNECTED", "RECONNECT_REQUIRED"]
    maskedEmail: str | None = None
    csrfToken: str


class ExtractedDeadline(BaseModel):
    raw_text: str = Field(min_length=1, max_length=300)
    date: dt.date | None = None
    instant: dt.datetime | None = None
    timezone: str | None = Field(default=None, max_length=64)
    evidence: str = Field(min_length=1, max_length=500)
    needs_review: bool = False


class IntelligenceOutput(BaseModel):
    category: CategoryType
    priority: PriorityType
    requires_action: bool
    reason: str = Field(min_length=1, max_length=600)
    deadlines: list[ExtractedDeadline] = Field(default_factory=list, max_length=10)
    evidence: list[str] = Field(default_factory=list, max_length=10)


class AssistantOutput(BaseModel):
    summary: list[str] = Field(default_factory=list, max_length=8)
    suggested_action: str | None = Field(default=None, max_length=500)
    safe_notification_text: str | None = Field(default=None, max_length=400)
    translation: str | None = None
    language: LanguageType = "vi"
    warnings: list[str] = Field(default_factory=list, max_length=10)


class SettingsUpdateRequest(BaseModel):
    language: LanguageType = "vi"
    topics: list[CategoryType] = Field(
        default_factory=lambda: ["ACADEMIC", "CAREER", "COMPETITION", "TECHNOLOGY"]
    )
    telegramEnabled: bool = False
    dailyLimit: int = Field(default=50, ge=1, le=500)
    cloudLlmOptIn: bool = False


class SettingsResponse(BaseModel):
    language: LanguageType
    topics: list[str]
    telegramEnabled: bool
    timezone: str
    dailyLimit: int
    cloudLlmOptIn: bool


class SyncRequest(BaseModel):
    source: Literal["gmail", "fixtures"] | None = None


class JobAcceptedResponse(BaseModel):
    jobId: uuid.UUID
    status: str


class JobStatusResponse(BaseModel):
    id: uuid.UUID
    type: str
    status: str
    attempts: int
    summaryCounts: dict[str, Any] = Field(default_factory=dict)
    errorCode: str | None = None


class DeadlineDto(BaseModel):
    id: uuid.UUID
    rawText: str
    date: dt.date | None = None
    instant: dt.datetime | None = None
    timezone: str | None = None
    evidence: str
    needsReview: bool


class AnalysisDto(BaseModel):
    category: str
    aiPriority: str
    userPriority: str | None = None
    effectivePriority: str
    requiresAction: bool
    reason: str
    summary: list[str]
    suggestedAction: str | None = None
    evidence: list[str]
    warnings: list[str]
    model: str
    promptVersion: str
    updatedAt: dt.datetime


class TranslationDto(BaseModel):
    id: uuid.UUID
    language: str
    bodyHash: str
    translatedText: str
    createdAt: dt.datetime


class AgentRunDto(BaseModel):
    id: uuid.UUID
    jobId: uuid.UUID
    agentName: str
    mode: str
    status: str
    durationMs: int
    model: str
    promptVersion: str
    toolCalls: list[dict[str, Any]]
    errorCode: str | None = None
    createdAt: dt.datetime


class EmailListItemDto(BaseModel):
    id: uuid.UUID
    gmailMessageId: str
    threadId: str | None = None
    sender: str
    subject: str
    receivedAt: dt.datetime
    status: str
    truncated: bool
    category: str | None = None
    effectivePriority: str | None = None
    summaryPreview: str | None = None
    hasDeadline: bool = False


class PagedEmailsResponse(BaseModel):
    items: list[EmailListItemDto]
    page: int
    size: int
    total: int


class EmailDetailResponse(BaseModel):
    id: uuid.UUID
    gmailMessageId: str
    threadId: str | None = None
    sender: str
    subject: str
    receivedAt: dt.datetime
    bodyText: str | None = None
    truncated: bool
    status: str
    gmailLink: str
    analysis: AnalysisDto | None = None
    deadlines: list[DeadlineDto] = Field(default_factory=list)
    translations: list[TranslationDto] = Field(default_factory=list)
    agentRuns: list[AgentRunDto] = Field(default_factory=list)


class TranslationRequest(BaseModel):
    language: LanguageType = "vi"


class TranslationResultResponse(BaseModel):
    jobId: uuid.UUID | None = None
    status: str
    cached: bool
    language: LanguageType
    translatedText: str | None = None


class PriorityOverrideRequest(BaseModel):
    priority: PriorityType | None = None


class PriorityOverrideResponse(BaseModel):
    emailId: uuid.UUID
    aiPriority: str
    userPriority: str | None = None
    effectivePriority: str


class ClaimNotificationsRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


class ClaimedNotificationItem(BaseModel):
    notificationId: uuid.UUID
    emailId: uuid.UUID
    claimToken: str
    safeText: str
    dedupeKey: str


class ClaimNotificationsResponse(BaseModel):
    items: list[ClaimedNotificationItem]


class AckNotificationRequest(BaseModel):
    claimToken: str = Field(min_length=1, max_length=256)
    providerMessageId: str | None = Field(default=None, max_length=256)


class FailNotificationRequest(BaseModel):
    claimToken: str = Field(min_length=1, max_length=256)
    outcome: Literal["RETRYABLE", "PERMANENT", "UNKNOWN"]
    errorCode: str = Field(min_length=1, max_length=128)


class PurgeDataRequest(BaseModel):
    confirm: Literal["DELETE"]

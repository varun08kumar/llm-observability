// event mirrors the Python InferenceLogEvent / ProcessedLogEvent wire formats
// that flow through the Kafka pipeline. Field names match the JSON tags used
// by the Python SDK so messages are interoperable.
package event

import "time"

type TokenUsage struct {
	PromptTokens     int `json:"prompt_tokens"`
	CompletionTokens int `json:"completion_tokens"`
	TotalTokens      int `json:"total_tokens"`
}

type InferenceLogEvent struct {
	RequestID        string         `json:"request_id"`
	CorrelationID    *string        `json:"correlation_id"`
	SessionID        *string        `json:"session_id"`
	ConversationID   *string        `json:"conversation_id"`
	UserID           *string        `json:"user_id"`
	Provider         string         `json:"provider"`
	Model            string         `json:"model"`
	Endpoint         *string        `json:"endpoint"`
	PromptPreview    string         `json:"prompt_preview"`
	ResponsePreview  string         `json:"response_preview"`
	Usage            TokenUsage     `json:"usage"`
	LatencyMs        float64        `json:"latency_ms"`
	Status           string         `json:"status"`
	Error            *string        `json:"error"`
	ProviderMetadata map[string]any `json:"provider_metadata"`
	Timestamp        time.Time      `json:"timestamp"`
}

type ProcessedLogEvent struct {
	RequestID        string         `json:"request_id"`
	CorrelationID    *string        `json:"correlation_id"`
	SessionID        *string        `json:"session_id"`
	ConversationID   *string        `json:"conversation_id"`
	UserID           *string        `json:"user_id"`
	Provider         string         `json:"provider"`
	Model            string         `json:"model"`
	Endpoint         *string        `json:"endpoint"`
	PromptPreview    string         `json:"prompt_preview"`
	ResponsePreview  string         `json:"response_preview"`
	PromptTokens     int            `json:"prompt_tokens"`
	CompletionTokens int            `json:"completion_tokens"`
	TotalTokens      int            `json:"total_tokens"`
	LatencyMs        float64        `json:"latency_ms"`
	Status           string         `json:"status"`
	Error            *string        `json:"error"`
	Metadata         map[string]any `json:"metadata"`
	Timestamp        time.Time      `json:"timestamp"`
	IngestedAt       time.Time      `json:"ingested_at"`
	PIIRedacted      bool           `json:"pii_redacted"`
}

// consumer reads from inference.logs, applies PII redaction and normalisation,
// and publishes each result to processed.logs.  Invalid messages are routed to
// the dead-letter topic so a single poison message never stalls the partition.
// Offsets are committed only after a message is durably handled (at-least-once).
package consumer

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"strings"
	"time"

	"github.com/google/uuid"
	kafka "github.com/segmentio/kafka-go"

	"chatbot/ingestion-service/internal/config"
	"chatbot/ingestion-service/internal/event"
	"chatbot/ingestion-service/internal/pii"
)

type dlqMessage struct {
	SourceTopic string    `json:"source_topic"`
	Reason      string    `json:"reason"`
	Raw         string    `json:"raw"`
	Key         string    `json:"key,omitempty"`
	Timestamp   time.Time `json:"timestamp"`
}

type Consumer struct {
	cfg      *config.Config
	redactor *pii.Redactor
	reader   *kafka.Reader
	writer   *kafka.Writer
	dlq      *kafka.Writer
}

func New(cfg *config.Config, redactor *pii.Redactor) *Consumer {
	reader := kafka.NewReader(kafka.ReaderConfig{
		Brokers:  []string{cfg.KafkaBootstrapServers},
		Topic:    cfg.InferenceTopic,
		GroupID:  cfg.ConsumerGroup,
		MaxBytes: 10e6,
	})
	writer := &kafka.Writer{
		Addr:         kafka.TCP(cfg.KafkaBootstrapServers),
		Topic:        cfg.ProcessedTopic,
		Balancer:     &kafka.Hash{},
		RequiredAcks: kafka.RequireAll,
	}
	dlq := &kafka.Writer{
		Addr:         kafka.TCP(cfg.KafkaBootstrapServers),
		Topic:        cfg.DeadLetterTopic,
		Balancer:     &kafka.LeastBytes{},
		RequiredAcks: kafka.RequireOne,
	}
	return &Consumer{cfg: cfg, redactor: redactor, reader: reader, writer: writer, dlq: dlq}
}

func (c *Consumer) Run(ctx context.Context) error {
	slog.Info("ingestion consumer started", "topic", c.cfg.InferenceTopic)
	defer func() {
		c.reader.Close()
		c.writer.Close()
		c.dlq.Close()
		slog.Info("ingestion consumer stopped")
	}()

	for {
		msg, err := c.reader.FetchMessage(ctx)
		if err != nil {
			if ctx.Err() != nil {
				return nil // clean shutdown
			}
			return fmt.Errorf("fetch: %w", err)
		}

		if err := c.handle(ctx, msg); err != nil {
			slog.Error("failed to handle message, not committing", "error", err)
			// Not committing lets the broker redeliver after a rebalance.
			continue
		}

		if err := c.reader.CommitMessages(ctx, msg); err != nil {
			if ctx.Err() != nil {
				return nil
			}
			slog.Error("commit failed", "error", err)
		}
	}
}

func (c *Consumer) handle(ctx context.Context, msg kafka.Message) error {
	var raw event.InferenceLogEvent
	if err := json.Unmarshal(msg.Value, &raw); err != nil {
		return c.sendToDLQ(ctx, msg, fmt.Sprintf("malformed JSON: %v", err))
	}

	if raw.RequestID == "" {
		id := uuid.New().String()
		raw.RequestID = strings.ReplaceAll(id, "-", "")
	}
	if raw.Status == "" {
		raw.Status = "success"
	}
	if raw.Timestamp.IsZero() {
		raw.Timestamp = time.Now().UTC()
	}

	processed := c.process(raw)
	payload, err := json.Marshal(processed)
	if err != nil {
		return fmt.Errorf("marshal: %w", err)
	}

	key := processed.RequestID
	if processed.ConversationID != nil && *processed.ConversationID != "" {
		key = *processed.ConversationID
	}
	if err := c.writer.WriteMessages(ctx, kafka.Message{
		Key:   []byte(key),
		Value: payload,
	}); err != nil {
		return fmt.Errorf("publish to processed topic: %w", err)
	}
	return nil
}

func (c *Consumer) process(raw event.InferenceLogEvent) event.ProcessedLogEvent {
	prompt, pChanged := c.redactor.RedactText(raw.PromptPreview)
	response, rChanged := c.redactor.RedactText(raw.ResponsePreview)

	meta := raw.ProviderMetadata
	if meta == nil {
		meta = map[string]any{}
	}
	cleanMeta, mChanged := c.redactor.RedactMetadata(meta)
	cleanMeta["ingested_by"] = "ingestion-service-go"

	return event.ProcessedLogEvent{
		RequestID:        raw.RequestID,
		CorrelationID:    raw.CorrelationID,
		SessionID:        raw.SessionID,
		ConversationID:   raw.ConversationID,
		UserID:           raw.UserID,
		Provider:         strings.ToLower(strings.TrimSpace(raw.Provider)),
		Model:            strings.TrimSpace(raw.Model),
		Endpoint:         raw.Endpoint,
		PromptPreview:    truncate(prompt, 256),
		ResponsePreview:  truncate(response, 256),
		PromptTokens:     raw.Usage.PromptTokens,
		CompletionTokens: raw.Usage.CompletionTokens,
		TotalTokens:      raw.Usage.TotalTokens,
		LatencyMs:        raw.LatencyMs,
		Status:           raw.Status,
		Error:            raw.Error,
		Metadata:         cleanMeta,
		Timestamp:        raw.Timestamp,
		IngestedAt:       time.Now().UTC(),
		PIIRedacted:      pChanged || rChanged || mChanged,
	}
}

func (c *Consumer) sendToDLQ(ctx context.Context, msg kafka.Message, reason string) error {
	d := dlqMessage{
		SourceTopic: c.cfg.InferenceTopic,
		Reason:      reason,
		Raw:         string(msg.Value),
		Timestamp:   time.Now().UTC(),
	}
	if msg.Key != nil {
		d.Key = string(msg.Key)
	}
	payload, _ := json.Marshal(d)
	if err := c.dlq.WriteMessages(ctx, kafka.Message{Value: payload}); err != nil {
		slog.Error("failed to write to DLQ", "error", err, "reason", reason)
	}
	slog.Warn("routed message to DLQ", "reason", reason)
	return nil // DLQ write failure is not fatal; we still commit the bad offset
}

func truncate(s string, max int) string {
	if len([]rune(s)) <= max {
		return s
	}
	return string([]rune(s)[:max])
}

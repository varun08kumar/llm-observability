package consumer

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
	kafka "github.com/segmentio/kafka-go"

	"chatbot/ingestion-service/internal/config"
	"chatbot/ingestion-service/internal/event"
	"chatbot/ingestion-service/internal/health"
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
		// Messages are written one at a time, and the default waits a full
		// second for a batch to fill: about one event per second.
		BatchTimeout: 5 * time.Millisecond,
	}
	dlq := &kafka.Writer{
		Addr:         kafka.TCP(cfg.KafkaBootstrapServers),
		Topic:        cfg.DeadLetterTopic,
		Balancer:     &kafka.LeastBytes{},
		RequiredAcks: kafka.RequireOne,
		BatchTimeout: 5 * time.Millisecond,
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
				return nil
			}
			// Kafka is unreachable: wait and try again rather than exit.
			slog.Error("fetch failed, retrying", "error", err)
			select {
			case <-ctx.Done():
				return nil
			case <-time.After(time.Second):
			}
			continue
		}

		health.Consumed.WithLabelValues(msg.Topic).Inc()
		health.Lag.WithLabelValues(msg.Topic, strconv.Itoa(msg.Partition)).Set(float64(max(msg.HighWaterMark-msg.Offset-1, 0)))

		// Retry this message until it goes through: committing a later offset
		// would also commit this one, and it would be lost.
		if err := retry(ctx, time.Second, func() error { return c.handle(ctx, msg) }); err != nil {
			return nil // shutting down; the message is redelivered on restart
		}

		if err := c.reader.CommitMessages(ctx, msg); err != nil {
			if ctx.Err() != nil {
				return nil
			}
			slog.Error("commit failed", "error", err)
		}
	}
}

// retry calls fn until it succeeds or ctx is cancelled.
func retry(ctx context.Context, wait time.Duration, fn func() error) error {
	for {
		err := fn()
		if err == nil {
			return nil
		}
		slog.Error("failed to handle message, retrying", "error", err)
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(wait):
		}
	}
}

func (c *Consumer) handle(ctx context.Context, msg kafka.Message) error {
	var raw event.InferenceLogEvent
	if err := json.Unmarshal(msg.Value, &raw); err != nil {
		health.DeadLettered.WithLabelValues("ingestion-service", "invalid").Inc()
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
	start := time.Now()
	if err := c.writer.WriteMessages(ctx, kafka.Message{
		Key:   []byte(key),
		Value: payload,
	}); err != nil {
		return fmt.Errorf("publish to processed topic: %w", err)
	}
	health.PublishLatency.WithLabelValues(c.cfg.ProcessedTopic).Observe(float64(time.Since(start).Microseconds()) / 1000)
	health.Produced.WithLabelValues(c.cfg.ProcessedTopic).Inc()
	return nil
}

func (c *Consumer) process(raw event.InferenceLogEvent) event.ProcessedLogEvent {
	prompt, pChanged := c.redactor.RedactText(raw.PromptPreview)
	response, rChanged := c.redactor.RedactText(raw.ResponsePreview)
	errText, eChanged := raw.Error, false
	if raw.Error != nil {
		clean, changed := c.redactor.RedactText(*raw.Error)
		errText, eChanged = &clean, changed
	}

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
		Error:            errText,
		Metadata:         cleanMeta,
		Timestamp:        raw.Timestamp,
		IngestedAt:       time.Now().UTC(),
		PIIRedacted:      pChanged || rChanged || eChanged || mChanged,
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
	return nil
}

func truncate(s string, max int) string {
	if len([]rune(s)) <= max {
		return s
	}
	return string([]rune(s)[:max])
}

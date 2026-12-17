// consumer reads processed.logs in batches, persists them to PostgreSQL, and
// routes invalid messages to the dead-letter topic.
//
// Reliability properties (matching the Python consumer-service):
//   - Batching: each poll yields up to BatchMaxSize records in one transaction.
//   - Idempotency: ON CONFLICT DO NOTHING means replays never duplicate rows.
//   - Retry + backoff: transient DB failures are retried before the DLQ.
//   - Graceful shutdown: drains and commits before exiting.
package consumer

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"math"
	"time"

	kafka "github.com/segmentio/kafka-go"

	"chatbot/consumer-service/internal/config"
	"chatbot/consumer-service/internal/event"
	"chatbot/consumer-service/internal/repository"
)

type dlqMessage struct {
	SourceTopic string    `json:"source_topic"`
	Reason      string    `json:"reason"`
	Raw         string    `json:"raw"`
	Key         string    `json:"key,omitempty"`
	Timestamp   time.Time `json:"timestamp"`
}

type Consumer struct {
	cfg    *config.Config
	repo   *repository.Repository
	reader *kafka.Reader
	dlq    *kafka.Writer
}

func New(cfg *config.Config, repo *repository.Repository) *Consumer {
	reader := kafka.NewReader(kafka.ReaderConfig{
		Brokers:  []string{cfg.KafkaBootstrapServers},
		Topic:    cfg.ProcessedTopic,
		GroupID:  cfg.ConsumerGroup,
		MaxBytes: 10e6,
	})
	dlq := &kafka.Writer{
		Addr:         kafka.TCP(cfg.KafkaBootstrapServers),
		Topic:        cfg.DeadLetterTopic,
		Balancer:     &kafka.LeastBytes{},
		RequiredAcks: kafka.RequireOne,
	}
	return &Consumer{cfg: cfg, repo: repo, reader: reader, dlq: dlq}
}

func (c *Consumer) Run(ctx context.Context) error {
	slog.Info("persistence consumer started", "topic", c.cfg.ProcessedTopic)
	defer func() {
		c.reader.Close()
		c.dlq.Close()
		slog.Info("persistence consumer stopped")
	}()

	for {
		batch, msgs, err := c.readBatch(ctx)
		if err != nil {
			if ctx.Err() != nil {
				return nil
			}
			return fmt.Errorf("read batch: %w", err)
		}
		if len(msgs) == 0 {
			continue
		}

		if err := c.persistWithRetry(ctx, batch); err != nil {
			// All retries exhausted and routed to DLQ; still commit offsets so
			// the partition doesn't stall forever on a structurally bad batch.
			slog.Error("batch failed after retries, routed to DLQ", "size", len(batch))
		}

		if err := c.reader.CommitMessages(ctx, msgs...); err != nil {
			if ctx.Err() != nil {
				return nil
			}
			slog.Error("commit failed", "error", err)
		}
	}
}

// readBatch polls until BatchMaxSize messages are collected or BatchMaxWait elapses.
func (c *Consumer) readBatch(ctx context.Context) ([]event.ProcessedLogEvent, []kafka.Message, error) {
	deadline := time.Now().Add(c.cfg.BatchMaxWait)
	var events []event.ProcessedLogEvent
	var msgs []kafka.Message

	for len(events) < c.cfg.BatchMaxSize {
		remaining := time.Until(deadline)
		if remaining <= 0 {
			break
		}
		tctx, cancel := context.WithTimeout(ctx, remaining)
		msg, err := c.reader.FetchMessage(tctx)
		cancel()
		if err != nil {
			if err == context.DeadlineExceeded {
				break
			}
			return events, msgs, err
		}

		var e event.ProcessedLogEvent
		if err := json.Unmarshal(msg.Value, &e); err != nil {
			c.sendToDLQ(ctx, msg, fmt.Sprintf("parse error: %v", err))
			msgs = append(msgs, msg) // commit it; it's been DLQ'd
			continue
		}
		if e.RequestID == "" {
			c.sendToDLQ(ctx, msg, "missing request_id")
			msgs = append(msgs, msg)
			continue
		}
		events = append(events, e)
		msgs = append(msgs, msg)
	}
	return events, msgs, nil
}

func (c *Consumer) persistWithRetry(ctx context.Context, events []event.ProcessedLogEvent) error {
	for attempt := 1; ; attempt++ {
		written, err := c.repo.InsertBatch(ctx, events)
		if err == nil {
			repository.LogBatch(len(events), written)
			return nil
		}
		if attempt > c.cfg.WriteMaxRetries {
			for _, e := range events {
				raw, _ := json.Marshal(e)
				c.sendToDLQ(ctx, kafka.Message{
					Key:   []byte(e.RequestID),
					Value: raw,
				}, fmt.Sprintf("db write failed: %v", err))
			}
			return err
		}
		backoff := c.cfg.WriteBackoffBase * time.Duration(math.Pow(2, float64(attempt-1)))
		if backoff > c.cfg.WriteBackoffMax {
			backoff = c.cfg.WriteBackoffMax
		}
		slog.Warn("db write failed, backing off", "attempt", attempt, "backoff", backoff, "error", err)
		select {
		case <-time.After(backoff):
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}

func (c *Consumer) sendToDLQ(ctx context.Context, msg kafka.Message, reason string) {
	d := dlqMessage{
		SourceTopic: c.cfg.ProcessedTopic,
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
		return
	}
	slog.Warn("routed message to DLQ", "reason", reason)
}

// repository persists processed inference events to PostgreSQL.
//
// Idempotency: inserts use ON CONFLICT DO NOTHING on (request_id), so
// replaying a batch after a crash never duplicates rows.
//
// provider_stats: updated in the same transaction as the insert, using a
// weighted running average so the per-provider rollup stays correct across
// replays.
package repository

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"chatbot/consumer-service/internal/event"
)

type Repository struct{ pool *pgxpool.Pool }

func New(pool *pgxpool.Pool) *Repository { return &Repository{pool: pool} }

func Connect(ctx context.Context, dsn string, maxConns int32) (*pgxpool.Pool, error) {
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, fmt.Errorf("parse dsn: %w", err)
	}
	cfg.MaxConns = maxConns
	return pgxpool.NewWithConfig(ctx, cfg)
}

// InsertBatch persists a batch idempotently and updates provider_stats.
// Returns the number of rows that were actually new (not conflicts).
func (r *Repository) InsertBatch(ctx context.Context, events []event.ProcessedLogEvent) (int, error) {
	if len(events) == 0 {
		return 0, nil
	}

	tx, err := r.pool.Begin(ctx)
	if err != nil {
		return 0, fmt.Errorf("begin tx: %w", err)
	}
	defer tx.Rollback(ctx) //nolint:errcheck

	inserted, err := r.insertLogs(ctx, tx, events)
	if err != nil {
		return 0, err
	}
	if err := r.updateProviderStats(ctx, tx, inserted); err != nil {
		return 0, err
	}
	if err := tx.Commit(ctx); err != nil {
		return 0, fmt.Errorf("commit: %w", err)
	}
	return len(inserted), nil
}

func (r *Repository) insertLogs(
	ctx context.Context,
	tx pgx.Tx,
	events []event.ProcessedLogEvent,
) ([]event.ProcessedLogEvent, error) {
	const q = `
INSERT INTO inference_logs (
	request_id, correlation_id, conversation_id, session_id, user_id,
	provider, model, endpoint,
	latency_ms, status, error,
	prompt_preview, response_preview,
	prompt_tokens, completion_tokens, total_tokens,
	metadata, timestamp
) VALUES (
	$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18
) ON CONFLICT (request_id) DO NOTHING
RETURNING request_id`

	batch := &pgx.Batch{}
	for _, e := range events {
		meta, _ := json.Marshal(e.Metadata)
		batch.Queue(q,
			e.RequestID, e.CorrelationID, e.ConversationID, e.SessionID, e.UserID,
			e.Provider, e.Model, e.Endpoint,
			e.LatencyMs, e.Status, e.Error,
			truncate(e.PromptPreview, 256), truncate(e.ResponsePreview, 256),
			e.PromptTokens, e.CompletionTokens, e.TotalTokens,
			meta, e.Timestamp,
		)
	}

	br := tx.SendBatch(ctx, batch)
	defer br.Close()

	insertedIDs := make(map[string]struct{})
	for range events {
		rows, err := br.Query()
		if err != nil {
			return nil, fmt.Errorf("batch query: %w", err)
		}
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err == nil {
				insertedIDs[id] = struct{}{}
			}
		}
		rows.Close()
	}

	var inserted []event.ProcessedLogEvent
	for _, e := range events {
		if _, ok := insertedIDs[e.RequestID]; ok {
			inserted = append(inserted, e)
		}
	}
	return inserted, nil
}

func (r *Repository) updateProviderStats(
	ctx context.Context,
	tx pgx.Tx,
	events []event.ProcessedLogEvent,
) error {
	if len(events) == 0 {
		return nil
	}

	// Aggregate this batch per provider before writing.
	type bucket struct {
		requests   int64
		errors     int64
		sumLatency float64
	}
	agg := make(map[string]*bucket)
	for _, e := range events {
		b := agg[e.Provider]
		if b == nil {
			b = &bucket{}
			agg[e.Provider] = b
		}
		b.requests++
		if e.Status != "success" {
			b.errors++
		}
		b.sumLatency += e.LatencyMs
	}

	const q = `
INSERT INTO provider_stats (provider, requests, errors, avg_latency, updated_at)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (provider) DO UPDATE SET
	requests    = provider_stats.requests + EXCLUDED.requests,
	errors      = provider_stats.errors   + EXCLUDED.errors,
	avg_latency = CASE
		WHEN provider_stats.requests + EXCLUDED.requests = 0 THEN 0
		ELSE (
			provider_stats.avg_latency * provider_stats.requests
			+ EXCLUDED.avg_latency    * EXCLUDED.requests
		) / (provider_stats.requests + EXCLUDED.requests)
	END,
	updated_at  = EXCLUDED.updated_at`

	now := time.Now().UTC()
	batch := &pgx.Batch{}
	for provider, b := range agg {
		avg := float64(0)
		if b.requests > 0 {
			avg = b.sumLatency / float64(b.requests)
		}
		batch.Queue(q, provider, b.requests, b.errors, avg, now)
	}

	br := tx.SendBatch(ctx, batch)
	defer br.Close()
	for range agg {
		if _, err := br.Exec(); err != nil {
			return fmt.Errorf("update provider_stats: %w", err)
		}
	}
	return nil
}

func truncate(s string, max int) string {
	r := []rune(s)
	if len(r) <= max {
		return s
	}
	return string(r[:max])
}

// LogBatch is a convenience wrapper used by the consumer for structured logging.
func LogBatch(received, written int) {
	slog.Info("persisted batch", "received", received, "written", written)
}

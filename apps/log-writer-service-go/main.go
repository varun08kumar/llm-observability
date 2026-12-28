package main

import (
	"context"
	"log/slog"
	"os"
	"os/signal"
	"sync/atomic"
	"syscall"

	"chatbot/log-writer-service/internal/config"
	"chatbot/log-writer-service/internal/consumer"
	"chatbot/log-writer-service/internal/health"
	"chatbot/log-writer-service/internal/repository"
)

func main() {
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stdout, nil)))

	cfg := config.Load()

	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer cancel()

	pool, err := repository.Connect(ctx, cfg.DatabaseURL, int32(cfg.DBPoolSize))
	if err != nil {
		slog.Error("failed to connect to database", "error", err)
		os.Exit(1)
	}
	defer pool.Close()

	repo := repository.New(pool)
	c := consumer.New(cfg, repo)

	var running atomic.Bool
	running.Store(true)
	health.Serve(ctx, ":8003", health.Handler(map[string]health.Check{
		"database": func(ctx context.Context) bool { return pool.Ping(ctx) == nil },
		"consumer": func(context.Context) bool { return running.Load() },
	}))

	if err := c.Run(ctx); err != nil {
		slog.Error("log writer service exited with error", "error", err)
		os.Exit(1)
	}
}

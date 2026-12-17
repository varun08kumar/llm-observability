package main

import (
	"context"
	"log/slog"
	"os"
	"os/signal"
	"syscall"

	"chatbot/ingestion-service/internal/config"
	"chatbot/ingestion-service/internal/consumer"
	"chatbot/ingestion-service/internal/pii"
)

func main() {
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stdout, nil)))

	cfg := config.Load()
	redactor := pii.New(cfg.PIIRedactionEnabled)
	c := consumer.New(cfg, redactor)

	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer cancel()

	if err := c.Run(ctx); err != nil {
		slog.Error("ingestion service exited with error", "error", err)
		os.Exit(1)
	}
}

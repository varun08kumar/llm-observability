// Package health serves the endpoints Kubernetes, the test scripts and Prometheus read.
package health

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// Metric names match the ones the Grafana dashboards query.
var (
	Consumed       = counter("kafka_messages_consumed_total", "Total messages consumed from Kafka.", "topic")
	Produced       = counter("kafka_messages_produced_total", "Total messages produced to Kafka.", "topic")
	DeadLettered   = counter("dlq_messages_total", "Total messages routed to the dead-letter queue.", "source", "reason")
	PublishLatency = histogram("kafka_publish_latency_ms", "Kafka publish latency in milliseconds.", "topic")
	Lag            = promauto.NewGaugeVec(prometheus.GaugeOpts{Name: "kafka_consumer_lag", Help: "Records behind, per topic and partition."}, []string{"topic", "partition"})
)

func counter(name, help string, labels ...string) *prometheus.CounterVec {
	return promauto.NewCounterVec(prometheus.CounterOpts{Name: name, Help: help}, labels)
}

func histogram(name, help string, labels ...string) *prometheus.HistogramVec {
	return promauto.NewHistogramVec(prometheus.HistogramOpts{Name: name, Help: help, Buckets: []float64{1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000}}, labels)
}

// Check reports whether one dependency is usable.
type Check func(context.Context) bool

// Handler returns /health (alive), /health/ready (dependencies) and /metrics.
func Handler(checks map[string]Check) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/health", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{"status": "ok"})
	})
	mux.HandleFunc("/health/ready", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		code, status, results := http.StatusOK, "ready", map[string]bool{}
		for name, check := range checks {
			results[name] = check(ctx)
			if !results[name] {
				code, status = http.StatusServiceUnavailable, "not_ready"
			}
		}
		writeJSON(w, code, map[string]any{"status": status, "checks": results})
	})
	mux.Handle("/metrics", promhttp.Handler())
	return mux
}

// Serve runs the handler until ctx is cancelled.
func Serve(ctx context.Context, addr string, handler http.Handler) {
	server := &http.Server{Addr: addr, Handler: handler, ReadHeaderTimeout: 5 * time.Second}
	go func() {
		<-ctx.Done()
		_ = server.Close()
	}()
	go func() {
		if err := server.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			slog.Error("health server stopped", "error", err)
		}
	}()
}

func writeJSON(w http.ResponseWriter, code int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(body)
}

package config

import (
	"log/slog"
	"os"
	"strconv"
	"strings"
	"time"
)

type Config struct {
	KafkaBootstrapServers string
	ProcessedTopic        string
	DeadLetterTopic       string
	ConsumerGroup         string
	DatabaseURL           string
	DBPoolSize            int
	BatchMaxSize          int
	BatchMaxWait          time.Duration
	WriteMaxRetries       int
	WriteBackoffBase      time.Duration
	WriteBackoffMax       time.Duration
}

func Load() *Config {
	return &Config{
		KafkaBootstrapServers: getEnv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
		ProcessedTopic:        getEnv("PROCESSED_TOPIC", "processed.logs"),
		DeadLetterTopic:       getEnv("DEAD_LETTER_TOPIC", "dead-letter"),
		// Kept from the service's old name: Kafka stores read positions per group.
		ConsumerGroup:    getEnv("CONSUMER_GROUP", "consumer-service"),
		DatabaseURL:      pgxURL(mustEnv("DATABASE_URL")),
		DBPoolSize:       getEnvInt("DB_POOL_SIZE", 10),
		BatchMaxSize:     getEnvInt("BATCH_MAX_SIZE", 200),
		BatchMaxWait:     time.Duration(getEnvInt("BATCH_MAX_WAIT_MS", 1000)) * time.Millisecond,
		WriteMaxRetries:  getEnvInt("WRITE_MAX_RETRIES", 5),
		WriteBackoffBase: time.Duration(getEnvFloat("WRITE_BACKOFF_BASE_S", 0.2)*1000) * time.Millisecond,
		WriteBackoffMax:  time.Duration(getEnvFloat("WRITE_BACKOFF_MAX_S", 10)*1000) * time.Millisecond,
	}
}

// pgxURL drops the SQLAlchemy driver suffix, which pgx does not understand.
func pgxURL(url string) string {
	return strings.Replace(url, "postgresql+asyncpg://", "postgresql://", 1)
}

func mustEnv(key string) string {
	v := os.Getenv(key)
	if v == "" {
		slog.Error("required environment variable not set", "key", key)
		os.Exit(1)
	}
	return v
}

func getEnv(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func getEnvInt(key string, def int) int {
	if v := os.Getenv(key); v != "" {
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
	}
	return def
}

func getEnvFloat(key string, def float64) float64 {
	if v := os.Getenv(key); v != "" {
		if f, err := strconv.ParseFloat(v, 64); err == nil {
			return f
		}
	}
	return def
}

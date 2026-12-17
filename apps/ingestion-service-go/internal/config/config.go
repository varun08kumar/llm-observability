package config

import (
	"os"
	"strconv"
)

type Config struct {
	KafkaBootstrapServers string
	InferenceTopic        string
	ProcessedTopic        string
	DeadLetterTopic       string
	ConsumerGroup         string
	MaxPollRecords        int
	PIIRedactionEnabled   bool
}

func Load() *Config {
	return &Config{
		KafkaBootstrapServers: getEnv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
		InferenceTopic:        getEnv("INFERENCE_TOPIC", "inference.logs"),
		ProcessedTopic:        getEnv("PROCESSED_TOPIC", "processed.logs"),
		DeadLetterTopic:       getEnv("DEAD_LETTER_TOPIC", "dead-letter"),
		ConsumerGroup:         getEnv("CONSUMER_GROUP", "ingestion-service"),
		MaxPollRecords:        getEnvInt("MAX_POLL_RECORDS", 500),
		PIIRedactionEnabled:   getEnvBool("PII_REDACTION_ENABLED", true),
	}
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

func getEnvBool(key string, def bool) bool {
	if v := os.Getenv(key); v != "" {
		if b, err := strconv.ParseBool(v); err == nil {
			return b
		}
	}
	return def
}

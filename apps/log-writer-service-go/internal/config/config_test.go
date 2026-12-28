package config

import "testing"

func TestPgxURLAcceptsTheSharedSQLAlchemyURL(t *testing.T) {
	got := pgxURL("postgresql+asyncpg://u:p@db:5432/app")
	if got != "postgresql://u:p@db:5432/app" {
		t.Fatalf("got %q", got)
	}
}

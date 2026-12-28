package consumer

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestRetryRepeatsUntilTheMessageGoesThrough(t *testing.T) {
	calls := 0
	err := retry(context.Background(), time.Millisecond, func() error {
		calls++
		if calls < 3 {
			return errors.New("kafka unavailable")
		}
		return nil
	})
	if err != nil || calls != 3 {
		t.Fatalf("err=%v calls=%d, want nil and 3", err, calls)
	}
}

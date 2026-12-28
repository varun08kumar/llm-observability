package pii

import (
	"strings"
	"testing"
)

func TestRedactTextRemovesPersonalData(t *testing.T) {
	out, changed := New(true).RedactText("mail a@example.com, card 4111111111111111, key sk-ant-usr-abc_DEF-123456789012345")
	for _, secret := range []string{"a@example.com", "4111111111111111", "abc_DEF"} {
		if strings.Contains(out, secret) {
			t.Errorf("%q survived: %s", secret, out)
		}
	}
	if !changed {
		t.Error("expected changed to be true")
	}
}

// pii redacts common direct identifiers from text before events are persisted.
// Patterns match the Python pii.py implementation exactly so behaviour is
// identical whether the Go or Python ingestion service is running.
package pii

import "regexp"

type rule struct {
	replacement string
	re          *regexp.Regexp
}

// ordered most-specific first, same as the Python implementation.
var rules = []rule{
	{"[REDACTED_EMAIL]", regexp.MustCompile(`[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}`)},
	{"[REDACTED_CARD]", regexp.MustCompile(`\b(?:\d[ \-]*?){13,16}\b`)},
	{"[REDACTED_SSN]", regexp.MustCompile(`\b\d{3}-\d{2}-\d{4}\b`)},
	{"[REDACTED_API_KEY]", regexp.MustCompile(`\b(?:sk|pk|rk)-[A-Za-z0-9]{16,}\b`)},
	{"[REDACTED_IP]", regexp.MustCompile(`\b(?:\d{1,3}\.){3}\d{1,3}\b`)},
	{"[REDACTED_PHONE]", regexp.MustCompile(`(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{3}\)?[\s.\-]?)\d{3}[\s.\-]?\d{4}`)},
}

type Redactor struct{ enabled bool }

func New(enabled bool) *Redactor { return &Redactor{enabled: enabled} }

func (r *Redactor) RedactText(text string) (string, bool) {
	if !r.enabled || text == "" {
		return text, false
	}
	out := text
	for _, rule := range rules {
		out = rule.re.ReplaceAllString(out, rule.replacement)
	}
	return out, out != text
}

func (r *Redactor) RedactMetadata(meta map[string]any) (map[string]any, bool) {
	if !r.enabled || len(meta) == 0 {
		return meta, false
	}
	changed := false
	clean := make(map[string]any, len(meta))
	for k, v := range meta {
		if s, ok := v.(string); ok {
			redacted, did := r.RedactText(s)
			clean[k] = redacted
			changed = changed || did
		} else {
			clean[k] = v
		}
	}
	return clean, changed
}

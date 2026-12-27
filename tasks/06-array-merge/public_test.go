package phpport_test

import (
	"encoding/json"
	"os"
	"testing"

	"phpport/internal/harness"
)

// 逐筆執行 public_cases.json，和 public_expected.json（原 PHP 實際執行的輸出）比對。
func TestPublicCases(t *testing.T) {
	var cases struct {
		Cases []struct {
			ID   string          `json:"id"`
			Args []harness.Value `json:"args"`
		} `json:"cases"`
	}
	var expected struct {
		Results map[string]harness.Outcome `json:"results"`
	}
	load(t, "public_cases.json", &cases)
	load(t, "public_expected.json", &expected)
	if len(cases.Cases) == 0 {
		t.Fatal("public_cases.json has no cases")
	}
	for _, c := range cases.Cases {
		t.Run(c.ID, func(t *testing.T) {
			want, ok := expected.Results[c.ID]
			if !ok {
				t.Fatal("no expected result")
			}
			for i, a := range c.Args {
				t.Logf("arg %d = %s", i, harness.Show(a))
			}
			got, err := harness.Invoke(c.Args)
			if err != nil {
				t.Fatalf("result cannot be represented as a PHP value: %v", err)
			}
			if !sameOutcome(t, got, want) {
				t.Errorf("got  %s\nwant %s", show(got), show(want))
			}
		})
	}
}

func load(t *testing.T, name string, into any) {
	t.Helper()
	data, err := os.ReadFile(name)
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, into); err != nil {
		t.Fatalf("%s: %v", name, err)
	}
}

func sameOutcome(t *testing.T, a, b harness.Outcome) bool {
	t.Helper()
	if a.Return != nil && b.Return != nil {
		ok, err := harness.SameValue(*a.Return, *b.Return)
		if err != nil {
			t.Fatal(err)
		}
		return ok
	}
	if a.Throw != nil && b.Throw != nil {
		ok, err := harness.SameValue(a.Throw.Message, b.Throw.Message)
		if err != nil {
			t.Fatal(err)
		}
		return ok && a.Throw.Class == b.Throw.Class
	}
	return false
}

func show(o harness.Outcome) string {
	if o.Throw != nil {
		return "exception " + o.Throw.Class + ": " + harness.Show(o.Throw.Message)
	}
	return harness.Show(*o.Return)
}

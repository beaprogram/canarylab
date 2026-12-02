package main

import (
	"net/http/httptest"
	"strings"
	"testing"
)

func TestFaultAndMetrics(t *testing.T) {
	svc := &service{release: "candidate", revision: "hash", profile: "broken"}
	errors := 0
	for range 9 {
		recorder := httptest.NewRecorder()
		svc.handle(recorder, httptest.NewRequest("GET", "/", nil))
		if recorder.Code == 500 {
			errors++
		}
		if recorder.Header().Get("X-Release") != "candidate" {
			t.Fatal("release not identified")
		}
	}
	if errors != 3 {
		t.Fatalf("got %d errors", errors)
	}
	recorder := httptest.NewRecorder()
	svc.handle(recorder, httptest.NewRequest("GET", "/metrics", nil))
	if !strings.Contains(recorder.Body.String(), "outcome=\"error\"} 3") {
		t.Fatal(recorder.Body.String())
	}
}

func TestMissingTelemetryStillServes(t *testing.T) {
	svc := &service{profile: "silent"}
	for path, status := range map[string]int{"/": 200, "/metrics": 503, "/health": 200} {
		recorder := httptest.NewRecorder()
		svc.handle(recorder, httptest.NewRequest("GET", path, nil))
		if recorder.Code != status {
			t.Errorf("%s: got %d", path, recorder.Code)
		}
	}
}

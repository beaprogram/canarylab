package main

import (
	"fmt"
	"log"
	"net/http"
	"os"
	"sync"
	"time"
)

var boundaries = []float64{0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0}

type service struct {
	release      string
	revision     string
	profile      string
	mu           sync.Mutex
	requests     int
	attempts     int
	errors       int
	buckets      [7]int
	totalSeconds float64
}

func (s *service) handle(w http.ResponseWriter, r *http.Request) {
	switch r.URL.Path {
	case "/health":
		fmt.Fprintln(w, "ok")
	case "/metrics":
		if s.profile == "silent" {
			http.Error(w, "metrics unavailable", http.StatusServiceUnavailable)
			return
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		w.Header().Set("Content-Type", "text/plain; version=0.0.4")
		fmt.Fprint(w, "# TYPE canary_http_requests_total counter\n")
		fmt.Fprintf(w, "canary_http_requests_total{revision=%q,outcome=\"ok\"} %d\n", s.revision, s.requests-s.errors)
		fmt.Fprintf(w, "canary_http_requests_total{revision=%q,outcome=\"error\"} %d\n", s.revision, s.errors)
		fmt.Fprint(w, "# TYPE canary_request_duration_seconds histogram\n")
		for i, upper := range boundaries {
			fmt.Fprintf(w, "canary_request_duration_seconds_bucket{revision=%q,le=\"%g\"} %d\n", s.revision, upper, s.buckets[i])
		}
		fmt.Fprintf(w, "canary_request_duration_seconds_bucket{revision=%q,le=\"+Inf\"} %d\n", s.revision, s.requests)
		fmt.Fprintf(w, "canary_request_duration_seconds_count{revision=%q} %d\n", s.revision, s.requests)
		fmt.Fprintf(w, "canary_request_duration_seconds_sum{revision=%q} %g\n", s.revision, s.totalSeconds)
	case "/":
		start := time.Now()
		s.mu.Lock()
		s.attempts++
		attempt := s.attempts
		s.mu.Unlock()
		fail := s.profile == "broken" && attempt%3 == 0
		if s.profile == "slow" {
			time.Sleep(330 * time.Millisecond)
		} else {
			time.Sleep(4 * time.Millisecond)
		}
		elapsed := time.Since(start).Seconds()
		s.mu.Lock()
		s.requests++
		if fail {
			s.errors++
		}
		s.totalSeconds += elapsed
		for i, limit := range boundaries {
			if elapsed <= limit {
				s.buckets[i]++
			}
		}
		s.mu.Unlock()
		w.Header().Set("X-Release", s.release)
		if fail {
			http.Error(w, "simulated regression", http.StatusInternalServerError)
			return
		}
		fmt.Fprintf(w, "CanaryLab release %s\n", s.release)
	default:
		http.NotFound(w, r)
	}
}

func main() {
	svc := &service{release: os.Getenv("RELEASE"), revision: os.Getenv("REVISION"), profile: os.Getenv("PROFILE")}
	server := http.Server{Addr: ":8080", Handler: http.HandlerFunc(svc.handle),
		ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 30 * time.Second}
	log.Fatal(server.ListenAndServe())
}

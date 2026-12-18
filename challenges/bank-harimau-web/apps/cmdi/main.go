package main

import (
	"embed"
	"html/template"
	"net/http"
	"os/exec"
	"strings"
)

//go:embed templates/*
var templateFS embed.FS

var blocked = []string{";", "|", "&"}

func main() {
	tmpl := template.Must(template.ParseFS(templateFS, "templates/*.html"))

	http.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		tmpl.ExecuteTemplate(w, "dashboard.html", nil)
	})

	http.HandleFunc("/tools", func(w http.ResponseWriter, r *http.Request) {
		tmpl.ExecuteTemplate(w, "tools.html", nil)
	})

	http.HandleFunc("/api/ping", func(w http.ResponseWriter, r *http.Request) {
		host := r.FormValue("host")
		if host == "" {
			http.Error(w, "Missing host parameter", http.StatusBadRequest)
			return
		}

		for _, ch := range blocked {
			if strings.Contains(host, ch) {
				http.Error(w, "Invalid characters detected in input", http.StatusBadRequest)
				return
			}
		}

		cmd := exec.Command("ping", "-c", "3", host)
		out, _ := cmd.CombinedOutput()
		w.Header().Set("Content-Type", "text/plain")
		w.Write(out)
	})

	http.HandleFunc("/api/lookup", func(w http.ResponseWriter, r *http.Request) {
		domain := r.FormValue("domain")
		if domain == "" {
			http.Error(w, "Missing domain parameter", http.StatusBadRequest)
			return
		}

		for _, ch := range blocked {
			if strings.Contains(domain, ch) {
				http.Error(w, "Invalid characters detected in input", http.StatusBadRequest)
				return
			}
		}

		cmd := exec.Command("sh", "-c", "nslookup "+domain)
		out, _ := cmd.CombinedOutput()
		w.Header().Set("Content-Type", "text/plain")
		w.Write(out)
	})

	http.ListenAndServe(":8080", nil)
}

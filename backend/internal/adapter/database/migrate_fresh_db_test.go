package database

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/golang-migrate/migrate/v4"
	"github.com/jackc/pgx/v5"
)

const backendRoot = "../../.."

// Postgres runs every file of docker-entrypoint-initdb.d in name order on an empty
// volume. With the migrations there, 024 down ran before 024 up and the first start
// failed. The backend applies the migrations itself.
func TestComposeDoesNotRunMigrationsAsInitScripts(t *testing.T) {
	files, err := filepath.Glob(filepath.Join(backendRoot, "..", "docker-compose*.yml"))
	if err != nil || len(files) == 0 {
		t.Fatalf("no compose files found: %v", err)
	}
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		if strings.Contains(string(b), "docker-entrypoint-initdb.d") {
			t.Errorf("%s mounts files into docker-entrypoint-initdb.d", filepath.Base(f))
		}
	}
}

// A first start: every migration applies to an empty TimescaleDB database. Uses the
// server of the CI job and a database of its own; skipped where DATABASE_HOST is not set.
func TestMigrationsApplyToAnEmptyDatabase(t *testing.T) {
	host := os.Getenv("DATABASE_HOST")
	if host == "" {
		t.Skip("DATABASE_HOST not set")
	}
	url := func(db string) string {
		return BuildDatabaseURL(host, os.Getenv("DATABASE_PORT"), os.Getenv("DATABASE_USER"),
			os.Getenv("DATABASE_PASSWORD"), db, "disable")
	}
	ctx := context.Background()
	admin, err := pgx.Connect(ctx, url(os.Getenv("DATABASE_NAME")))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	name := fmt.Sprintf("fresh_%d", time.Now().UnixNano())
	if _, err := admin.Exec(ctx, "CREATE DATABASE "+name+" TEMPLATE template0"); err != nil {
		t.Fatalf("create database: %v", err)
	}
	t.Cleanup(func() {
		if _, err := admin.Exec(ctx, "DROP DATABASE "+name+" WITH (FORCE)"); err != nil {
			t.Errorf("drop database: %v", err)
		}
		_ = admin.Close(ctx)
	})

	t.Chdir(backendRoot)
	// Not RunMigrations: it reports "already exists" as success.
	m, err := migrate.New("file://migrations", url(name))
	if err != nil {
		t.Fatal(err)
	}
	defer m.Close()
	if err := m.Up(); err != nil {
		t.Fatalf("migrations on an empty database: %v", err)
	}
	version, dirty, err := m.Version()
	if err != nil || dirty {
		t.Fatalf("version = %d, dirty = %v, err = %v", version, dirty, err)
	}

	files, _ := filepath.Glob("migrations/*.up.sql")
	var latest uint64
	table := regexp.MustCompile(`(?i)CREATE TABLE IF NOT EXISTS (\w+)`)
	conn, err := pgx.Connect(ctx, url(name))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close(ctx)
	for _, f := range files {
		n, err := strconv.ParseUint(strings.SplitN(filepath.Base(f), "_", 2)[0], 10, 32)
		if err != nil {
			t.Fatal(err)
		}
		latest = max(latest, n)
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for _, match := range table.FindAllStringSubmatch(string(b), -1) {
			var exists bool
			if err := conn.QueryRow(ctx, "SELECT to_regclass($1) IS NOT NULL", match[1]).Scan(&exists); err != nil || !exists {
				t.Errorf("%s: table %s is missing (err %v)", filepath.Base(f), match[1], err)
			}
		}
	}
	if uint64(version) != latest {
		t.Errorf("version = %d, want %d", version, latest)
	}
}

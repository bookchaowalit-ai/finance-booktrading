package http

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

// brokenStore keeps nothing, like Redis when it cannot be reached.
type brokenStore struct{ memorySessionStore }

func (*brokenStore) SetSession(context.Context, string, string, time.Duration) error {
	return errors.New("connection refused")
}

// A token that the store does not hold is refused by every page, so it must not be handed out as a success.
func TestNoSessionIsHandedOutWhenItCannotBeStored(t *testing.T) {
	h, _ := newRegistrationHandler(t, map[string]string{"ENVIRONMENT": "development"})
	h.sessions = &brokenStore{}
	word := uuid.NewString() + "Aa1"
	register := postJSON(t, h.Register, "/api/auth/register", RegisterRequest{Email: "a@example.test", Password: word, Name: "A"})
	login := postJSON(t, h.Login, "/api/auth/login", LoginRequest{Email: "a@example.test", Password: word})
	for name, w := range map[string]string{"register": register.Body.String(), "login": login.Body.String()} {
		if strings.Contains(w, "token") {
			t.Errorf("%s handed out a token: %s", name, w)
		}
	}
	// The browser tells this apart from an offline server by the code.
	if !strings.Contains(register.Body.String(), `"code":"account_created"`) {
		t.Errorf("register does not say the account exists: %s", register.Body)
	}
	if register.Code != http.StatusServiceUnavailable || login.Code != http.StatusServiceUnavailable {
		t.Errorf("got %d and %d, want 503", register.Code, login.Code)
	}
}

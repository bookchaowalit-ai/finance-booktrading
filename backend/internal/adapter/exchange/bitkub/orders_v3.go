package bitkub

// Bitkub API v3 order placement and lookup by client ID.
//
// Endpoints (Bitkub public REST API v3 docs):
//
//	POST /api/v3/market/place-bid     body {sym, amt, rat, typ, client_id}
//	POST /api/v3/market/place-ask     body {sym, amt, rat, typ, client_id}
//	POST /api/v3/market/cancel-order  body {sym, id, sd}
//	GET  /api/v3/market/my-open-orders?sym=
//	GET  /api/v3/market/my-order-history?sym=&lmt=
//	GET  /api/v3/market/order-info?sym=&id=&sd=
//
// Every response is {"error": <code>, "result": ...}; error 0 is success.
// Secure endpoints are signed with HMAC-SHA256 (hex) over
// timestamp + method + path [+ "?" + query] + body, sent in the
// X-BTK-APIKEY / X-BTK-TIMESTAMP / X-BTK-SIGN headers.
//
// Units: `amt` is THB for place-bid and the base asset for place-ask, and
// order-info's `filled` uses the same unit as the order's `amount`.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Errors returned by the v3 order functions. The exchange package maps them
// to its exchange-neutral sentinels.
var (
	// ErrOutcomeUnknown wraps a placement whose result is unknown: transport
	// errors, 5xx answers, unreadable bodies, and Bitkub error 90.
	ErrOutcomeUnknown = errors.New("bitkub: order outcome unknown")
	// ErrNotFound means no order carries the client ID, and no unattributed
	// fill happened since the order was submitted.
	ErrNotFound = errors.New("bitkub: order not found")
	// ErrAmbiguous means an order or fill in the window cannot be attributed
	// to a client ID, so the lookup cannot prove the order does not exist.
	ErrAmbiguous = errors.New("bitkub: order lookup is ambiguous")
)

// Bitkub error code 90: "Server error (please contact support)". The order
// may or may not have been created.
const codeServerError = 90

// One lookup reads up to historyPages pages of historyPageSize rows.
const (
	historyPageSize = 100
	historyPages    = 10
)

// creditRounding is what one fill of a buy can lose when it is credited with 8
// decimals. It counts as fee, so that no unsellable rest is expected.
const creditRounding = 1e-8

// clockSkew widens the lookup window around the submission time.
const clockSkew = 5 * time.Second

// V3Symbol converts "THB_BTC", "BTC_THB", "btc_thb" or "BTCTHB" to the v3
// form "btc_thb".
func V3Symbol(symbol string) string {
	s := strings.ToLower(strings.TrimSpace(symbol))
	if parts := strings.Split(s, "_"); len(parts) == 2 {
		if parts[0] == "thb" && parts[1] != "thb" {
			return parts[1] + "_thb"
		}
		return s
	}
	if strings.HasSuffix(s, "thb") && len(s) > 3 {
		return strings.TrimSuffix(s, "thb") + "_thb"
	}
	return s
}

// flexFloat accepts a JSON number or a numeric string.
type flexFloat float64

func (f *flexFloat) UnmarshalJSON(b []byte) error {
	s := strings.Trim(string(b), `"`)
	if s == "" || s == "null" {
		*f = 0
		return nil
	}
	v, err := strconv.ParseFloat(s, 64)
	if err != nil {
		return err
	}
	*f = flexFloat(v)
	return nil
}

// flexString accepts a JSON string or number (Bitkub ids are either).
type flexString string

func (f *flexString) UnmarshalJSON(b []byte) error {
	*f = flexString(strings.Trim(string(b), `"`))
	return nil
}

// orderRef names an order for OrderInfo.
type orderRef struct{ id, side string }

// knownOrders remembers Bitkub's ID of every order seen here. A filled order can
// leave the open orders before the trade history shows it; by ID its state is
// read directly. Not part of the client, because new keys replace the client.
var knownOrders sync.Map // BaseURL|symbol|client id -> orderRef

// balanceTimeout bounds the balance read before a sell, which must not wait.
const balanceTimeout = 3 * time.Second

// sellStart is what was known just before a sell was sent.
type sellStart struct {
	free float64 // free balance of the coin, negative when it could not be read
	amt  float64 // quantity of the sell
}

// soldFrom remembers the start of a sell until its outcome is known. A sell
// takes its coins at once, so the balance later says whether it went through,
// whatever the history shows. Same key as knownOrders.
var soldFrom sync.Map

// NoteSell reads the free balance before a sell of amt is sent with clientID.
// An error means the sell must not be sent any more.
func (c *Client) NoteSell(ctx context.Context, symbol, clientID string, amt float64) error {
	readCtx, cancel := context.WithTimeout(ctx, balanceTimeout)
	defer cancel()
	free, err := c.AvailableBalance(readCtx, coinOf(symbol))
	if ctx.Err() != nil {
		// %v, not %w: nothing was sent, so this is no unknown outcome.
		return fmt.Errorf("bitkub: order not sent: %v", ctx.Err())
	}
	if err != nil {
		free = -1
	}
	soldFrom.Store(c.orderKey(symbol, clientID), sellStart{free, amt})
	return nil
}

// coinOf is the coin of a symbol in any form V3Symbol reads.
func coinOf(symbol string) string { return strings.TrimSuffix(V3Symbol(symbol), "_thb") }

// historyLag is the longest a fill may stay out of the history. After it the
// balance alone decides, because a stop-loss must not wait for ever.
const historyLag = 10 * time.Minute

// lostSell judges an unknown sell that is in neither list. It returns the sell
// as filled when, after historyLag, just its coins are gone; wait when it cannot
// tell yet. Neither means it never arrived. others is the quantity of the other
// sells since then, open or filled: those coins are not this sell's.
func (c *Client) lostSell(ctx context.Context, symbol, clientID string, since time.Time, others float64) (sold *OrderState, wait bool) {
	v, ok := soldFrom.Load(c.orderKey(symbol, clientID))
	if !ok {
		return nil, false
	}
	start, late := v.(sellStart), time.Since(since) >= historyLag
	if start.free < 0 {
		return nil, !late // nothing to compare with
	}
	now, err := c.AvailableBalance(ctx, coinOf(symbol))
	if err != nil {
		return nil, true
	}
	gone := start.free - now
	if !late {
		return nil, gone > 1e-9
	}
	if math.Abs(gone-others-start.amt) <= start.amt*1e-6+1e-8 {
		return &OrderState{ClientID: clientID, Side: "sell", Status: "FILLED", ExecutedBase: start.amt}, false
	}
	return nil, false // coins that left another way
}

func (c *Client) orderKey(symbol, clientID string) string {
	return c.BaseURL + "|" + V3Symbol(symbol) + "|" + clientID
}

// OrderState is the exchange-neutral state of one Bitkub order.
type OrderState struct {
	ID       string
	ClientID string
	Side     string // "buy" or "sell"
	// Status is FILLED, CANCELED, NEW or PARTIALLY_FILLED.
	Status string
	// ExecutedBase is the filled quantity in the base asset.
	ExecutedBase float64
	// AvgPrice is the average rate of a buy's fills, 0 when not known.
	AvgPrice float64
	// BaseFee is a buy's fee (charged in THB) in the base asset. FeeKnown is
	// false when the fills do not say what was charged.
	BaseFee  float64
	FeeKnown bool
}

type v3Envelope struct {
	Error  int             `json:"error"`
	Result json.RawMessage `json:"result"`
}

// v3Do sends one signed v3 request. query is for GET, body for POST. It
// returns the HTTP status, the raw body and a transport error.
func (c *Client) v3Do(ctx context.Context, method, path string, query url.Values, body any) (int, []byte, error) {
	var (
		payload []byte
		target  = c.BaseURL + path
		sigPath = path
	)
	if len(query) > 0 {
		q := query.Encode()
		target += "?" + q
		sigPath += "?" + q
	}
	if body != nil {
		var err error
		if payload, err = json.Marshal(body); err != nil {
			return 0, nil, err
		}
	}
	ts := strconv.FormatInt(time.Now().UnixMilli(), 10)
	sig := c.generateSignature(ts + method + sigPath + string(payload))

	req, err := http.NewRequestWithContext(ctx, method, target, bytes.NewReader(payload))
	if err != nil {
		return 0, nil, err
	}
	req.Header.Set("Accept", "application/json")
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-BTK-APIKEY", c.APIKey)
	req.Header.Set("X-BTK-TIMESTAMP", ts)
	req.Header.Set("X-BTK-SIGN", sig)

	resp, err := c.client.Do(req)
	if err != nil {
		return 0, nil, err
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(resp.Body)
	return resp.StatusCode, raw, err
}

// v3Get performs a signed read and decodes a successful result into out.
func (c *Client) v3Get(ctx context.Context, path string, query url.Values, out any) error {
	status, raw, err := c.v3Do(ctx, http.MethodGet, path, query, nil)
	if err != nil {
		return fmt.Errorf("bitkub %s: %w", path, err)
	}
	var env v3Envelope
	if status != http.StatusOK || json.Unmarshal(raw, &env) != nil {
		return fmt.Errorf("bitkub %s: HTTP %d: %s", path, status, truncate(raw))
	}
	if env.Error != 0 {
		return fmt.Errorf("bitkub %s: error %d", path, env.Error)
	}
	if err := json.Unmarshal(env.Result, out); err != nil {
		return fmt.Errorf("bitkub %s: parse result: %w", path, err)
	}
	return nil
}

func truncate(b []byte) string {
	const max = 200
	if len(b) > max {
		return string(b[:max]) + "..."
	}
	return string(b)
}

// PlaceOrderV3 submits a bid ("buy") or ask ("sell") tagged with clientID.
// amt is THB for a buy and the base asset for a sell; rate 0 means a market
// order. An error wrapping ErrOutcomeUnknown means the order may exist and
// must be looked up with FindOrderByClientID before anything is re-sent.
func (c *Client) PlaceOrderV3(ctx context.Context, symbol, side string, amt, rate float64, clientID string) (state *OrderState, err error) {
	side = strings.ToLower(side)
	path := "/api/v3/market/place-bid"
	switch side {
	case "buy":
	case "sell":
		path = "/api/v3/market/place-ask"
	default:
		return nil, fmt.Errorf("bitkub: invalid side %q", side)
	}
	if amt <= 0 {
		return nil, fmt.Errorf("bitkub: invalid amount %v", amt)
	}
	typ := "limit"
	if rate <= 0 {
		typ, rate = "market", 0
	}
	body := map[string]any{"sym": V3Symbol(symbol), "amt": amt, "rat": rate, "typ": typ, "client_id": clientID}

	defer func() {
		if !errors.Is(err, ErrOutcomeUnknown) {
			soldFrom.Delete(c.orderKey(symbol, clientID))
		}
	}()

	status, raw, err := c.v3Do(ctx, http.MethodPost, path, nil, body)
	if err != nil {
		return nil, fmt.Errorf("%w: request failed: %w", ErrOutcomeUnknown, err)
	}
	if status >= 500 {
		return nil, fmt.Errorf("%w: HTTP %d: %s", ErrOutcomeUnknown, status, truncate(raw))
	}
	var env v3Envelope
	if status != http.StatusOK {
		return nil, fmt.Errorf("bitkub order rejected: HTTP %d: %s", status, truncate(raw))
	}
	if err := json.Unmarshal(raw, &env); err != nil {
		return nil, fmt.Errorf("%w: unparsable response: %w", ErrOutcomeUnknown, err)
	}
	if env.Error == codeServerError {
		return nil, fmt.Errorf("%w: bitkub error %d", ErrOutcomeUnknown, env.Error)
	}
	if env.Error != 0 {
		return nil, fmt.Errorf("bitkub order rejected: error %d", env.Error)
	}
	var res struct {
		ID flexString `json:"id"`
		CI string     `json:"ci"`
	}
	if err := json.Unmarshal(env.Result, &res); err != nil || res.ID == "" {
		return nil, fmt.Errorf("%w: accepted without a readable order id", ErrOutcomeUnknown)
	}
	if clientID != "" {
		knownOrders.Store(c.orderKey(symbol, clientID), orderRef{string(res.ID), side})
	}
	return &OrderState{ID: string(res.ID), ClientID: clientID, Side: side, Status: "NEW"}, nil
}

// OrderInfo returns the state of one order by id and side.
func (c *Client) OrderInfo(ctx context.Context, symbol, id, side string) (*OrderState, error) {
	q := url.Values{"sym": {V3Symbol(symbol)}, "id": {id}, "sd": {strings.ToLower(side)}}
	var r struct {
		Amount        flexFloat `json:"amount"`
		Rate          flexFloat `json:"rate"`
		Filled        flexFloat `json:"filled"`
		Status        string    `json:"status"`
		PartialFilled bool      `json:"partial_filled"`
		History       []struct {
			Amount flexFloat  `json:"amount"`
			Rate   flexFloat  `json:"rate"`
			Fee    *flexFloat `json:"fee"`
			Credit flexFloat  `json:"credit"`
		} `json:"history"`
	}
	if err := c.v3Get(ctx, "/api/v3/market/order-info", q, &r); err != nil {
		return nil, err
	}
	st := &OrderState{ID: id, Side: strings.ToLower(side)}
	switch strings.ToLower(r.Status) {
	case "filled":
		st.Status = "FILLED"
	case "cancelled", "canceled":
		st.Status = "CANCELED"
	default: // "unfilled"
		st.Status = "NEW"
		if r.PartialFilled || r.Filled > 0 {
			st.Status = "PARTIALLY_FILLED"
		}
	}
	if st.Side == "sell" {
		st.ExecutedBase = float64(r.Filled)
		var value, sold float64
		for _, h := range r.History {
			value += float64(h.Amount * h.Rate)
			sold += float64(h.Amount)
		}
		if sold > 0 {
			st.AvgPrice = value / sold
		}
	} else if r.Rate > 0 {
		// A bid's amount and filled are THB; convert at the limit rate.
		st.ExecutedBase = float64(r.Filled / r.Rate)
	} else {
		// Market bid: convert each fill at its own rate.
		for _, h := range r.History {
			if h.Rate > 0 {
				st.ExecutedBase += float64(h.Amount / h.Rate)
			}
		}
	}
	if st.Side == "buy" {
		// A bid's fills are THB amounts, each at its own rate.
		var quote, base, fee float64
		feeKnown := true
		for _, h := range r.History {
			if h.Rate > 0 {
				quote += float64(h.Amount)
				base += float64(h.Amount / h.Rate)
				fee += creditRounding
				if h.Fee == nil {
					feeKnown = false
				} else if *h.Fee > h.Credit { // fee credits pay their part
					fee += float64((*h.Fee - h.Credit) / h.Rate)
				}
			}
		}
		// Quantity and price must come from the same fills, and only when
		// those cover everything filled (a limit order can fill below its
		// rate, which gives more base than filled/rate).
		if base > 0 && quote >= float64(r.Filled)*(1-1e-6) {
			st.ExecutedBase = base
			st.AvgPrice = quote / base
			st.BaseFee, st.FeeKnown = fee, feeKnown
		}
	}
	return st, nil
}

// CancelOrderV3 cancels an open order by id and side.
func (c *Client) CancelOrderV3(ctx context.Context, symbol, id, side string) error {
	body := map[string]any{"sym": V3Symbol(symbol), "id": id, "sd": strings.ToLower(side)}
	status, raw, err := c.v3Do(ctx, http.MethodPost, "/api/v3/market/cancel-order", nil, body)
	if err != nil {
		return fmt.Errorf("bitkub cancel-order: %w", err)
	}
	var env v3Envelope
	if status != http.StatusOK || json.Unmarshal(raw, &env) != nil {
		return fmt.Errorf("bitkub cancel-order: HTTP %d: %s", status, truncate(raw))
	}
	if env.Error != 0 {
		return fmt.Errorf("bitkub cancel-order: error %d", env.Error)
	}
	return nil
}

// FindOrderByClientID finds the order placed with clientID at or after
// since. It checks open orders first, then the trade history, and reads the
// order state with OrderInfo.
//
// An order in neither list whose Bitkub ID is known is read by that ID; then
// ErrNotFound is never returned. The lists come first, because they name the ID
// to cancel now should Bitkub give the rest of an order another one. Otherwise, as
// Bitkub cannot query by client ID directly, absence is only proved
// indirectly: it returns ErrNotFound when the order is not open and no fill
// on the symbol since `since` is unattributed. When an open order or fill in
// that window carries no client ID, or all history pages are full of rows
// newer than `since`, or an unknown sell may have taken its coins (see
// lostSell), it returns ErrAmbiguous and the caller must keep the
// order pending.
func (c *Client) FindOrderByClientID(ctx context.Context, symbol, clientID string, since time.Time) (*OrderState, error) {
	if clientID == "" {
		return nil, fmt.Errorf("bitkub: empty client id")
	}
	cutoff := since.Add(-clockSkew).UnixMilli()
	sym := url.Values{"sym": {V3Symbol(symbol)}}

	var open []struct {
		ID       flexString `json:"id"`
		Side     string     `json:"side"`
		Amount   flexFloat  `json:"amount"`
		ClientID *string    `json:"client_id"`
		TS       int64      `json:"ts"`
	}
	if err := c.v3Get(ctx, "/api/v3/market/my-open-orders", sym, &open); err != nil {
		return nil, err
	}
	ambiguous, others := false, 0.0
	for _, o := range open {
		if o.ClientID != nil && *o.ClientID == clientID {
			return c.stateWithClientID(ctx, symbol, string(o.ID), o.Side, clientID)
		}
		if o.ClientID == nil && inWindow(o.TS, cutoff) {
			ambiguous = true
		}
		if strings.EqualFold(o.Side, "sell") && inWindow(o.TS, cutoff) {
			others += float64(o.Amount) // a sell's amount is in the coin
		}
	}

	type historyRow struct {
		TxnID    flexString `json:"txn_id"`
		OrderID  flexString `json:"order_id"`
		Side     string     `json:"side"`
		Amount   flexFloat  `json:"amount"`
		ClientID *string    `json:"client_id"`
		TS       int64      `json:"ts"`
	}
	known, seen := knownOrders.Load(c.orderKey(symbol, clientID))
	counted := map[flexString]bool{} // a new trade moves rows on to the next page
	for page := 1; ; page++ {
		hq := url.Values{"sym": sym["sym"], "lmt": {strconv.Itoa(historyPageSize)}}
		if page > 1 {
			hq.Set("p", strconv.Itoa(page))
		}
		var history []historyRow
		if err := c.v3Get(ctx, "/api/v3/market/my-order-history", hq, &history); err != nil {
			return nil, err
		}
		recent := 0
		for _, h := range history {
			if h.ClientID != nil && *h.ClientID == clientID {
				return c.stateWithClientID(ctx, symbol, string(h.OrderID), h.Side, clientID)
			}
			if !inWindow(h.TS, cutoff) {
				continue
			}
			recent++
			if h.ClientID == nil {
				ambiguous = true
			}
			if strings.EqualFold(h.Side, "sell") && (h.TxnID == "" || !counted[h.TxnID]) {
				counted[h.TxnID] = true
				others += float64(h.Amount)
			}
		}
		if recent < historyPageSize {
			break // the rest is older than the order
		}
		if page == historyPages {
			ambiguous = true
			break
		}
	}
	if seen {
		ref := known.(orderRef)
		return c.stateWithClientID(ctx, symbol, ref.id, ref.side, clientID)
	}
	if !ambiguous {
		var sold *OrderState
		if sold, ambiguous = c.lostSell(ctx, symbol, clientID, since, others); sold != nil {
			return sold, nil
		}
	}
	if ambiguous {
		return nil, fmt.Errorf("%w: client id %s", ErrAmbiguous, clientID)
	}
	return nil, ErrNotFound
}

func (c *Client) stateWithClientID(ctx context.Context, symbol, id, side, clientID string) (*OrderState, error) {
	knownOrders.Store(c.orderKey(symbol, clientID), orderRef{id, side})
	st, err := c.OrderInfo(ctx, symbol, id, side)
	if err != nil {
		return nil, err
	}
	st.ClientID = clientID
	return st, nil
}

// inWindow reports whether ts is at or after cutoff (ms). A missing
// timestamp counts as inside the window so it can never hide an order.
func inWindow(ts, cutoff int64) bool {
	return ts == 0 || toMillis(ts) >= cutoff
}

// toMillis accepts a timestamp in seconds or milliseconds.
func toMillis(ts int64) int64 {
	if ts > 0 && ts < 1_000_000_000_000 {
		return ts * 1000
	}
	return ts
}

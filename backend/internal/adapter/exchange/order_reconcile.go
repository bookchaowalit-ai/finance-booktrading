package exchange

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"sync"
	"sync/atomic"
	"time"
)

// Order outcome errors. An order submission can end in three ways: accepted
// (a response was parsed), definitively rejected (the exchange answered with
// a client error), or unknown (the request may have reached the matching
// engine but no usable answer came back). Unknown must never be retried
// blindly: the caller has to look the order up by its client order ID first.
var (
	// ErrOrderStateUnknown wraps submissions whose outcome is not known:
	// transport errors and timeouts, 5xx answers, unreadable bodies.
	ErrOrderStateUnknown = errors.New("order state unknown")
	// ErrOrderNotFound is returned by a lookup when the exchange has no order
	// with that client order ID.
	ErrOrderNotFound = errors.New("order not found")
	// ErrReconcileUnsupported is returned when the current exchange cannot
	// look an order up by client order ID.
	ErrReconcileUnsupported = errors.New("order lookup by client order ID not supported")
)

// Binance "Order does not exist." error code.
const binanceCodeOrderNotFound = -2013

// clientOrderIDPattern is Binance's accepted newClientOrderId format.
var clientOrderIDPattern = regexp.MustCompile(`^[.A-Z:/a-z0-9_-]{1,36}$`)

// ValidClientOrderID reports whether id can be sent as a client order ID.
func ValidClientOrderID(id string) bool {
	return clientOrderIDPattern.MatchString(id)
}

// IsOrderStateUnknown reports whether err means the order may or may not
// have been accepted. Transport failures count as unknown because the
// request can fail after the exchange received it.
func IsOrderStateUnknown(err error) bool {
	if err == nil {
		return false
	}
	if errors.Is(err, ErrOrderStateUnknown) || errors.Is(err, context.DeadlineExceeded) {
		return true
	}
	var netErr net.Error
	if errors.As(err, &netErr) {
		return true
	}
	var urlErr *url.Error
	return errors.As(err, &urlErr)
}

// OrderReport is the exchange-neutral state of one order.
type OrderReport struct {
	ClientOrderID string
	OrderID       int64
	// Status is the exchange status: NEW, PARTIALLY_FILLED, FILLED,
	// CANCELED, EXPIRED, REJECTED, ...
	Status      string
	ExecutedQty float64
	// AvgPrice is the average price of the executed quantity, 0 when the
	// exchange did not say.
	AvgPrice float64
	// BaseFee is how much of the executed quantity of a final buy the exchange
	// kept as its fee; ExecutedQty - BaseFee reached the account.
	BaseFee float64
}

func reportFromOrder(o *Order) *OrderReport {
	qty, _ := strconv.ParseFloat(o.ExecutedQty, 64)
	return &OrderReport{ClientOrderID: o.ClientOrderID, OrderID: o.OrderID, Status: o.Status, ExecutedQty: qty, AvgPrice: avgFillPrice(o.cumQuote(), qty)}
}

// cumQuote is the cumulative quote quantity, whichever way the exchange spells it.
func (o *Order) cumQuote() string {
	if o.CumQuote != "" {
		return o.CumQuote
	}
	return o.CumQuoteTH
}

// exchangeOrderIDs remembers the exchange's own order ID of every order seen
// here. A cancel can give the order another client order ID, after which a
// lookup by the original one finds nothing and a partial fill would be lost.
// It is not part of an adapter, because new API keys replace the adapter.
// Entries are dropped after 90 days: the last buy of a position is looked up
// again when the exchange keys change.
var (
	exchangeOrderIDs   sync.Map // baseURL|symbol|client order ID -> knownOrderID
	exchangeOrderCount atomic.Int64
)

type knownOrderID struct {
	id   int64
	seen time.Time
}

const orderIDMaxAge = 90 * 24 * time.Hour

func dropOldOrderIDs(now time.Time) {
	exchangeOrderIDs.Range(func(key, value any) bool {
		if now.Sub(value.(knownOrderID).seen) > orderIDMaxAge {
			exchangeOrderIDs.Delete(key)
		}
		return true
	})
}

func orderIDKey(baseURL, symbol, clientOrderID string) string {
	return baseURL + "|" + symbol + "|" + clientOrderID
}

func rememberOrderID(baseURL, symbol, clientOrderID string, order *Order) {
	if order != nil && order.OrderID > 0 && clientOrderID != "" {
		exchangeOrderIDs.Store(orderIDKey(baseURL, symbol, clientOrderID), knownOrderID{order.OrderID, time.Now()})
		if exchangeOrderCount.Add(1)%256 == 0 {
			dropOldOrderIDs(time.Now())
		}
	}
}

// orderQuery names one order in a query: by the exchange's order ID when it is
// known, else by client order ID.
func orderQuery(baseURL, symbol, clientOrderID string) string {
	if id, ok := exchangeOrderIDs.Load(orderIDKey(baseURL, symbol, clientOrderID)); ok {
		return fmt.Sprintf("symbol=%s&orderId=%d", symbol, id.(knownOrderID).id)
	}
	return fmt.Sprintf("symbol=%s&origClientOrderId=%s", symbol, clientOrderID)
}

// avgFillPrice is Binance's cumulative quote quantity over the executed one.
func avgFillPrice(cumQuote string, executed float64) float64 {
	quote, _ := strconv.ParseFloat(cumQuote, 64)
	if quote <= 0 || executed <= 0 {
		return 0
	}
	return quote / executed
}

// outcomeUnknownCodes are Binance's errors after which the order may exist,
// whatever the HTTP status: -1000 unknown error, -1001 disconnected, -1006
// unexpected response, -1007 timeout.
var outcomeUnknownCodes = map[int]bool{-1000: true, -1001: true, -1006: true, -1007: true}

// classifyOrderResponse turns a Binance-style order submission response into
// an order or a classified error.
func classifyOrderResponse(resp *http.Response, doErr error) (*Order, error) {
	if doErr != nil {
		return nil, fmt.Errorf("%w: request failed: %w", ErrOrderStateUnknown, doErr)
	}
	defer resp.Body.Close()

	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("%w: failed to read response: %w", ErrOrderStateUnknown, err)
	}
	// Binance: 5xx means the request was sent but the execution status is
	// unknown; it could have succeeded.
	if resp.StatusCode >= 500 {
		return nil, fmt.Errorf("%w: HTTP %d: %s", ErrOrderStateUnknown, resp.StatusCode, string(body))
	}
	var apiErr struct {
		Code int    `json:"code"`
		Msg  string `json:"msg"`
	}
	parsed := json.Unmarshal(body, &apiErr) == nil
	if parsed && outcomeUnknownCodes[apiErr.Code] {
		return nil, fmt.Errorf("%w: code %d: %s", ErrOrderStateUnknown, apiErr.Code, apiErr.Msg)
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("order rejected: HTTP %d: %s", resp.StatusCode, string(body))
	}
	if parsed && apiErr.Code != 0 {
		return nil, fmt.Errorf("order rejected (code %d): %s", apiErr.Code, apiErr.Msg)
	}
	var order Order
	if err := json.Unmarshal(body, &order); err != nil {
		// HTTP 200 with an unparsable body: the order was most likely accepted.
		return nil, fmt.Errorf("%w: failed to parse order response: %w", ErrOrderStateUnknown, err)
	}
	return &order, nil
}

// classifyLookupResponse turns a Binance-style order query response into an
// order, ErrOrderNotFound, or a plain error.
func classifyLookupResponse(resp *http.Response, doErr error) (*Order, error) {
	if doErr != nil {
		return nil, fmt.Errorf("order lookup failed: %w", doErr)
	}
	defer resp.Body.Close()

	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("failed to read order lookup response: %w", err)
	}
	var apiErr struct {
		Code int    `json:"code"`
		Msg  string `json:"msg"`
	}
	if resp.StatusCode != http.StatusOK {
		if json.Unmarshal(body, &apiErr) == nil && apiErr.Code == binanceCodeOrderNotFound {
			return nil, ErrOrderNotFound
		}
		return nil, fmt.Errorf("order lookup returned HTTP %d: %s", resp.StatusCode, string(body))
	}
	var order Order
	if err := json.Unmarshal(body, &order); err != nil {
		return nil, fmt.Errorf("failed to parse order lookup response: %w", err)
	}
	if order.Status == "" {
		return nil, errors.New("order lookup returned no order") // proves nothing
	}
	return &order, nil
}

// Binance "Unknown order sent." error code, returned by a cancel of an order
// that is not open (already final or never placed).
const binanceCodeUnknownOrder = -2011

// signedGet builds a signed GET request for a Binance-style endpoint.
func signedGet(ctx context.Context, baseURL, path, apiKey, query string, sign func(string) string) (*http.Request, error) {
	return signedRequest(ctx, http.MethodGet, baseURL, path, apiKey, query, sign)
}

// signedRequest builds a signed request for a Binance-style endpoint, with
// every parameter in the query string.
func signedRequest(ctx context.Context, method, baseURL, path, apiKey, query string, sign func(string) string) (*http.Request, error) {
	query += "&timestamp=" + strconv.FormatInt(time.Now().UnixMilli(), 10)
	reqURL := fmt.Sprintf("%s%s?%s&signature=%s", baseURL, path, query, sign(query))
	req, err := http.NewRequestWithContext(ctx, method, reqURL, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("X-MBX-APIKEY", apiKey)
	req.Header.Set("Accept", "application/json")
	return req, nil
}

// cancelByClientID cancels a Binance-style order by client order ID. It
// returns ErrOrderNotFound when the order is not open any more (already
// final, or never placed); the caller learns the final state by lookup. extra
// is appended to the query.
func cancelByClientID(ctx context.Context, client *http.Client, baseURL, path, apiKey, symbol, clientOrderID, extra string, sign func(string) string) error {
	if !ValidClientOrderID(clientOrderID) {
		return fmt.Errorf("invalid client order ID %q", clientOrderID)
	}
	req, err := signedRequest(ctx, http.MethodDelete, baseURL, path, apiKey,
		orderQuery(baseURL, symbol, clientOrderID)+extra, sign)
	if err != nil {
		return fmt.Errorf("failed to create request: %w", err)
	}
	resp, err := client.Do(req)
	if err != nil {
		return fmt.Errorf("cancel failed: %w", err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return fmt.Errorf("failed to read cancel response: %w", err)
	}
	if resp.StatusCode == http.StatusOK {
		var cancelled Order
		if json.Unmarshal(body, &cancelled) == nil {
			rememberOrderID(baseURL, symbol, clientOrderID, &cancelled)
		}
		return nil
	}
	var apiErr struct {
		Code int `json:"code"`
	}
	if json.Unmarshal(body, &apiErr) == nil && (apiErr.Code == binanceCodeUnknownOrder || apiErr.Code == binanceCodeOrderNotFound) {
		return ErrOrderNotFound
	}
	return fmt.Errorf("cancel returned HTTP %d: %s", resp.StatusCode, string(body))
}

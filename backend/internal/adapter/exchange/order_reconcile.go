package exchange

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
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

// Binance "Order was canceled or expired with no executed qty over 90 days ago
// and has been archived." error code.
const binanceCodeOrderArchived = -2026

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
	exchangeOrderIDs   sync.Map // symbol|client order ID -> knownOrderID
	exchangeOrderCount atomic.Int64
)

type knownOrderID struct {
	id      int64
	baseURL string // the exchange or network that gave the ID
	seen    time.Time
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

// sentOrders is what was asked for with each client order ID, to know an order
// again that lost it: symbol|client order ID -> sentOrder.
var sentOrders sync.Map

type sentOrder struct {
	side     string
	quantity float64
	seen     time.Time
}

// NoteSent remembers an order that is about to be sent, or was by an earlier process.
func NoteSent(symbol, clientOrderID, side string, quantity float64) {
	sentOrders.Store(orderIDKey(symbol, clientOrderID), sentOrder{side, quantity, time.Now()})
	sentOrders.Range(func(key, value any) bool {
		if time.Since(value.(sentOrder).seen) > orderIDMaxAge {
			sentOrders.Delete(key)
		}
		return true
	})
}

// ErrMayBeRenamed is returned for an order that is not found while a cancelled
// one of the same side, size and time is: only the user can tell them apart.
var ErrMayBeRenamed = errors.New("the order is not found by its ID, but a cancelled order looks like it; check on the exchange what it filled")

// renamedWindow is how far the exchange's time of an order may be from ours.
const renamedWindow = time.Minute

// mayBe reports whether a cancelled order without a bot's name can be the one
// that was sent at since: Binance TH gives a cancelled order another ID.
func (sent sentOrder) mayBe(order *Order, since time.Time) bool {
	if order.Status != "CANCELED" || order.Side != sent.side || strings.HasPrefix(order.ClientOrderID, "grid-") || strings.HasPrefix(order.ClientOrderID, "sig-") {
		return false
	}
	quantity, err := strconv.ParseFloat(order.OrigQty, 64)
	return err == nil && math.Abs(quantity-sent.quantity) <= sent.quantity*1e-6 && time.UnixMilli(order.Time).Sub(since).Abs() <= renamedWindow
}

// finalOrders is what a cancel answered: symbol|client order ID -> finalOrder.
// A lookup that fails falls back on it, so that a stop does not have to wait.
var finalOrders sync.Map

type finalOrder struct {
	order Order
	seen  time.Time
}

func noteFinal(symbol, clientOrderID string, order Order) {
	finalOrders.Store(orderIDKey(symbol, clientOrderID), finalOrder{order, time.Now()})
	finalOrders.Range(func(key, value any) bool {
		if time.Since(value.(finalOrder).seen) > 24*time.Hour {
			finalOrders.Delete(key)
		}
		return true
	})
}

func orderIDKey(symbol, clientOrderID string) string { return symbol + "|" + clientOrderID }

// OrderRef is what is known of the exchange's own ID of an order, "" when
// nothing is. Stored and given to RestoreOrderRef, it lets a later process find
// the order after a cancel gave it another client order ID.
func OrderRef(symbol, clientOrderID string) string {
	known, ok := exchangeOrderIDs.Load(orderIDKey(symbol, clientOrderID))
	if !ok {
		return ""
	}
	return strconv.FormatInt(known.(knownOrderID).id, 10) + "@" + known.(knownOrderID).baseURL
}

// nameOrder gives an order back the client order ID it was placed with, when
// that is known: Binance TH gives a cancelled one another, and the strategy
// tells the bots' orders by it.
func nameOrder(baseURL, symbol string, order *Order) {
	if order == nil {
		return
	}
	exchangeOrderIDs.Range(func(key, value any) bool {
		clientOrderID, ok := strings.CutPrefix(key.(string), symbol+"|")
		if known := value.(knownOrderID); !ok || known.id != order.OrderID || known.baseURL != baseURL {
			return true
		}
		order.ClientOrderID = clientOrderID
		return false
	})
}

// RestoreOrderRef takes back what OrderRef returned.
func RestoreOrderRef(symbol, clientOrderID, ref string) {
	number, baseURL, ok := strings.Cut(ref, "@")
	if id, err := strconv.ParseInt(number, 10, 64); ok && err == nil {
		rememberOrderID(baseURL, symbol, clientOrderID, &Order{OrderID: id})
	}
}

func rememberOrderID(baseURL, symbol, clientOrderID string, order *Order) {
	if order != nil && order.OrderID > 0 && clientOrderID != "" {
		exchangeOrderIDs.Store(orderIDKey(symbol, clientOrderID), knownOrderID{order.OrderID, baseURL, time.Now()})
		if exchangeOrderCount.Add(1)%256 == 0 {
			dropOldOrderIDs(time.Now())
		}
	}
}

// orderQuery names one order in a query: by the exchange's order ID when it is
// known, else by client order ID.
func orderQuery(baseURL, symbol, clientOrderID string) string {
	if id, ok := exchangeOrderIDs.Load(orderIDKey(symbol, clientOrderID)); ok && id.(knownOrderID).baseURL == baseURL {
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

// neverConnected reports whether a request failed before there was a connection
// to send it over.
func neverConnected(err error) bool {
	var op *net.OpError
	return errors.As(err, &op) && op.Op == "dial"
}

// classifyOrderResponse turns a Binance-style order submission response into
// an order or a classified error.
func classifyOrderResponse(resp *http.Response, doErr error) (*Order, error) {
	if neverConnected(doErr) {
		// %v, not %w: a timeout here must not read as an unknown outcome.
		return nil, fmt.Errorf("order not sent, no connection to the exchange: %v", doErr)
	}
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
	if order.OrderID <= 0 && order.Status == "" {
		return nil, fmt.Errorf("%w: the answer names no order", ErrOrderStateUnknown)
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
		if apiErr.Code == binanceCodeOrderArchived {
			return &Order{Status: "CANCELED", ExecutedQty: "0"}, nil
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

// historyPage is the largest page of the order history, historyPages how many
// are searched before the search is given up.
const (
	historyPage  = 1000
	historyPages = 10
)

// findInHistory searches the account's orders of a symbol since shortly before
// an order was sent. The lookup by client order ID found nothing; only when the
// history lacks the order too, ErrOrderNotFound says that it never arrived.
// A cancelled order that looks like it is neither: it may be this one under
// another ID, or one the owner placed. That is ErrMayBeRenamed.
func findInHistory(ctx context.Context, client *http.Client, baseURL, path, apiKey, symbol, clientOrderID string, since time.Time, sign func(string) string) (*Order, error) {
	if since.IsZero() {
		return nil, ErrOrderNotFound
	}
	sent, _ := sentOrders.Load(orderIDKey(symbol, clientOrderID))
	renamed := false
	from := fmt.Sprintf("startTime=%d", since.Add(-5*time.Minute).UnixMilli())
	for page := 0; page < historyPages; page++ {
		req, err := signedGet(ctx, baseURL, path, apiKey, fmt.Sprintf("symbol=%s&%s&limit=%d", symbol, from, historyPage), sign)
		if err != nil {
			return nil, fmt.Errorf("failed to create request: %w", err)
		}
		resp, err := client.Do(req)
		if err != nil {
			return nil, fmt.Errorf("order history failed: %w", err)
		}
		body, err := io.ReadAll(resp.Body)
		resp.Body.Close()
		if err != nil {
			return nil, fmt.Errorf("failed to read order history: %w", err)
		}
		var orders []Order
		if resp.StatusCode != http.StatusOK || json.Unmarshal(body, &orders) != nil || orders == nil {
			return nil, fmt.Errorf("order history returned HTTP %d: %.200s", resp.StatusCode, string(body))
		}
		last := int64(0)
		for i := range orders {
			if orders[i].ClientOrderID == clientOrderID && orders[i].Status != "" {
				rememberOrderID(baseURL, symbol, clientOrderID, &orders[i])
				return &orders[i], nil
			}
			if sent, ok := sent.(sentOrder); ok && sent.mayBe(&orders[i], since) {
				renamed = true
			}
			last = max(last, orders[i].OrderID)
		}
		if len(orders) < historyPage {
			if renamed {
				return nil, ErrMayBeRenamed
			}
			return nil, ErrOrderNotFound
		}
		from = fmt.Sprintf("orderId=%d", last+1)
	}
	return nil, errors.New("order history too long to search") // proves nothing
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
			if cancelled.Status == "CANCELED" && cancelled.ExecutedQty != "" {
				noteFinal(symbol, clientOrderID, cancelled)
			}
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

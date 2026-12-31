package exchange

import (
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

	"trading-bot-system/backend/internal/logger"
)

// AssumedFeeRate is the part of a buy taken as fee when the exchange does not
// say what it charged. It is the highest standard rate of the supported
// exchanges: assuming too much leaves a little unsold, assuming too little
// would sell coins the bot did not buy.
const AssumedFeeRate = 0.0025

// orderFill is one trade of an order, in the order response or the trade list.
type orderFill struct {
	OrderID         int64       `json:"orderId"`
	Qty             json.Number `json:"qty"`
	Commission      json.Number `json:"commission"`
	CommissionAsset string      `json:"commissionAsset"`
}

// buyFee returns how much of the bought coin the exchange kept as fee for a
// buy that is final: from the fills in the order response, else from the trade
// list, else AssumedFeeRate. It is 0 for a sell and for an open order.
func buyFee(symbol string, order *Order, trades func(orderID int64) ([]byte, error)) float64 {
	executed, _ := strconv.ParseFloat(order.ExecutedQty, 64)
	if executed <= 0 || strings.EqualFold(order.Side, "SELL") {
		return 0
	}
	switch order.Status {
	case "NEW", "PARTIALLY_FILLED", "PENDING_CANCEL":
		return 0
	}
	if fee, ok := feeOfFills(order.Fills, symbol, order.OrderID, executed); ok {
		return fee
	}
	raw, err := trades(order.OrderID)
	if err == nil {
		if fee, ok := feeOfFills(raw, symbol, order.OrderID, executed); ok {
			return fee
		}
		err = fmt.Errorf("the trade list does not cover the order")
	}
	logger.Warn("Fee of a buy not known, assuming the standard rate", "symbol", symbol, "orderId", order.OrderID, "error", err)
	return executed * AssumedFeeRate
}

// feeOfFills adds up the fees taken in the bought coin. ok is false when the
// fills do not account for the executed quantity.
func feeOfFills(raw []byte, symbol string, orderID int64, executed float64) (fee float64, ok bool) {
	var fills []orderFill
	if len(raw) == 0 || json.Unmarshal(raw, &fills) != nil {
		return 0, false
	}
	total := 0.0
	for _, f := range fills {
		if f.OrderID != 0 && f.OrderID != orderID {
			continue
		}
		qty, qtyErr := f.Qty.Float64()
		commission, feeErr := f.Commission.Float64()
		if qtyErr != nil || feeErr != nil || f.CommissionAsset == "" {
			return 0, false
		}
		total += qty
		if strings.HasPrefix(symbol, f.CommissionAsset) {
			fee += commission
		}
	}
	return fee, math.Abs(total-executed) <= executed*1e-9
}

// orderTrades reads the trades of one order from a Binance-style trade list.
func orderTrades(ctx context.Context, client *http.Client, baseURL, path, apiKey, symbol string, orderID int64, sign func(string) string) ([]byte, error) {
	req, err := signedGet(ctx, baseURL, path, apiKey, fmt.Sprintf("symbol=%s&orderId=%d", symbol, orderID), sign)
	if err != nil {
		return nil, err
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, withoutURL(err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("trade list returned HTTP %d", resp.StatusCode)
	}
	return body, nil
}

// withoutURL drops the request URL, which carries a signature, from a
// transport error that is going to be logged.
func withoutURL(err error) error {
	var urlErr *url.Error
	if errors.As(err, &urlErr) {
		return urlErr.Err
	}
	return err
}

// apiRoot is /api/v1 for Binance TH and /api/v3 for Global.
func (b *BinanceOrderExecutor) apiRoot() string {
	return strings.TrimSuffix(b.orderEndpoint(), "/order")
}

func (b *BinanceOrderExecutor) buyFee(ctx context.Context, symbol string, order *Order) float64 {
	path := "/api/v3/myTrades"
	if b.apiRoot() == "/api/v1" {
		path = "/api/v1/userTrades"
	}
	return buyFee(symbol, order, func(orderID int64) ([]byte, error) {
		return orderTrades(ctx, b.httpClient, b.baseURL, path, b.apiKey, symbol, orderID, b.generateSignature)
	})
}

func (b *BinanceTHAdapter) buyFee(ctx context.Context, symbol string, order *Order) float64 {
	return buyFee(symbol, order, func(orderID int64) ([]byte, error) {
		return orderTrades(ctx, b.httpClient, b.baseURL, "/api/v1/userTrades", b.apiKey, symbol, orderID, b.generateSignature)
	})
}

// Package ledger holds the types that the settlement operations share.
package ledger

import (
	"context"
	"io"
	"time"
)

// Ledger is the store the settlement operations read and write.
type Ledger struct{ store Store }

// Store is the persistence the ledger runs on.
type Store interface {
	BalanceAt(ctx context.Context, accountID string, at time.Time) (int64, error)
	JournalBalanceAt(ctx context.Context, accountID string, at time.Time) (int64, error)
	Apply(ctx context.Context, record AuditRecord, balanceMinorUnits int64, key string) (int64, error)
	WriteStatement(ctx context.Context, w io.Writer, accountID string, at time.Time) error
}

// AuditRecord is what every adjustment leaves behind.
type AuditRecord struct {
	Account                   string
	Operation                 string
	RequestedAt               time.Time
	PreviousBalanceMinorUnits int64
	AdjustmentMinorUnits      int64
	Source                    string
	Sequence                  int
}

// JournalEntry is one posted line of an account's journal.
type JournalEntry struct {
	ID               string
	AmountMinorUnits int64
	Memo             string
	PostedAt         time.Time
}

// Limits are an account's optional spending limits.
type Limits struct{ DailyMinorUnits int64 }

// Account is a ledger account.
type Account struct {
	ID     string
	Limits *Limits
}

func (l *Ledger) BalanceAt(ctx context.Context, accountID string, at time.Time) (int64, error) {
	return l.store.BalanceAt(ctx, accountID, at)
}

func (l *Ledger) JournalBalanceAt(ctx context.Context, accountID string, at time.Time) (int64, error) {
	return l.store.JournalBalanceAt(ctx, accountID, at)
}

func (l *Ledger) ApplyAdjustment(ctx context.Context, record AuditRecord, balanceMinorUnits int64, key string) (int64, error) {
	return l.store.Apply(ctx, record, balanceMinorUnits, key)
}

func (l *Ledger) WriteStatement(ctx context.Context, w io.Writer, accountID string, at time.Time) error {
	return l.store.WriteStatement(ctx, w, accountID, at)
}

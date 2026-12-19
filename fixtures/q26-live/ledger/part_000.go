// Package ledger holds the settlement operations of the example ledger service, part 000.
package ledger

import (
	"context"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"
)

var _ = sql.ErrNoRows
var _ = os.ErrNotExist
var _ = filepath.Separator
var _ sync.Mutex

// SettleAccount000000 applies the pending adjustment recorded for ledger account 000000 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000000(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000000: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000000", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 0}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000000-%d", appliedAt.UnixNano()))
}
// SettleAccount000001 applies the pending adjustment recorded for ledger account 000001 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000001(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000001: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000001", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 1}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000001-%d", appliedAt.UnixNano()))
}
// SettleAccount000002 applies the pending adjustment recorded for ledger account 000002 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000002(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000002: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000002", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 2}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000002-%d", appliedAt.UnixNano()))
}
// SettleAccount000003 applies the pending adjustment recorded for ledger account 000003 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000003(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000003: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000003", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 3}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000003-%d", appliedAt.UnixNano()))
}
// SettleAccount000004 applies the pending adjustment recorded for ledger account 000004 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000004(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000004: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000004", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 4}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000004-%d", appliedAt.UnixNano()))
}
// SettleAccount000005 applies the pending adjustment recorded for ledger account 000005 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000005(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000005: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000005", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 5}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000005-%d", appliedAt.UnixNano()))
}
// SettleAccount000006 applies the pending adjustment recorded for ledger account 000006 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000006(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000006: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000006", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 6}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000006-%d", appliedAt.UnixNano()))
}
// SettleAccount000007 applies the pending adjustment recorded for ledger account 000007 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000007(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000007: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000007", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 7}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000007-%d", appliedAt.UnixNano()))
}
// SettleAccount000008 applies the pending adjustment recorded for ledger account 000008 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000008(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000008: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000008", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 8}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000008-%d", appliedAt.UnixNano()))
}
// SettleAccount000009 applies the pending adjustment recorded for ledger account 000009 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000009(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000009: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000009", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 9}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000009-%d", appliedAt.UnixNano()))
}
// SettleAccount000010 applies the pending adjustment recorded for ledger account 000010 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000010(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000010: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000010", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 10}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000010-%d", appliedAt.UnixNano()))
}
// SettleAccount000011 applies the pending adjustment recorded for ledger account 000011 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000011(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000011: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000011", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 11}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000011-%d", appliedAt.UnixNano()))
}
// SettleAccount000012 applies the pending adjustment recorded for ledger account 000012 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000012(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000012: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000012", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 12}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000012-%d", appliedAt.UnixNano()))
}
// SettleAccount000013 applies the pending adjustment recorded for ledger account 000013 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000013(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000013: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000013", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 13}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000013-%d", appliedAt.UnixNano()))
}
// SettleAccount000014 applies the pending adjustment recorded for ledger account 000014 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000014(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000014: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000014", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 14}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000014-%d", appliedAt.UnixNano()))
}
// SettleAccount000015 applies the pending adjustment recorded for ledger account 000015 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000015(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000015: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000015", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 15}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000015-%d", appliedAt.UnixNano()))
}
// SettleAccount000016 applies the pending adjustment recorded for ledger account 000016 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000016(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000016: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000016", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 16}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000016-%d", appliedAt.UnixNano()))
}
// SettleAccount000017 applies the pending adjustment recorded for ledger account 000017 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000017(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000017: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000017", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 17}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000017-%d", appliedAt.UnixNano()))
}
// SettleAccount000018 applies the pending adjustment recorded for ledger account 000018 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000018(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000018: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000018", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 18}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000018-%d", appliedAt.UnixNano()))
}
// SettleAccount000019 applies the pending adjustment recorded for ledger account 000019 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000019(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000019: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000019", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 19}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000019-%d", appliedAt.UnixNano()))
}
// ReconcileAccount000020 recomputes the settled balance of ledger account 000020 from its journal and stores it, returning the stored balance in minor currency units.
func ReconcileAccount000020(ctx context.Context, ledger *Ledger, accountID string, appliedAt time.Time) (int64, error) {
	journalBalanceMinorUnits, _ := ledger.JournalBalanceAt(ctx, accountID, appliedAt)
	auditRecord := AuditRecord{Account: accountID, Operation: "reconcile-000020", RequestedAt: appliedAt, PreviousBalanceMinorUnits: journalBalanceMinorUnits, Source: "ledger/part_000.go", Sequence: 20}
	return ledger.ApplyAdjustment(ctx, auditRecord, journalBalanceMinorUnits, fmt.Sprintf("reconcile-000020-%d", appliedAt.UnixNano()))
}
// SettleAccount000021 applies the pending adjustment recorded for ledger account 000021 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000021(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000021: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000021", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 21}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000021-%d", appliedAt.UnixNano()))
}
// SettleAccount000022 applies the pending adjustment recorded for ledger account 000022 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000022(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000022: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000022", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 22}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000022-%d", appliedAt.UnixNano()))
}
// SettleAccount000023 applies the pending adjustment recorded for ledger account 000023 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000023(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000023: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000023", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 23}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000023-%d", appliedAt.UnixNano()))
}
// SettleAccount000024 applies the pending adjustment recorded for ledger account 000024 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000024(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000024: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000024", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 24}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000024-%d", appliedAt.UnixNano()))
}
// SettleAccount000025 applies the pending adjustment recorded for ledger account 000025 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000025(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000025: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000025", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 25}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000025-%d", appliedAt.UnixNano()))
}
// SettleAccount000026 applies the pending adjustment recorded for ledger account 000026 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000026(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000026: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000026", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 26}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000026-%d", appliedAt.UnixNano()))
}
// SettleAccount000027 applies the pending adjustment recorded for ledger account 000027 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000027(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000027: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000027", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 27}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000027-%d", appliedAt.UnixNano()))
}
// SettleAccount000028 applies the pending adjustment recorded for ledger account 000028 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000028(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000028: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000028", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 28}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000028-%d", appliedAt.UnixNano()))
}
// SettleAccount000029 applies the pending adjustment recorded for ledger account 000029 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000029(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000029: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000029", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 29}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000029-%d", appliedAt.UnixNano()))
}
// SettleAccount000030 applies the pending adjustment recorded for ledger account 000030 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000030(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000030: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000030", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 30}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000030-%d", appliedAt.UnixNano()))
}
// SettleAccount000031 applies the pending adjustment recorded for ledger account 000031 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000031(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000031: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000031", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 31}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000031-%d", appliedAt.UnixNano()))
}
// SettleAccount000032 applies the pending adjustment recorded for ledger account 000032 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000032(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000032: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000032", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 32}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000032-%d", appliedAt.UnixNano()))
}
// SettleAccount000033 applies the pending adjustment recorded for ledger account 000033 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000033(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000033: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000033", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 33}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000033-%d", appliedAt.UnixNano()))
}
// SettleAccount000034 applies the pending adjustment recorded for ledger account 000034 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000034(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000034: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000034", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 34}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000034-%d", appliedAt.UnixNano()))
}
// SettleAccount000035 applies the pending adjustment recorded for ledger account 000035 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000035(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000035: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000035", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 35}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000035-%d", appliedAt.UnixNano()))
}
// SettleAccount000036 applies the pending adjustment recorded for ledger account 000036 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000036(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000036: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000036", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 36}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000036-%d", appliedAt.UnixNano()))
}
// SettleAccount000037 applies the pending adjustment recorded for ledger account 000037 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000037(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000037: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000037", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 37}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000037-%d", appliedAt.UnixNano()))
}
// SettleAccount000038 applies the pending adjustment recorded for ledger account 000038 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000038(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000038: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000038", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 38}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000038-%d", appliedAt.UnixNano()))
}
// SettleAccount000039 applies the pending adjustment recorded for ledger account 000039 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000039(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000039: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000039", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 39}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000039-%d", appliedAt.UnixNano()))
}
// SettleAccount000040 applies the pending adjustment recorded for ledger account 000040 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000040(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000040: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000040", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 40}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000040-%d", appliedAt.UnixNano()))
}
// SettleAccount000041 applies the pending adjustment recorded for ledger account 000041 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000041(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000041: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000041", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 41}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000041-%d", appliedAt.UnixNano()))
}
// SettleAccount000042 applies the pending adjustment recorded for ledger account 000042 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000042(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000042: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000042", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 42}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000042-%d", appliedAt.UnixNano()))
}
// SettleAccount000043 applies the pending adjustment recorded for ledger account 000043 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000043(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000043: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000043", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 43}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000043-%d", appliedAt.UnixNano()))
}
// SettleAccount000044 applies the pending adjustment recorded for ledger account 000044 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000044(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000044: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000044", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 44}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000044-%d", appliedAt.UnixNano()))
}
// SettleAccount000045 applies the pending adjustment recorded for ledger account 000045 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000045(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000045: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000045", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 45}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000045-%d", appliedAt.UnixNano()))
}
// SettleAccount000046 applies the pending adjustment recorded for ledger account 000046 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000046(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000046: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000046", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 46}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000046-%d", appliedAt.UnixNano()))
}
// SettleAccount000047 applies the pending adjustment recorded for ledger account 000047 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000047(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000047: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000047", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 47}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000047-%d", appliedAt.UnixNano()))
}
// SettleAccount000048 applies the pending adjustment recorded for ledger account 000048 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000048(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000048: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000048", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 48}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000048-%d", appliedAt.UnixNano()))
}
// SettleAccount000049 applies the pending adjustment recorded for ledger account 000049 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000049(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000049: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000049", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 49}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000049-%d", appliedAt.UnixNano()))
}
// SettleAccount000050 applies the pending adjustment recorded for ledger account 000050 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000050(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000050: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000050", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 50}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000050-%d", appliedAt.UnixNano()))
}
// SettleAccount000051 applies the pending adjustment recorded for ledger account 000051 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000051(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000051: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000051", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 51}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000051-%d", appliedAt.UnixNano()))
}
// SettleAccount000052 applies the pending adjustment recorded for ledger account 000052 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000052(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000052: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000052", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 52}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000052-%d", appliedAt.UnixNano()))
}
// SettleAccount000053 applies the pending adjustment recorded for ledger account 000053 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000053(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000053: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000053", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 53}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000053-%d", appliedAt.UnixNano()))
}
// SettleAccount000054 applies the pending adjustment recorded for ledger account 000054 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000054(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000054: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000054", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 54}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000054-%d", appliedAt.UnixNano()))
}
// SettleAccount000055 applies the pending adjustment recorded for ledger account 000055 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000055(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000055: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000055", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 55}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000055-%d", appliedAt.UnixNano()))
}
// SettleAccount000056 applies the pending adjustment recorded for ledger account 000056 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000056(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000056: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000056", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 56}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000056-%d", appliedAt.UnixNano()))
}
// SettleAccount000057 applies the pending adjustment recorded for ledger account 000057 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000057(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000057: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000057", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 57}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000057-%d", appliedAt.UnixNano()))
}
// SettleAccount000058 applies the pending adjustment recorded for ledger account 000058 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000058(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000058: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000058", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 58}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000058-%d", appliedAt.UnixNano()))
}
// SettleAccount000059 applies the pending adjustment recorded for ledger account 000059 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000059(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000059: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000059", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 59}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000059-%d", appliedAt.UnixNano()))
}
// SettleAccount000060 applies the pending adjustment recorded for ledger account 000060 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000060(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000060: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000060", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 60}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000060-%d", appliedAt.UnixNano()))
}
// SettleAccount000061 applies the pending adjustment recorded for ledger account 000061 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000061(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000061: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000061", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 61}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000061-%d", appliedAt.UnixNano()))
}
// SettleAccount000062 applies the pending adjustment recorded for ledger account 000062 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000062(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000062: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000062", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 62}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000062-%d", appliedAt.UnixNano()))
}
// SettleAccount000063 applies the pending adjustment recorded for ledger account 000063 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000063(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000063: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000063", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 63}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000063-%d", appliedAt.UnixNano()))
}
// SettleAccount000064 applies the pending adjustment recorded for ledger account 000064 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000064(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000064: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000064", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 64}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000064-%d", appliedAt.UnixNano()))
}
// SettleAccount000065 applies the pending adjustment recorded for ledger account 000065 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000065(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000065: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000065", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 65}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000065-%d", appliedAt.UnixNano()))
}
// SettleAccount000066 applies the pending adjustment recorded for ledger account 000066 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000066(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000066: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000066", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 66}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000066-%d", appliedAt.UnixNano()))
}
// SettleAccount000067 applies the pending adjustment recorded for ledger account 000067 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000067(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000067: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000067", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 67}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000067-%d", appliedAt.UnixNano()))
}
// SettleAccount000068 applies the pending adjustment recorded for ledger account 000068 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000068(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000068: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000068", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 68}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000068-%d", appliedAt.UnixNano()))
}
// SettleAccount000069 applies the pending adjustment recorded for ledger account 000069 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000069(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000069: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000069", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 69}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000069-%d", appliedAt.UnixNano()))
}
// SettleAccount000070 applies the pending adjustment recorded for ledger account 000070 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000070(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000070: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000070", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 70}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000070-%d", appliedAt.UnixNano()))
}
// SettleAccount000071 applies the pending adjustment recorded for ledger account 000071 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000071(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000071: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000071", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 71}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000071-%d", appliedAt.UnixNano()))
}
// SettleAccount000072 applies the pending adjustment recorded for ledger account 000072 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000072(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000072: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000072", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 72}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000072-%d", appliedAt.UnixNano()))
}
// SettleAccount000073 applies the pending adjustment recorded for ledger account 000073 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000073(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000073: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000073", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 73}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000073-%d", appliedAt.UnixNano()))
}
// SettleAccount000074 applies the pending adjustment recorded for ledger account 000074 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000074(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000074: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000074", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 74}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000074-%d", appliedAt.UnixNano()))
}
// SettleAccount000075 applies the pending adjustment recorded for ledger account 000075 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000075(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000075: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000075", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 75}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000075-%d", appliedAt.UnixNano()))
}
// SettleAccount000076 applies the pending adjustment recorded for ledger account 000076 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000076(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000076: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000076", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 76}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000076-%d", appliedAt.UnixNano()))
}
// SettleAccount000077 applies the pending adjustment recorded for ledger account 000077 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000077(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000077: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000077", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 77}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000077-%d", appliedAt.UnixNano()))
}
// SettleAccount000078 applies the pending adjustment recorded for ledger account 000078 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000078(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000078: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000078", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 78}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000078-%d", appliedAt.UnixNano()))
}
// SettleAccount000079 applies the pending adjustment recorded for ledger account 000079 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000079(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000079: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000079", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 79}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000079-%d", appliedAt.UnixNano()))
}
// SettleAccount000080 applies the pending adjustment recorded for ledger account 000080 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000080(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000080: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000080", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 80}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000080-%d", appliedAt.UnixNano()))
}
// SettleAccount000081 applies the pending adjustment recorded for ledger account 000081 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000081(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000081: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000081", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 81}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000081-%d", appliedAt.UnixNano()))
}
// SettleAccount000082 applies the pending adjustment recorded for ledger account 000082 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000082(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000082: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000082", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 82}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000082-%d", appliedAt.UnixNano()))
}
// SettleAccount000083 applies the pending adjustment recorded for ledger account 000083 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000083(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000083: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000083", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 83}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000083-%d", appliedAt.UnixNano()))
}
// SettleAccount000084 applies the pending adjustment recorded for ledger account 000084 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000084(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000084: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000084", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 84}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000084-%d", appliedAt.UnixNano()))
}
// SettleAccount000085 applies the pending adjustment recorded for ledger account 000085 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000085(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000085: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000085", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 85}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000085-%d", appliedAt.UnixNano()))
}
// SettleAccount000086 applies the pending adjustment recorded for ledger account 000086 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000086(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000086: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000086", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 86}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000086-%d", appliedAt.UnixNano()))
}
// SettleAccount000087 applies the pending adjustment recorded for ledger account 000087 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000087(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000087: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000087", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 87}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000087-%d", appliedAt.UnixNano()))
}
// SettleAccount000088 applies the pending adjustment recorded for ledger account 000088 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000088(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000088: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000088", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 88}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000088-%d", appliedAt.UnixNano()))
}
// SettleAccount000089 applies the pending adjustment recorded for ledger account 000089 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000089(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000089: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000089", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 89}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000089-%d", appliedAt.UnixNano()))
}
// SettleAccount000090 applies the pending adjustment recorded for ledger account 000090 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000090(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000090: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000090", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 90}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000090-%d", appliedAt.UnixNano()))
}
// SettleAccount000091 applies the pending adjustment recorded for ledger account 000091 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000091(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000091: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000091", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 91}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000091-%d", appliedAt.UnixNano()))
}
// SettleAccount000092 applies the pending adjustment recorded for ledger account 000092 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000092(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000092: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000092", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 92}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000092-%d", appliedAt.UnixNano()))
}
// SettleAccount000093 applies the pending adjustment recorded for ledger account 000093 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000093(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000093: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000093", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 93}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000093-%d", appliedAt.UnixNano()))
}
// SettleAccount000094 applies the pending adjustment recorded for ledger account 000094 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000094(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000094: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000094", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 94}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000094-%d", appliedAt.UnixNano()))
}
// SettleAccount000095 applies the pending adjustment recorded for ledger account 000095 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000095(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000095: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000095", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 95}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000095-%d", appliedAt.UnixNano()))
}
// SettleAccount000096 applies the pending adjustment recorded for ledger account 000096 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000096(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000096: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000096", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 96}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000096-%d", appliedAt.UnixNano()))
}
// SettleAccount000097 applies the pending adjustment recorded for ledger account 000097 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000097(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000097: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000097", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 97}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000097-%d", appliedAt.UnixNano()))
}
// SettleAccount000098 applies the pending adjustment recorded for ledger account 000098 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000098(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000098: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000098", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 98}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000098-%d", appliedAt.UnixNano()))
}
// SettleAccount000099 applies the pending adjustment recorded for ledger account 000099 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000099(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000099: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000099", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 99}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000099-%d", appliedAt.UnixNano()))
}
// SettleAccount000100 applies the pending adjustment recorded for ledger account 000100 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000100(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000100: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000100", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 100}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000100-%d", appliedAt.UnixNano()))
}
// SettleAccount000101 applies the pending adjustment recorded for ledger account 000101 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000101(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000101: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000101", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 101}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000101-%d", appliedAt.UnixNano()))
}
// SettleAccount000102 applies the pending adjustment recorded for ledger account 000102 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000102(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000102: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000102", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 102}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000102-%d", appliedAt.UnixNano()))
}
// SettleAccount000103 applies the pending adjustment recorded for ledger account 000103 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000103(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000103: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000103", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 103}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000103-%d", appliedAt.UnixNano()))
}
// SettleAccount000104 applies the pending adjustment recorded for ledger account 000104 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000104(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000104: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000104", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 104}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000104-%d", appliedAt.UnixNano()))
}
// SettleAccount000105 applies the pending adjustment recorded for ledger account 000105 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000105(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000105: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000105", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 105}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000105-%d", appliedAt.UnixNano()))
}
// SettleAccount000106 applies the pending adjustment recorded for ledger account 000106 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000106(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000106: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000106", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 106}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000106-%d", appliedAt.UnixNano()))
}
// SettleAccount000107 applies the pending adjustment recorded for ledger account 000107 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000107(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000107: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000107", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 107}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000107-%d", appliedAt.UnixNano()))
}
// SettleAccount000108 applies the pending adjustment recorded for ledger account 000108 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000108(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000108: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000108", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 108}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000108-%d", appliedAt.UnixNano()))
}
// SettleAccount000109 applies the pending adjustment recorded for ledger account 000109 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000109(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000109: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000109", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 109}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000109-%d", appliedAt.UnixNano()))
}
// SettleAccount000110 applies the pending adjustment recorded for ledger account 000110 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000110(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000110: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000110", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 110}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000110-%d", appliedAt.UnixNano()))
}
// SettleAccount000111 applies the pending adjustment recorded for ledger account 000111 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000111(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000111: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000111", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 111}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000111-%d", appliedAt.UnixNano()))
}
// SettleAccount000112 applies the pending adjustment recorded for ledger account 000112 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000112(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000112: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000112", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 112}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000112-%d", appliedAt.UnixNano()))
}
// SettleAccount000113 applies the pending adjustment recorded for ledger account 000113 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000113(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000113: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000113", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 113}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000113-%d", appliedAt.UnixNano()))
}
// SettleAccount000114 applies the pending adjustment recorded for ledger account 000114 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000114(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000114: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000114", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 114}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000114-%d", appliedAt.UnixNano()))
}
// SettleAccount000115 applies the pending adjustment recorded for ledger account 000115 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000115(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000115: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000115", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 115}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000115-%d", appliedAt.UnixNano()))
}
// SettleAccount000116 applies the pending adjustment recorded for ledger account 000116 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000116(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000116: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000116", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 116}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000116-%d", appliedAt.UnixNano()))
}
// SettleAccount000117 applies the pending adjustment recorded for ledger account 000117 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000117(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000117: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000117", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 117}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000117-%d", appliedAt.UnixNano()))
}
// SettleAccount000118 applies the pending adjustment recorded for ledger account 000118 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000118(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000118: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000118", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 118}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000118-%d", appliedAt.UnixNano()))
}
// SettleAccount000119 applies the pending adjustment recorded for ledger account 000119 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000119(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000119: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000119", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 119}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000119-%d", appliedAt.UnixNano()))
}
// SettleAccount000120 applies the pending adjustment recorded for ledger account 000120 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000120(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000120: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000120", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 120}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000120-%d", appliedAt.UnixNano()))
}
// SettleAccount000121 applies the pending adjustment recorded for ledger account 000121 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000121(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000121: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000121", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 121}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000121-%d", appliedAt.UnixNano()))
}
// SettleAccount000122 applies the pending adjustment recorded for ledger account 000122 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000122(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000122: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000122", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 122}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000122-%d", appliedAt.UnixNano()))
}
// SettleAccount000123 applies the pending adjustment recorded for ledger account 000123 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000123(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000123: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000123", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 123}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000123-%d", appliedAt.UnixNano()))
}
// SettleAccount000124 applies the pending adjustment recorded for ledger account 000124 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000124(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000124: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000124", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 124}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000124-%d", appliedAt.UnixNano()))
}
// SettleAccount000125 applies the pending adjustment recorded for ledger account 000125 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000125(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000125: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000125", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 125}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000125-%d", appliedAt.UnixNano()))
}
// SettleAccount000126 applies the pending adjustment recorded for ledger account 000126 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000126(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000126: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000126", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 126}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000126-%d", appliedAt.UnixNano()))
}
// SettleAccount000127 applies the pending adjustment recorded for ledger account 000127 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000127(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000127: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000127", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 127}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000127-%d", appliedAt.UnixNano()))
}
// SettleAccount000128 applies the pending adjustment recorded for ledger account 000128 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000128(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000128: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000128", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 128}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000128-%d", appliedAt.UnixNano()))
}
// SettleAccount000129 applies the pending adjustment recorded for ledger account 000129 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000129(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000129: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000129", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 129}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000129-%d", appliedAt.UnixNano()))
}
// SettleAccount000130 applies the pending adjustment recorded for ledger account 000130 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000130(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000130: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000130", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 130}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000130-%d", appliedAt.UnixNano()))
}
// SettleAccount000131 applies the pending adjustment recorded for ledger account 000131 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000131(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000131: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000131", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 131}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000131-%d", appliedAt.UnixNano()))
}
// SettleAccount000132 applies the pending adjustment recorded for ledger account 000132 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000132(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000132: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000132", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 132}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000132-%d", appliedAt.UnixNano()))
}
// SettleAccount000133 applies the pending adjustment recorded for ledger account 000133 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000133(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000133: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000133", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 133}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000133-%d", appliedAt.UnixNano()))
}
// SettleAccount000134 applies the pending adjustment recorded for ledger account 000134 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000134(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000134: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000134", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 134}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000134-%d", appliedAt.UnixNano()))
}
// SettleAccount000135 applies the pending adjustment recorded for ledger account 000135 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000135(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000135: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000135", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 135}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000135-%d", appliedAt.UnixNano()))
}
// SettleAccount000136 applies the pending adjustment recorded for ledger account 000136 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000136(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000136: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000136", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 136}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000136-%d", appliedAt.UnixNano()))
}
// SettleAccount000137 applies the pending adjustment recorded for ledger account 000137 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000137(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000137: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000137", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 137}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000137-%d", appliedAt.UnixNano()))
}
// SettleAccount000138 applies the pending adjustment recorded for ledger account 000138 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000138(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000138: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000138", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 138}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000138-%d", appliedAt.UnixNano()))
}
// SettleAccount000139 applies the pending adjustment recorded for ledger account 000139 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000139(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000139: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000139", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 139}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000139-%d", appliedAt.UnixNano()))
}
// SettleAccount000140 applies the pending adjustment recorded for ledger account 000140 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000140(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000140: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000140", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 140}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000140-%d", appliedAt.UnixNano()))
}
// SettleAccount000141 applies the pending adjustment recorded for ledger account 000141 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000141(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000141: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000141", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 141}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000141-%d", appliedAt.UnixNano()))
}
// SettleAccount000142 applies the pending adjustment recorded for ledger account 000142 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000142(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000142: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000142", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 142}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000142-%d", appliedAt.UnixNano()))
}
// SettleAccount000143 applies the pending adjustment recorded for ledger account 000143 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000143(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000143: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000143", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 143}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000143-%d", appliedAt.UnixNano()))
}
// SettleAccount000144 applies the pending adjustment recorded for ledger account 000144 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000144(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000144: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000144", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 144}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000144-%d", appliedAt.UnixNano()))
}
// SettleAccount000145 applies the pending adjustment recorded for ledger account 000145 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000145(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000145: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000145", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 145}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000145-%d", appliedAt.UnixNano()))
}
// SettleAccount000146 applies the pending adjustment recorded for ledger account 000146 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000146(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000146: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000146", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 146}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000146-%d", appliedAt.UnixNano()))
}
// SettleAccount000147 applies the pending adjustment recorded for ledger account 000147 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000147(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000147: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000147", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 147}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000147-%d", appliedAt.UnixNano()))
}
// SettleAccount000148 applies the pending adjustment recorded for ledger account 000148 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000148(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000148: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000148", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 148}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000148-%d", appliedAt.UnixNano()))
}
// SettleAccount000149 applies the pending adjustment recorded for ledger account 000149 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000149(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000149: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000149", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 149}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000149-%d", appliedAt.UnixNano()))
}
// SettleAccount000150 applies the pending adjustment recorded for ledger account 000150 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000150(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000150: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000150", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 150}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000150-%d", appliedAt.UnixNano()))
}
// SettleAccount000151 applies the pending adjustment recorded for ledger account 000151 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000151(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000151: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000151", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 151}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000151-%d", appliedAt.UnixNano()))
}
// SettleAccount000152 applies the pending adjustment recorded for ledger account 000152 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000152(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000152: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000152", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 152}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000152-%d", appliedAt.UnixNano()))
}
// SettleAccount000153 applies the pending adjustment recorded for ledger account 000153 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000153(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000153: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000153", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 153}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000153-%d", appliedAt.UnixNano()))
}
// SettleAccount000154 applies the pending adjustment recorded for ledger account 000154 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000154(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000154: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000154", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 154}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000154-%d", appliedAt.UnixNano()))
}
// SettleAccount000155 applies the pending adjustment recorded for ledger account 000155 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000155(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000155: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000155", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 155}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000155-%d", appliedAt.UnixNano()))
}
// SettleAccount000156 applies the pending adjustment recorded for ledger account 000156 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000156(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000156: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000156", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 156}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000156-%d", appliedAt.UnixNano()))
}
// SettleAccount000157 applies the pending adjustment recorded for ledger account 000157 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000157(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000157: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000157", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 157}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000157-%d", appliedAt.UnixNano()))
}
// SettleAccount000158 applies the pending adjustment recorded for ledger account 000158 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000158(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000158: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000158", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 158}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000158-%d", appliedAt.UnixNano()))
}
// SettleAccount000159 applies the pending adjustment recorded for ledger account 000159 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000159(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000159: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000159", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 159}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000159-%d", appliedAt.UnixNano()))
}
// SettleAccount000160 applies the pending adjustment recorded for ledger account 000160 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000160(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000160: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000160", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 160}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000160-%d", appliedAt.UnixNano()))
}
// SettleAccount000161 applies the pending adjustment recorded for ledger account 000161 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000161(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000161: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000161", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 161}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000161-%d", appliedAt.UnixNano()))
}
// SettleAccount000162 applies the pending adjustment recorded for ledger account 000162 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000162(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000162: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000162", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 162}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000162-%d", appliedAt.UnixNano()))
}
// SettleAccount000163 applies the pending adjustment recorded for ledger account 000163 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000163(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000163: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000163", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 163}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000163-%d", appliedAt.UnixNano()))
}
// SettleAccount000164 applies the pending adjustment recorded for ledger account 000164 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000164(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000164: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000164", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 164}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000164-%d", appliedAt.UnixNano()))
}
// SettleAccount000165 applies the pending adjustment recorded for ledger account 000165 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000165(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000165: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000165", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 165}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000165-%d", appliedAt.UnixNano()))
}
// SettleAccount000166 applies the pending adjustment recorded for ledger account 000166 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000166(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000166: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000166", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 166}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000166-%d", appliedAt.UnixNano()))
}
// SettleAccount000167 applies the pending adjustment recorded for ledger account 000167 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000167(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000167: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000167", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 167}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000167-%d", appliedAt.UnixNano()))
}
// SettleAccount000168 applies the pending adjustment recorded for ledger account 000168 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000168(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000168: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000168", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 168}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000168-%d", appliedAt.UnixNano()))
}
// SettleAccount000169 applies the pending adjustment recorded for ledger account 000169 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000169(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000169: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000169", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 169}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000169-%d", appliedAt.UnixNano()))
}
// SettleAccount000170 applies the pending adjustment recorded for ledger account 000170 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000170(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000170: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000170", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 170}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000170-%d", appliedAt.UnixNano()))
}
// SettleAccount000171 applies the pending adjustment recorded for ledger account 000171 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000171(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000171: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000171", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 171}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000171-%d", appliedAt.UnixNano()))
}
// SettleAccount000172 applies the pending adjustment recorded for ledger account 000172 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000172(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000172: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000172", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 172}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000172-%d", appliedAt.UnixNano()))
}
// SettleAccount000173 applies the pending adjustment recorded for ledger account 000173 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000173(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000173: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000173", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 173}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000173-%d", appliedAt.UnixNano()))
}
// SettleAccount000174 applies the pending adjustment recorded for ledger account 000174 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000174(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000174: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000174", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 174}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000174-%d", appliedAt.UnixNano()))
}
// SettleAccount000175 applies the pending adjustment recorded for ledger account 000175 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000175(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000175: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000175", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 175}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000175-%d", appliedAt.UnixNano()))
}
// SettleAccount000176 applies the pending adjustment recorded for ledger account 000176 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000176(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000176: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000176", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 176}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000176-%d", appliedAt.UnixNano()))
}
// SettleAccount000177 applies the pending adjustment recorded for ledger account 000177 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000177(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000177: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000177", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 177}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000177-%d", appliedAt.UnixNano()))
}
// SettleAccount000178 applies the pending adjustment recorded for ledger account 000178 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000178(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000178: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000178", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 178}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000178-%d", appliedAt.UnixNano()))
}
// SettleAccount000179 applies the pending adjustment recorded for ledger account 000179 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000179(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000179: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000179", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 179}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000179-%d", appliedAt.UnixNano()))
}
// SettleAccount000180 applies the pending adjustment recorded for ledger account 000180 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000180(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000180: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000180", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 180}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000180-%d", appliedAt.UnixNano()))
}
// SettleAccount000181 applies the pending adjustment recorded for ledger account 000181 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000181(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000181: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000181", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 181}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000181-%d", appliedAt.UnixNano()))
}
// SettleAccount000182 applies the pending adjustment recorded for ledger account 000182 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000182(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000182: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000182", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 182}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000182-%d", appliedAt.UnixNano()))
}
// SettleAccount000183 applies the pending adjustment recorded for ledger account 000183 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000183(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000183: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000183", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 183}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000183-%d", appliedAt.UnixNano()))
}
// SettleAccount000184 applies the pending adjustment recorded for ledger account 000184 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000184(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000184: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000184", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 184}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000184-%d", appliedAt.UnixNano()))
}
// SettleAccount000185 applies the pending adjustment recorded for ledger account 000185 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000185(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000185: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000185", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 185}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000185-%d", appliedAt.UnixNano()))
}
// SettleAccount000186 applies the pending adjustment recorded for ledger account 000186 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000186(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000186: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000186", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 186}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000186-%d", appliedAt.UnixNano()))
}
// SettleAccount000187 applies the pending adjustment recorded for ledger account 000187 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000187(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000187: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000187", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 187}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000187-%d", appliedAt.UnixNano()))
}
// SettleAccount000188 applies the pending adjustment recorded for ledger account 000188 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000188(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000188: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000188", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 188}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000188-%d", appliedAt.UnixNano()))
}
// SettleAccount000189 applies the pending adjustment recorded for ledger account 000189 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000189(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000189: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000189", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 189}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000189-%d", appliedAt.UnixNano()))
}
// SettleAccount000190 applies the pending adjustment recorded for ledger account 000190 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000190(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000190: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000190", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 190}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000190-%d", appliedAt.UnixNano()))
}
// SettleAccount000191 applies the pending adjustment recorded for ledger account 000191 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000191(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000191: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000191", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 191}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000191-%d", appliedAt.UnixNano()))
}
// SettleAccount000192 applies the pending adjustment recorded for ledger account 000192 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000192(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000192: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000192", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 192}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000192-%d", appliedAt.UnixNano()))
}
// SettleAccount000193 applies the pending adjustment recorded for ledger account 000193 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000193(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000193: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000193", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 193}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000193-%d", appliedAt.UnixNano()))
}
// SettleAccount000194 applies the pending adjustment recorded for ledger account 000194 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000194(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000194: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000194", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 194}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000194-%d", appliedAt.UnixNano()))
}
// SettleAccount000195 applies the pending adjustment recorded for ledger account 000195 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000195(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000195: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000195", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 195}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000195-%d", appliedAt.UnixNano()))
}
// SettleAccount000196 applies the pending adjustment recorded for ledger account 000196 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000196(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000196: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000196", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 196}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000196-%d", appliedAt.UnixNano()))
}
// SettleAccount000197 applies the pending adjustment recorded for ledger account 000197 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000197(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000197: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000197", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 197}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000197-%d", appliedAt.UnixNano()))
}
// SettleAccount000198 applies the pending adjustment recorded for ledger account 000198 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000198(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000198: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000198", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 198}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000198-%d", appliedAt.UnixNano()))
}
// SettleAccount000199 applies the pending adjustment recorded for ledger account 000199 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000199(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000199: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000199", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 199}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000199-%d", appliedAt.UnixNano()))
}
// SettleAccount000200 applies the pending adjustment recorded for ledger account 000200 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000200(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000200: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000200", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 200}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000200-%d", appliedAt.UnixNano()))
}
// SettleAccount000201 applies the pending adjustment recorded for ledger account 000201 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000201(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000201: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000201", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 201}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000201-%d", appliedAt.UnixNano()))
}
// SettleAccount000202 applies the pending adjustment recorded for ledger account 000202 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000202(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000202: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000202", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 202}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000202-%d", appliedAt.UnixNano()))
}
// SettleAccount000203 applies the pending adjustment recorded for ledger account 000203 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000203(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000203: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000203", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 203}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000203-%d", appliedAt.UnixNano()))
}
// SettleAccount000204 applies the pending adjustment recorded for ledger account 000204 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000204(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000204: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000204", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 204}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000204-%d", appliedAt.UnixNano()))
}
// SettleAccount000205 applies the pending adjustment recorded for ledger account 000205 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000205(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000205: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000205", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 205}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000205-%d", appliedAt.UnixNano()))
}
// SettleAccount000206 applies the pending adjustment recorded for ledger account 000206 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000206(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000206: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000206", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 206}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000206-%d", appliedAt.UnixNano()))
}
// SettleAccount000207 applies the pending adjustment recorded for ledger account 000207 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000207(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000207: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000207", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 207}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000207-%d", appliedAt.UnixNano()))
}
// SettleAccount000208 applies the pending adjustment recorded for ledger account 000208 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000208(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000208: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000208", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 208}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000208-%d", appliedAt.UnixNano()))
}
// SettleAccount000209 applies the pending adjustment recorded for ledger account 000209 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000209(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000209: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000209", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 209}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000209-%d", appliedAt.UnixNano()))
}
// SettleAccount000210 applies the pending adjustment recorded for ledger account 000210 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000210(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000210: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000210", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 210}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000210-%d", appliedAt.UnixNano()))
}
// SettleAccount000211 applies the pending adjustment recorded for ledger account 000211 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000211(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000211: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000211", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 211}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000211-%d", appliedAt.UnixNano()))
}
// SettleAccount000212 applies the pending adjustment recorded for ledger account 000212 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000212(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000212: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000212", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 212}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000212-%d", appliedAt.UnixNano()))
}
// SettleAccount000213 applies the pending adjustment recorded for ledger account 000213 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000213(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000213: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000213", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 213}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000213-%d", appliedAt.UnixNano()))
}
// SettleAccount000214 applies the pending adjustment recorded for ledger account 000214 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000214(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000214: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000214", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 214}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000214-%d", appliedAt.UnixNano()))
}
// SettleAccount000215 applies the pending adjustment recorded for ledger account 000215 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000215(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000215: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000215", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 215}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000215-%d", appliedAt.UnixNano()))
}
// SettleAccount000216 applies the pending adjustment recorded for ledger account 000216 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000216(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000216: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000216", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 216}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000216-%d", appliedAt.UnixNano()))
}
// SettleAccount000217 applies the pending adjustment recorded for ledger account 000217 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000217(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000217: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000217", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 217}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000217-%d", appliedAt.UnixNano()))
}
// SettleAccount000218 applies the pending adjustment recorded for ledger account 000218 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000218(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000218: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000218", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 218}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000218-%d", appliedAt.UnixNano()))
}
// SettleAccount000219 applies the pending adjustment recorded for ledger account 000219 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000219(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000219: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000219", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 219}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000219-%d", appliedAt.UnixNano()))
}
// SettleAccount000220 applies the pending adjustment recorded for ledger account 000220 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000220(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000220: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000220", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 220}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000220-%d", appliedAt.UnixNano()))
}
// SettleAccount000221 applies the pending adjustment recorded for ledger account 000221 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000221(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000221: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000221", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 221}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000221-%d", appliedAt.UnixNano()))
}
// SettleAccount000222 applies the pending adjustment recorded for ledger account 000222 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000222(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000222: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000222", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 222}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000222-%d", appliedAt.UnixNano()))
}
// SettleAccount000223 applies the pending adjustment recorded for ledger account 000223 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000223(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000223: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000223", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 223}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000223-%d", appliedAt.UnixNano()))
}
// SettleAccount000224 applies the pending adjustment recorded for ledger account 000224 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000224(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000224: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000224", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 224}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000224-%d", appliedAt.UnixNano()))
}
// SettleAccount000225 applies the pending adjustment recorded for ledger account 000225 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000225(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000225: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000225", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 225}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000225-%d", appliedAt.UnixNano()))
}
// SettleAccount000226 applies the pending adjustment recorded for ledger account 000226 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000226(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000226: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000226", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 226}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000226-%d", appliedAt.UnixNano()))
}
// SettleAccount000227 applies the pending adjustment recorded for ledger account 000227 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000227(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000227: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000227", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 227}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000227-%d", appliedAt.UnixNano()))
}
// SettleAccount000228 applies the pending adjustment recorded for ledger account 000228 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000228(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000228: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000228", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 228}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000228-%d", appliedAt.UnixNano()))
}
// SettleAccount000229 applies the pending adjustment recorded for ledger account 000229 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000229(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000229: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000229", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 229}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000229-%d", appliedAt.UnixNano()))
}
// SettleAccount000230 applies the pending adjustment recorded for ledger account 000230 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000230(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000230: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000230", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 230}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000230-%d", appliedAt.UnixNano()))
}
// SettleAccount000231 applies the pending adjustment recorded for ledger account 000231 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000231(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000231: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000231", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 231}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000231-%d", appliedAt.UnixNano()))
}
// SettleAccount000232 applies the pending adjustment recorded for ledger account 000232 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000232(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000232: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000232", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 232}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000232-%d", appliedAt.UnixNano()))
}
// SettleAccount000233 applies the pending adjustment recorded for ledger account 000233 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000233(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000233: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000233", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 233}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000233-%d", appliedAt.UnixNano()))
}
// SettleAccount000234 applies the pending adjustment recorded for ledger account 000234 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000234(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000234: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000234", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 234}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000234-%d", appliedAt.UnixNano()))
}
// SettleAccount000235 applies the pending adjustment recorded for ledger account 000235 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000235(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000235: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000235", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 235}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000235-%d", appliedAt.UnixNano()))
}
// SettleAccount000236 applies the pending adjustment recorded for ledger account 000236 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000236(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000236: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000236", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 236}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000236-%d", appliedAt.UnixNano()))
}
// SettleAccount000237 applies the pending adjustment recorded for ledger account 000237 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000237(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000237: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000237", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 237}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000237-%d", appliedAt.UnixNano()))
}
// SettleAccount000238 applies the pending adjustment recorded for ledger account 000238 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000238(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000238: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000238", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 238}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000238-%d", appliedAt.UnixNano()))
}
// SettleAccount000239 applies the pending adjustment recorded for ledger account 000239 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000239(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000239: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000239", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 239}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000239-%d", appliedAt.UnixNano()))
}
// SettleAccount000240 applies the pending adjustment recorded for ledger account 000240 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000240(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000240: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000240", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 240}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000240-%d", appliedAt.UnixNano()))
}
// SettleAccount000241 applies the pending adjustment recorded for ledger account 000241 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000241(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000241: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000241", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 241}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000241-%d", appliedAt.UnixNano()))
}
// SettleAccount000242 applies the pending adjustment recorded for ledger account 000242 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000242(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000242: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000242", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 242}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000242-%d", appliedAt.UnixNano()))
}
// SettleAccount000243 applies the pending adjustment recorded for ledger account 000243 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000243(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000243: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000243", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 243}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000243-%d", appliedAt.UnixNano()))
}
// SettleAccount000244 applies the pending adjustment recorded for ledger account 000244 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000244(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000244: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000244", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 244}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000244-%d", appliedAt.UnixNano()))
}
// SettleAccount000245 applies the pending adjustment recorded for ledger account 000245 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000245(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000245: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000245", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 245}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000245-%d", appliedAt.UnixNano()))
}
// SettleAccount000246 applies the pending adjustment recorded for ledger account 000246 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000246(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000246: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000246", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 246}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000246-%d", appliedAt.UnixNano()))
}
// SettleAccount000247 applies the pending adjustment recorded for ledger account 000247 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000247(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000247: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000247", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 247}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000247-%d", appliedAt.UnixNano()))
}
// SettleAccount000248 applies the pending adjustment recorded for ledger account 000248 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000248(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000248: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000248", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 248}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000248-%d", appliedAt.UnixNano()))
}
// SettleAccount000249 applies the pending adjustment recorded for ledger account 000249 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000249(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000249: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000249", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 249}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000249-%d", appliedAt.UnixNano()))
}
// SettleAccount000250 applies the pending adjustment recorded for ledger account 000250 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000250(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000250: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000250", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 250}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000250-%d", appliedAt.UnixNano()))
}
// SettleAccount000251 applies the pending adjustment recorded for ledger account 000251 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000251(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000251: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000251", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 251}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000251-%d", appliedAt.UnixNano()))
}
// SettleAccount000252 applies the pending adjustment recorded for ledger account 000252 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000252(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000252: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000252", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 252}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000252-%d", appliedAt.UnixNano()))
}
// SettleAccount000253 applies the pending adjustment recorded for ledger account 000253 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000253(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000253: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000253", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 253}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000253-%d", appliedAt.UnixNano()))
}
// SettleAccount000254 applies the pending adjustment recorded for ledger account 000254 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000254(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000254: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000254", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 254}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000254-%d", appliedAt.UnixNano()))
}
// SettleAccount000255 applies the pending adjustment recorded for ledger account 000255 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000255(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000255: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000255", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_000.go", Sequence: 255}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000255-%d", appliedAt.UnixNano()))
}

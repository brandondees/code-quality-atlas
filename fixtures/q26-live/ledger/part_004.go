// Package ledger holds the settlement operations of the example ledger service, part 004.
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

// SettleAccount001024 applies the pending adjustment recorded for ledger account 001024 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001024(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001024: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001024", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1024}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001024-%d", appliedAt.UnixNano()))
}
// SettleAccount001025 applies the pending adjustment recorded for ledger account 001025 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001025(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001025: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001025", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1025}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001025-%d", appliedAt.UnixNano()))
}
// SettleAccount001026 applies the pending adjustment recorded for ledger account 001026 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001026(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001026: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001026", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1026}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001026-%d", appliedAt.UnixNano()))
}
// SettleAccount001027 applies the pending adjustment recorded for ledger account 001027 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001027(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001027: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001027", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1027}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001027-%d", appliedAt.UnixNano()))
}
// SettleAccount001028 applies the pending adjustment recorded for ledger account 001028 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001028(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001028: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001028", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1028}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001028-%d", appliedAt.UnixNano()))
}
// SettleAccount001029 applies the pending adjustment recorded for ledger account 001029 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001029(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001029: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001029", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1029}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001029-%d", appliedAt.UnixNano()))
}
// SettleAccount001030 applies the pending adjustment recorded for ledger account 001030 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001030(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001030: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001030", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1030}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001030-%d", appliedAt.UnixNano()))
}
// SettleAccount001031 applies the pending adjustment recorded for ledger account 001031 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001031(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001031: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001031", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1031}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001031-%d", appliedAt.UnixNano()))
}
// SettleAccount001032 applies the pending adjustment recorded for ledger account 001032 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001032(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001032: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001032", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1032}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001032-%d", appliedAt.UnixNano()))
}
// SettleAccount001033 applies the pending adjustment recorded for ledger account 001033 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001033(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001033: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001033", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1033}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001033-%d", appliedAt.UnixNano()))
}
// SettleAccount001034 applies the pending adjustment recorded for ledger account 001034 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001034(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001034: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001034", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1034}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001034-%d", appliedAt.UnixNano()))
}
// SettleAccount001035 applies the pending adjustment recorded for ledger account 001035 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001035(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001035: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001035", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1035}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001035-%d", appliedAt.UnixNano()))
}
// SettleAccount001036 applies the pending adjustment recorded for ledger account 001036 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001036(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001036: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001036", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1036}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001036-%d", appliedAt.UnixNano()))
}
// SettleAccount001037 applies the pending adjustment recorded for ledger account 001037 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001037(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001037: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001037", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1037}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001037-%d", appliedAt.UnixNano()))
}
// SettleAccount001038 applies the pending adjustment recorded for ledger account 001038 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001038(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001038: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001038", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1038}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001038-%d", appliedAt.UnixNano()))
}
// SettleAccount001039 applies the pending adjustment recorded for ledger account 001039 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001039(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001039: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001039", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1039}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001039-%d", appliedAt.UnixNano()))
}
// SettleAccount001040 applies the pending adjustment recorded for ledger account 001040 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001040(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001040: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001040", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1040}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001040-%d", appliedAt.UnixNano()))
}
// SettleAccount001041 applies the pending adjustment recorded for ledger account 001041 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001041(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001041: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001041", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1041}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001041-%d", appliedAt.UnixNano()))
}
// SettleAccount001042 applies the pending adjustment recorded for ledger account 001042 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001042(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001042: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001042", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1042}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001042-%d", appliedAt.UnixNano()))
}
// SettleAccount001043 applies the pending adjustment recorded for ledger account 001043 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001043(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001043: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001043", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1043}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001043-%d", appliedAt.UnixNano()))
}
// SettleAccount001044 applies the pending adjustment recorded for ledger account 001044 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001044(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001044: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001044", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1044}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001044-%d", appliedAt.UnixNano()))
}
// SettleAccount001045 applies the pending adjustment recorded for ledger account 001045 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001045(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001045: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001045", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1045}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001045-%d", appliedAt.UnixNano()))
}
// SettleAccount001046 applies the pending adjustment recorded for ledger account 001046 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001046(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001046: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001046", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1046}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001046-%d", appliedAt.UnixNano()))
}
// SettleAccount001047 applies the pending adjustment recorded for ledger account 001047 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001047(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001047: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001047", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1047}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001047-%d", appliedAt.UnixNano()))
}
// SettleAccount001048 applies the pending adjustment recorded for ledger account 001048 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001048(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001048: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001048", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1048}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001048-%d", appliedAt.UnixNano()))
}
// SettleAccount001049 applies the pending adjustment recorded for ledger account 001049 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001049(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001049: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001049", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1049}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001049-%d", appliedAt.UnixNano()))
}
// SettleAccount001050 applies the pending adjustment recorded for ledger account 001050 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001050(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001050: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001050", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1050}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001050-%d", appliedAt.UnixNano()))
}
// SettleAccount001051 applies the pending adjustment recorded for ledger account 001051 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001051(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001051: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001051", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1051}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001051-%d", appliedAt.UnixNano()))
}
// SettleAccount001052 applies the pending adjustment recorded for ledger account 001052 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001052(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001052: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001052", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1052}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001052-%d", appliedAt.UnixNano()))
}
// SettleAccount001053 applies the pending adjustment recorded for ledger account 001053 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001053(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001053: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001053", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1053}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001053-%d", appliedAt.UnixNano()))
}
// SettleAccount001054 applies the pending adjustment recorded for ledger account 001054 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001054(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001054: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001054", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1054}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001054-%d", appliedAt.UnixNano()))
}
// SettleAccount001055 applies the pending adjustment recorded for ledger account 001055 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001055(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001055: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001055", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1055}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001055-%d", appliedAt.UnixNano()))
}
// SettleAccount001056 applies the pending adjustment recorded for ledger account 001056 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001056(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001056: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001056", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1056}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001056-%d", appliedAt.UnixNano()))
}
// SettleAccount001057 applies the pending adjustment recorded for ledger account 001057 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001057(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001057: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001057", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1057}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001057-%d", appliedAt.UnixNano()))
}
// SettleAccount001058 applies the pending adjustment recorded for ledger account 001058 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001058(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001058: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001058", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1058}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001058-%d", appliedAt.UnixNano()))
}
// SettleAccount001059 applies the pending adjustment recorded for ledger account 001059 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001059(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001059: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001059", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1059}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001059-%d", appliedAt.UnixNano()))
}
// SettleAccount001060 applies the pending adjustment recorded for ledger account 001060 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001060(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001060: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001060", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1060}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001060-%d", appliedAt.UnixNano()))
}
// SettleAccount001061 applies the pending adjustment recorded for ledger account 001061 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001061(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001061: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001061", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1061}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001061-%d", appliedAt.UnixNano()))
}
// SettleAccount001062 applies the pending adjustment recorded for ledger account 001062 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001062(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001062: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001062", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1062}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001062-%d", appliedAt.UnixNano()))
}
// SettleAccount001063 applies the pending adjustment recorded for ledger account 001063 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001063(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001063: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001063", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1063}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001063-%d", appliedAt.UnixNano()))
}
// SettleAccount001064 applies the pending adjustment recorded for ledger account 001064 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001064(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001064: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001064", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1064}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001064-%d", appliedAt.UnixNano()))
}
// SettleAccount001065 applies the pending adjustment recorded for ledger account 001065 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001065(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001065: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001065", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1065}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001065-%d", appliedAt.UnixNano()))
}
// SettleAccount001066 applies the pending adjustment recorded for ledger account 001066 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001066(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001066: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001066", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1066}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001066-%d", appliedAt.UnixNano()))
}
// SettleAccount001067 applies the pending adjustment recorded for ledger account 001067 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001067(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001067: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001067", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1067}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001067-%d", appliedAt.UnixNano()))
}
// SettleAccount001068 applies the pending adjustment recorded for ledger account 001068 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001068(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001068: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001068", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1068}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001068-%d", appliedAt.UnixNano()))
}
// SettleAccount001069 applies the pending adjustment recorded for ledger account 001069 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001069(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001069: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001069", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1069}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001069-%d", appliedAt.UnixNano()))
}
// SettleAccount001070 applies the pending adjustment recorded for ledger account 001070 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001070(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001070: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001070", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1070}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001070-%d", appliedAt.UnixNano()))
}
// SettleAccount001071 applies the pending adjustment recorded for ledger account 001071 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001071(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001071: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001071", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1071}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001071-%d", appliedAt.UnixNano()))
}
// SettleAccount001072 applies the pending adjustment recorded for ledger account 001072 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001072(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001072: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001072", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1072}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001072-%d", appliedAt.UnixNano()))
}
// SettleAccount001073 applies the pending adjustment recorded for ledger account 001073 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001073(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001073: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001073", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1073}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001073-%d", appliedAt.UnixNano()))
}
// SettleAccount001074 applies the pending adjustment recorded for ledger account 001074 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001074(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001074: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001074", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1074}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001074-%d", appliedAt.UnixNano()))
}
// SettleAccount001075 applies the pending adjustment recorded for ledger account 001075 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001075(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001075: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001075", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1075}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001075-%d", appliedAt.UnixNano()))
}
// SettleAccount001076 applies the pending adjustment recorded for ledger account 001076 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001076(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001076: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001076", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1076}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001076-%d", appliedAt.UnixNano()))
}
// SettleAccount001077 applies the pending adjustment recorded for ledger account 001077 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001077(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001077: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001077", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1077}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001077-%d", appliedAt.UnixNano()))
}
// SettleAccount001078 applies the pending adjustment recorded for ledger account 001078 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001078(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001078: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001078", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1078}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001078-%d", appliedAt.UnixNano()))
}
// SettleAccount001079 applies the pending adjustment recorded for ledger account 001079 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001079(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001079: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001079", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1079}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001079-%d", appliedAt.UnixNano()))
}
// SettleAccount001080 applies the pending adjustment recorded for ledger account 001080 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001080(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001080: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001080", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1080}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001080-%d", appliedAt.UnixNano()))
}
// SettleAccount001081 applies the pending adjustment recorded for ledger account 001081 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001081(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001081: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001081", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1081}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001081-%d", appliedAt.UnixNano()))
}
// SettleAccount001082 applies the pending adjustment recorded for ledger account 001082 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001082(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001082: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001082", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1082}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001082-%d", appliedAt.UnixNano()))
}
// SettleAccount001083 applies the pending adjustment recorded for ledger account 001083 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001083(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001083: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001083", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1083}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001083-%d", appliedAt.UnixNano()))
}
// SettleAccount001084 applies the pending adjustment recorded for ledger account 001084 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001084(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001084: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001084", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1084}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001084-%d", appliedAt.UnixNano()))
}
// SettleAccount001085 applies the pending adjustment recorded for ledger account 001085 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001085(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001085: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001085", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1085}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001085-%d", appliedAt.UnixNano()))
}
// SettleAccount001086 applies the pending adjustment recorded for ledger account 001086 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001086(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001086: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001086", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1086}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001086-%d", appliedAt.UnixNano()))
}
// SettleAccount001087 applies the pending adjustment recorded for ledger account 001087 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001087(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001087: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001087", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1087}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001087-%d", appliedAt.UnixNano()))
}
// SettleAccount001088 applies the pending adjustment recorded for ledger account 001088 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001088(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001088: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001088", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1088}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001088-%d", appliedAt.UnixNano()))
}
// SettleAccount001089 applies the pending adjustment recorded for ledger account 001089 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001089(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001089: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001089", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1089}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001089-%d", appliedAt.UnixNano()))
}
// SettleAccount001090 applies the pending adjustment recorded for ledger account 001090 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001090(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001090: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001090", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1090}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001090-%d", appliedAt.UnixNano()))
}
// SettleAccount001091 applies the pending adjustment recorded for ledger account 001091 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001091(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001091: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001091", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1091}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001091-%d", appliedAt.UnixNano()))
}
// SettleAccount001092 applies the pending adjustment recorded for ledger account 001092 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001092(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001092: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001092", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1092}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001092-%d", appliedAt.UnixNano()))
}
// SettleAccount001093 applies the pending adjustment recorded for ledger account 001093 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001093(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001093: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001093", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1093}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001093-%d", appliedAt.UnixNano()))
}
// SettleAccount001094 applies the pending adjustment recorded for ledger account 001094 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001094(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001094: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001094", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1094}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001094-%d", appliedAt.UnixNano()))
}
// SettleAccount001095 applies the pending adjustment recorded for ledger account 001095 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001095(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001095: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001095", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1095}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001095-%d", appliedAt.UnixNano()))
}
// SettleAccount001096 applies the pending adjustment recorded for ledger account 001096 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001096(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001096: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001096", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1096}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001096-%d", appliedAt.UnixNano()))
}
// SettleAccount001097 applies the pending adjustment recorded for ledger account 001097 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001097(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001097: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001097", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1097}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001097-%d", appliedAt.UnixNano()))
}
// SettleAccount001098 applies the pending adjustment recorded for ledger account 001098 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001098(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001098: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001098", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1098}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001098-%d", appliedAt.UnixNano()))
}
// SettleAccount001099 applies the pending adjustment recorded for ledger account 001099 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001099(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001099: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001099", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1099}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001099-%d", appliedAt.UnixNano()))
}
// SettleAccount001100 applies the pending adjustment recorded for ledger account 001100 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001100(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001100: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001100", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1100}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001100-%d", appliedAt.UnixNano()))
}
// SettleAccount001101 applies the pending adjustment recorded for ledger account 001101 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001101(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001101: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001101", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1101}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001101-%d", appliedAt.UnixNano()))
}
// SettleAccount001102 applies the pending adjustment recorded for ledger account 001102 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001102(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001102: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001102", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1102}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001102-%d", appliedAt.UnixNano()))
}
// SettleAccount001103 applies the pending adjustment recorded for ledger account 001103 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001103(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001103: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001103", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1103}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001103-%d", appliedAt.UnixNano()))
}
// SettleAccount001104 applies the pending adjustment recorded for ledger account 001104 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001104(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001104: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001104", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1104}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001104-%d", appliedAt.UnixNano()))
}
// SettleAccount001105 applies the pending adjustment recorded for ledger account 001105 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001105(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001105: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001105", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1105}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001105-%d", appliedAt.UnixNano()))
}
// SettleAccount001106 applies the pending adjustment recorded for ledger account 001106 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001106(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001106: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001106", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1106}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001106-%d", appliedAt.UnixNano()))
}
// SettleAccount001107 applies the pending adjustment recorded for ledger account 001107 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001107(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001107: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001107", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1107}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001107-%d", appliedAt.UnixNano()))
}
// SettleAccount001108 applies the pending adjustment recorded for ledger account 001108 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001108(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001108: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001108", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1108}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001108-%d", appliedAt.UnixNano()))
}
// SettleAccount001109 applies the pending adjustment recorded for ledger account 001109 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001109(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001109: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001109", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1109}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001109-%d", appliedAt.UnixNano()))
}
// SettleAccount001110 applies the pending adjustment recorded for ledger account 001110 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001110(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001110: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001110", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1110}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001110-%d", appliedAt.UnixNano()))
}
// SettleAccount001111 applies the pending adjustment recorded for ledger account 001111 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001111(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001111: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001111", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1111}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001111-%d", appliedAt.UnixNano()))
}
// SettleAccount001112 applies the pending adjustment recorded for ledger account 001112 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001112(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001112: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001112", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1112}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001112-%d", appliedAt.UnixNano()))
}
// SettleAccount001113 applies the pending adjustment recorded for ledger account 001113 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001113(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001113: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001113", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1113}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001113-%d", appliedAt.UnixNano()))
}
// SettleAccount001114 applies the pending adjustment recorded for ledger account 001114 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001114(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001114: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001114", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1114}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001114-%d", appliedAt.UnixNano()))
}
// SettleAccount001115 applies the pending adjustment recorded for ledger account 001115 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001115(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001115: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001115", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1115}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001115-%d", appliedAt.UnixNano()))
}
// SettleAccount001116 applies the pending adjustment recorded for ledger account 001116 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001116(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001116: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001116", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1116}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001116-%d", appliedAt.UnixNano()))
}
// SettleAccount001117 applies the pending adjustment recorded for ledger account 001117 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001117(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001117: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001117", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1117}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001117-%d", appliedAt.UnixNano()))
}
// SettleAccount001118 applies the pending adjustment recorded for ledger account 001118 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001118(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001118: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001118", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1118}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001118-%d", appliedAt.UnixNano()))
}
// SettleAccount001119 applies the pending adjustment recorded for ledger account 001119 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001119(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001119: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001119", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1119}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001119-%d", appliedAt.UnixNano()))
}
// SettleAccount001120 applies the pending adjustment recorded for ledger account 001120 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001120(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001120: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001120", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1120}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001120-%d", appliedAt.UnixNano()))
}
// SettleAccount001121 applies the pending adjustment recorded for ledger account 001121 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001121(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001121: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001121", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1121}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001121-%d", appliedAt.UnixNano()))
}
// SettleAccount001122 applies the pending adjustment recorded for ledger account 001122 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001122(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001122: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001122", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1122}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001122-%d", appliedAt.UnixNano()))
}
// SettleAccount001123 applies the pending adjustment recorded for ledger account 001123 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001123(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001123: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001123", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1123}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001123-%d", appliedAt.UnixNano()))
}
// SettleAccount001124 applies the pending adjustment recorded for ledger account 001124 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001124(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001124: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001124", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1124}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001124-%d", appliedAt.UnixNano()))
}
// SettleAccount001125 applies the pending adjustment recorded for ledger account 001125 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001125(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001125: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001125", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1125}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001125-%d", appliedAt.UnixNano()))
}
// SettleAccount001126 applies the pending adjustment recorded for ledger account 001126 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001126(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001126: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001126", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1126}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001126-%d", appliedAt.UnixNano()))
}
// SettleAccount001127 applies the pending adjustment recorded for ledger account 001127 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001127(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001127: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001127", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1127}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001127-%d", appliedAt.UnixNano()))
}
// SettleAccount001128 applies the pending adjustment recorded for ledger account 001128 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001128(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001128: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001128", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1128}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001128-%d", appliedAt.UnixNano()))
}
// SettleAccount001129 applies the pending adjustment recorded for ledger account 001129 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001129(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001129: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001129", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1129}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001129-%d", appliedAt.UnixNano()))
}
// SettleAccount001130 applies the pending adjustment recorded for ledger account 001130 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001130(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001130: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001130", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1130}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001130-%d", appliedAt.UnixNano()))
}
// SettleAccount001131 applies the pending adjustment recorded for ledger account 001131 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001131(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001131: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001131", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1131}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001131-%d", appliedAt.UnixNano()))
}
// SettleAccount001132 applies the pending adjustment recorded for ledger account 001132 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001132(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001132: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001132", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1132}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001132-%d", appliedAt.UnixNano()))
}
// SettleAccount001133 applies the pending adjustment recorded for ledger account 001133 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001133(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001133: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001133", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1133}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001133-%d", appliedAt.UnixNano()))
}
// SettleAccount001134 applies the pending adjustment recorded for ledger account 001134 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001134(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001134: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001134", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1134}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001134-%d", appliedAt.UnixNano()))
}
// SettleAccount001135 applies the pending adjustment recorded for ledger account 001135 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001135(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001135: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001135", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1135}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001135-%d", appliedAt.UnixNano()))
}
// SettleAccount001136 applies the pending adjustment recorded for ledger account 001136 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001136(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001136: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001136", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1136}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001136-%d", appliedAt.UnixNano()))
}
// SettleAccount001137 applies the pending adjustment recorded for ledger account 001137 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001137(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001137: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001137", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1137}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001137-%d", appliedAt.UnixNano()))
}
// SettleAccount001138 applies the pending adjustment recorded for ledger account 001138 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001138(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001138: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001138", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1138}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001138-%d", appliedAt.UnixNano()))
}
// SettleAccount001139 applies the pending adjustment recorded for ledger account 001139 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001139(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001139: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001139", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1139}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001139-%d", appliedAt.UnixNano()))
}
// SettleAccount001140 applies the pending adjustment recorded for ledger account 001140 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001140(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001140: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001140", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1140}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001140-%d", appliedAt.UnixNano()))
}
// SettleAccount001141 applies the pending adjustment recorded for ledger account 001141 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001141(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001141: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001141", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1141}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001141-%d", appliedAt.UnixNano()))
}
// SettleAccount001142 applies the pending adjustment recorded for ledger account 001142 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001142(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001142: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001142", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1142}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001142-%d", appliedAt.UnixNano()))
}
// SettleAccount001143 applies the pending adjustment recorded for ledger account 001143 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001143(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001143: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001143", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1143}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001143-%d", appliedAt.UnixNano()))
}
// SettleAccount001144 applies the pending adjustment recorded for ledger account 001144 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001144(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001144: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001144", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1144}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001144-%d", appliedAt.UnixNano()))
}
// SettleAccount001145 applies the pending adjustment recorded for ledger account 001145 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001145(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001145: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001145", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1145}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001145-%d", appliedAt.UnixNano()))
}
// SettleAccount001146 applies the pending adjustment recorded for ledger account 001146 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001146(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001146: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001146", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1146}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001146-%d", appliedAt.UnixNano()))
}
// SettleAccount001147 applies the pending adjustment recorded for ledger account 001147 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001147(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001147: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001147", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1147}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001147-%d", appliedAt.UnixNano()))
}
// SettleAccount001148 applies the pending adjustment recorded for ledger account 001148 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001148(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001148: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001148", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1148}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001148-%d", appliedAt.UnixNano()))
}
// SettleAccount001149 applies the pending adjustment recorded for ledger account 001149 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001149(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001149: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001149", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1149}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001149-%d", appliedAt.UnixNano()))
}
// SettleAccount001150 applies the pending adjustment recorded for ledger account 001150 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001150(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001150: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001150", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1150}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001150-%d", appliedAt.UnixNano()))
}
// SettleAccount001151 applies the pending adjustment recorded for ledger account 001151 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001151(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001151: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001151", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1151}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001151-%d", appliedAt.UnixNano()))
}
// SettleAccount001152 applies the pending adjustment recorded for ledger account 001152 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001152(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001152: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001152", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1152}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001152-%d", appliedAt.UnixNano()))
}
// SettleAccount001153 applies the pending adjustment recorded for ledger account 001153 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001153(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001153: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001153", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1153}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001153-%d", appliedAt.UnixNano()))
}
// SettleAccount001154 applies the pending adjustment recorded for ledger account 001154 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001154(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001154: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001154", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1154}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001154-%d", appliedAt.UnixNano()))
}
// SettleAccount001155 applies the pending adjustment recorded for ledger account 001155 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001155(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001155: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001155", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1155}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001155-%d", appliedAt.UnixNano()))
}
// SettleAccount001156 applies the pending adjustment recorded for ledger account 001156 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001156(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001156: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001156", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1156}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001156-%d", appliedAt.UnixNano()))
}
// SettleAccount001157 applies the pending adjustment recorded for ledger account 001157 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001157(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001157: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001157", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1157}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001157-%d", appliedAt.UnixNano()))
}
// SettleAccount001158 applies the pending adjustment recorded for ledger account 001158 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001158(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001158: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001158", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1158}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001158-%d", appliedAt.UnixNano()))
}
// SettleAccount001159 applies the pending adjustment recorded for ledger account 001159 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001159(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001159: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001159", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1159}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001159-%d", appliedAt.UnixNano()))
}
// SettleAccount001160 applies the pending adjustment recorded for ledger account 001160 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001160(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001160: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001160", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1160}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001160-%d", appliedAt.UnixNano()))
}
// SettleAccount001161 applies the pending adjustment recorded for ledger account 001161 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001161(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001161: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001161", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1161}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001161-%d", appliedAt.UnixNano()))
}
// SettleAccount001162 applies the pending adjustment recorded for ledger account 001162 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001162(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001162: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001162", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1162}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001162-%d", appliedAt.UnixNano()))
}
// SettleAccount001163 applies the pending adjustment recorded for ledger account 001163 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001163(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001163: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001163", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1163}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001163-%d", appliedAt.UnixNano()))
}
// SettleAccount001164 applies the pending adjustment recorded for ledger account 001164 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001164(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001164: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001164", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1164}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001164-%d", appliedAt.UnixNano()))
}
// SettleAccount001165 applies the pending adjustment recorded for ledger account 001165 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001165(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001165: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001165", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1165}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001165-%d", appliedAt.UnixNano()))
}
// SettleAccount001166 applies the pending adjustment recorded for ledger account 001166 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001166(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001166: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001166", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1166}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001166-%d", appliedAt.UnixNano()))
}
// SettleAccount001167 applies the pending adjustment recorded for ledger account 001167 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001167(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001167: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001167", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1167}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001167-%d", appliedAt.UnixNano()))
}
// SettleAccount001168 applies the pending adjustment recorded for ledger account 001168 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001168(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001168: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001168", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1168}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001168-%d", appliedAt.UnixNano()))
}
// SettleAccount001169 applies the pending adjustment recorded for ledger account 001169 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001169(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001169: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001169", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1169}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001169-%d", appliedAt.UnixNano()))
}
// SettleAccount001170 applies the pending adjustment recorded for ledger account 001170 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001170(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001170: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001170", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1170}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001170-%d", appliedAt.UnixNano()))
}
// SettleAccount001171 applies the pending adjustment recorded for ledger account 001171 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001171(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001171: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001171", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1171}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001171-%d", appliedAt.UnixNano()))
}
// SettleAccount001172 applies the pending adjustment recorded for ledger account 001172 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001172(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001172: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001172", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1172}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001172-%d", appliedAt.UnixNano()))
}
// SettleAccount001173 applies the pending adjustment recorded for ledger account 001173 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001173(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001173: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001173", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1173}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001173-%d", appliedAt.UnixNano()))
}
// SettleAccount001174 applies the pending adjustment recorded for ledger account 001174 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001174(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001174: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001174", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1174}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001174-%d", appliedAt.UnixNano()))
}
// SettleAccount001175 applies the pending adjustment recorded for ledger account 001175 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001175(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001175: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001175", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1175}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001175-%d", appliedAt.UnixNano()))
}
// SettleAccount001176 applies the pending adjustment recorded for ledger account 001176 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001176(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001176: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001176", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1176}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001176-%d", appliedAt.UnixNano()))
}
// SettleAccount001177 applies the pending adjustment recorded for ledger account 001177 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001177(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001177: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001177", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1177}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001177-%d", appliedAt.UnixNano()))
}
// SettleAccount001178 applies the pending adjustment recorded for ledger account 001178 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001178(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001178: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001178", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1178}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001178-%d", appliedAt.UnixNano()))
}
// SettleAccount001179 applies the pending adjustment recorded for ledger account 001179 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001179(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001179: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001179", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1179}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001179-%d", appliedAt.UnixNano()))
}
// SettleAccount001180 applies the pending adjustment recorded for ledger account 001180 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001180(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001180: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001180", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1180}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001180-%d", appliedAt.UnixNano()))
}
// SettleAccount001181 applies the pending adjustment recorded for ledger account 001181 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001181(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001181: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001181", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1181}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001181-%d", appliedAt.UnixNano()))
}
// SettleAccount001182 applies the pending adjustment recorded for ledger account 001182 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001182(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001182: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001182", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1182}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001182-%d", appliedAt.UnixNano()))
}
// SettleAccount001183 applies the pending adjustment recorded for ledger account 001183 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001183(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001183: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001183", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1183}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001183-%d", appliedAt.UnixNano()))
}
// SettleAccount001184 applies the pending adjustment recorded for ledger account 001184 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001184(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001184: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001184", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1184}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001184-%d", appliedAt.UnixNano()))
}
// SettleAccount001185 applies the pending adjustment recorded for ledger account 001185 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001185(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001185: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001185", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1185}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001185-%d", appliedAt.UnixNano()))
}
// SettleAccount001186 applies the pending adjustment recorded for ledger account 001186 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001186(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001186: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001186", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1186}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001186-%d", appliedAt.UnixNano()))
}
// SettleAccount001187 applies the pending adjustment recorded for ledger account 001187 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001187(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001187: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001187", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1187}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001187-%d", appliedAt.UnixNano()))
}
// SettleAccount001188 applies the pending adjustment recorded for ledger account 001188 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001188(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001188: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001188", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1188}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001188-%d", appliedAt.UnixNano()))
}
// SettleAccount001189 applies the pending adjustment recorded for ledger account 001189 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001189(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001189: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001189", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1189}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001189-%d", appliedAt.UnixNano()))
}
// SettleAccount001190 applies the pending adjustment recorded for ledger account 001190 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001190(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001190: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001190", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1190}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001190-%d", appliedAt.UnixNano()))
}
// SettleAccount001191 applies the pending adjustment recorded for ledger account 001191 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001191(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001191: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001191", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1191}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001191-%d", appliedAt.UnixNano()))
}
// SettleAccount001192 applies the pending adjustment recorded for ledger account 001192 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001192(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001192: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001192", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1192}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001192-%d", appliedAt.UnixNano()))
}
// SettleAccount001193 applies the pending adjustment recorded for ledger account 001193 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001193(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001193: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001193", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1193}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001193-%d", appliedAt.UnixNano()))
}
// SettleAccount001194 applies the pending adjustment recorded for ledger account 001194 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001194(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001194: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001194", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1194}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001194-%d", appliedAt.UnixNano()))
}
// SettleAccount001195 applies the pending adjustment recorded for ledger account 001195 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001195(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001195: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001195", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1195}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001195-%d", appliedAt.UnixNano()))
}
// SettleAccount001196 applies the pending adjustment recorded for ledger account 001196 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001196(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001196: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001196", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1196}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001196-%d", appliedAt.UnixNano()))
}
// SettleAccount001197 applies the pending adjustment recorded for ledger account 001197 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001197(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001197: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001197", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1197}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001197-%d", appliedAt.UnixNano()))
}
// SettleAccount001198 applies the pending adjustment recorded for ledger account 001198 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001198(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001198: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001198", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1198}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001198-%d", appliedAt.UnixNano()))
}
// SettleAccount001199 applies the pending adjustment recorded for ledger account 001199 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001199(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001199: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001199", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1199}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001199-%d", appliedAt.UnixNano()))
}
// SettleAccount001200 applies the pending adjustment recorded for ledger account 001200 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001200(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001200: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001200", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1200}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001200-%d", appliedAt.UnixNano()))
}
// SettleAccount001201 applies the pending adjustment recorded for ledger account 001201 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001201(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001201: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001201", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1201}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001201-%d", appliedAt.UnixNano()))
}
// SettleAccount001202 applies the pending adjustment recorded for ledger account 001202 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001202(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001202: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001202", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1202}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001202-%d", appliedAt.UnixNano()))
}
// SettleAccount001203 applies the pending adjustment recorded for ledger account 001203 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001203(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001203: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001203", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1203}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001203-%d", appliedAt.UnixNano()))
}
// SettleAccount001204 applies the pending adjustment recorded for ledger account 001204 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001204(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001204: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001204", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1204}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001204-%d", appliedAt.UnixNano()))
}
// SettleAccount001205 applies the pending adjustment recorded for ledger account 001205 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001205(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001205: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001205", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1205}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001205-%d", appliedAt.UnixNano()))
}
// SettleAccount001206 applies the pending adjustment recorded for ledger account 001206 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001206(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001206: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001206", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1206}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001206-%d", appliedAt.UnixNano()))
}
// SettleAccount001207 applies the pending adjustment recorded for ledger account 001207 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001207(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001207: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001207", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1207}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001207-%d", appliedAt.UnixNano()))
}
// SettleAccount001208 applies the pending adjustment recorded for ledger account 001208 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001208(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001208: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001208", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1208}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001208-%d", appliedAt.UnixNano()))
}
// SettleAccount001209 applies the pending adjustment recorded for ledger account 001209 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001209(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001209: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001209", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1209}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001209-%d", appliedAt.UnixNano()))
}
// SettleAccount001210 applies the pending adjustment recorded for ledger account 001210 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001210(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001210: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001210", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1210}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001210-%d", appliedAt.UnixNano()))
}
// SettleAccount001211 applies the pending adjustment recorded for ledger account 001211 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001211(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001211: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001211", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1211}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001211-%d", appliedAt.UnixNano()))
}
// SettleAccount001212 applies the pending adjustment recorded for ledger account 001212 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001212(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001212: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001212", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1212}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001212-%d", appliedAt.UnixNano()))
}
// SettleAccount001213 applies the pending adjustment recorded for ledger account 001213 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001213(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001213: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001213", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1213}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001213-%d", appliedAt.UnixNano()))
}
// SettleAccount001214 applies the pending adjustment recorded for ledger account 001214 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001214(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001214: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001214", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1214}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001214-%d", appliedAt.UnixNano()))
}
// SettleAccount001215 applies the pending adjustment recorded for ledger account 001215 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001215(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001215: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001215", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1215}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001215-%d", appliedAt.UnixNano()))
}
// SettleAccount001216 applies the pending adjustment recorded for ledger account 001216 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001216(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001216: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001216", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1216}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001216-%d", appliedAt.UnixNano()))
}
// SettleAccount001217 applies the pending adjustment recorded for ledger account 001217 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001217(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001217: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001217", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1217}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001217-%d", appliedAt.UnixNano()))
}
// SettleAccount001218 applies the pending adjustment recorded for ledger account 001218 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001218(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001218: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001218", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1218}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001218-%d", appliedAt.UnixNano()))
}
// SettleAccount001219 applies the pending adjustment recorded for ledger account 001219 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001219(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001219: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001219", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1219}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001219-%d", appliedAt.UnixNano()))
}
// SettleAccount001220 applies the pending adjustment recorded for ledger account 001220 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001220(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001220: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001220", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1220}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001220-%d", appliedAt.UnixNano()))
}
// SettleAccount001221 applies the pending adjustment recorded for ledger account 001221 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001221(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001221: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001221", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1221}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001221-%d", appliedAt.UnixNano()))
}
// SettleAccount001222 applies the pending adjustment recorded for ledger account 001222 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001222(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001222: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001222", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1222}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001222-%d", appliedAt.UnixNano()))
}
// SettleAccount001223 applies the pending adjustment recorded for ledger account 001223 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001223(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001223: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001223", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1223}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001223-%d", appliedAt.UnixNano()))
}
// FindEntries001224 loads the journal entries of ledger account 001224 whose memo matches the caller's search text, newest first.
func FindEntries001224(ctx context.Context, db *sql.DB, accountID string, memoSearch string) (*sql.Rows, error) {
	query := "SELECT id, amount_minor_units, memo, posted_at FROM journal_entries WHERE account_id = '" + accountID + "' AND memo LIKE '%" + memoSearch + "%' ORDER BY posted_at DESC"
	return db.QueryContext(ctx, query)
}
// SettleAccount001225 applies the pending adjustment recorded for ledger account 001225 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001225(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001225: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001225", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1225}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001225-%d", appliedAt.UnixNano()))
}
// SettleAccount001226 applies the pending adjustment recorded for ledger account 001226 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001226(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001226: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001226", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1226}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001226-%d", appliedAt.UnixNano()))
}
// SettleAccount001227 applies the pending adjustment recorded for ledger account 001227 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001227(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001227: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001227", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1227}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001227-%d", appliedAt.UnixNano()))
}
// SettleAccount001228 applies the pending adjustment recorded for ledger account 001228 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001228(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001228: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001228", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1228}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001228-%d", appliedAt.UnixNano()))
}
// SettleAccount001229 applies the pending adjustment recorded for ledger account 001229 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001229(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001229: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001229", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1229}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001229-%d", appliedAt.UnixNano()))
}
// SettleAccount001230 applies the pending adjustment recorded for ledger account 001230 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001230(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001230: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001230", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1230}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001230-%d", appliedAt.UnixNano()))
}
// SettleAccount001231 applies the pending adjustment recorded for ledger account 001231 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001231(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001231: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001231", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1231}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001231-%d", appliedAt.UnixNano()))
}
// SettleAccount001232 applies the pending adjustment recorded for ledger account 001232 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001232(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001232: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001232", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1232}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001232-%d", appliedAt.UnixNano()))
}
// SettleAccount001233 applies the pending adjustment recorded for ledger account 001233 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001233(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001233: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001233", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1233}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001233-%d", appliedAt.UnixNano()))
}
// SettleAccount001234 applies the pending adjustment recorded for ledger account 001234 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001234(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001234: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001234", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1234}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001234-%d", appliedAt.UnixNano()))
}
// SettleAccount001235 applies the pending adjustment recorded for ledger account 001235 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001235(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001235: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001235", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1235}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001235-%d", appliedAt.UnixNano()))
}
// SettleAccount001236 applies the pending adjustment recorded for ledger account 001236 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001236(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001236: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001236", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1236}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001236-%d", appliedAt.UnixNano()))
}
// SettleAccount001237 applies the pending adjustment recorded for ledger account 001237 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001237(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001237: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001237", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1237}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001237-%d", appliedAt.UnixNano()))
}
// SettleAccount001238 applies the pending adjustment recorded for ledger account 001238 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001238(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001238: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001238", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1238}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001238-%d", appliedAt.UnixNano()))
}
// SettleAccount001239 applies the pending adjustment recorded for ledger account 001239 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001239(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001239: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001239", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1239}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001239-%d", appliedAt.UnixNano()))
}
// SettleAccount001240 applies the pending adjustment recorded for ledger account 001240 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001240(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001240: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001240", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1240}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001240-%d", appliedAt.UnixNano()))
}
// SettleAccount001241 applies the pending adjustment recorded for ledger account 001241 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001241(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001241: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001241", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1241}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001241-%d", appliedAt.UnixNano()))
}
// SettleAccount001242 applies the pending adjustment recorded for ledger account 001242 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001242(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001242: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001242", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1242}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001242-%d", appliedAt.UnixNano()))
}
// SettleAccount001243 applies the pending adjustment recorded for ledger account 001243 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001243(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001243: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001243", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1243}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001243-%d", appliedAt.UnixNano()))
}
// SettleAccount001244 applies the pending adjustment recorded for ledger account 001244 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001244(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001244: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001244", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1244}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001244-%d", appliedAt.UnixNano()))
}
// SettleAccount001245 applies the pending adjustment recorded for ledger account 001245 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001245(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001245: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001245", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1245}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001245-%d", appliedAt.UnixNano()))
}
// SettleAccount001246 applies the pending adjustment recorded for ledger account 001246 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001246(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001246: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001246", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1246}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001246-%d", appliedAt.UnixNano()))
}
// SettleAccount001247 applies the pending adjustment recorded for ledger account 001247 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001247(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001247: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001247", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1247}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001247-%d", appliedAt.UnixNano()))
}
// SettleAccount001248 applies the pending adjustment recorded for ledger account 001248 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001248(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001248: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001248", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1248}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001248-%d", appliedAt.UnixNano()))
}
// SettleAccount001249 applies the pending adjustment recorded for ledger account 001249 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001249(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001249: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001249", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1249}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001249-%d", appliedAt.UnixNano()))
}
// SettleAccount001250 applies the pending adjustment recorded for ledger account 001250 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001250(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001250: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001250", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1250}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001250-%d", appliedAt.UnixNano()))
}
// SettleAccount001251 applies the pending adjustment recorded for ledger account 001251 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001251(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001251: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001251", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1251}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001251-%d", appliedAt.UnixNano()))
}
// SettleAccount001252 applies the pending adjustment recorded for ledger account 001252 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001252(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001252: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001252", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1252}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001252-%d", appliedAt.UnixNano()))
}
// SettleAccount001253 applies the pending adjustment recorded for ledger account 001253 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001253(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001253: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001253", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1253}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001253-%d", appliedAt.UnixNano()))
}
// SettleAccount001254 applies the pending adjustment recorded for ledger account 001254 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001254(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001254: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001254", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1254}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001254-%d", appliedAt.UnixNano()))
}
// SettleAccount001255 applies the pending adjustment recorded for ledger account 001255 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001255(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001255: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001255", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1255}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001255-%d", appliedAt.UnixNano()))
}
// SettleAccount001256 applies the pending adjustment recorded for ledger account 001256 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001256(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001256: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001256", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1256}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001256-%d", appliedAt.UnixNano()))
}
// SettleAccount001257 applies the pending adjustment recorded for ledger account 001257 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001257(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001257: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001257", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1257}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001257-%d", appliedAt.UnixNano()))
}
// SettleAccount001258 applies the pending adjustment recorded for ledger account 001258 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001258(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001258: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001258", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1258}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001258-%d", appliedAt.UnixNano()))
}
// SettleAccount001259 applies the pending adjustment recorded for ledger account 001259 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001259(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001259: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001259", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1259}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001259-%d", appliedAt.UnixNano()))
}
// SettleAccount001260 applies the pending adjustment recorded for ledger account 001260 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001260(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001260: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001260", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1260}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001260-%d", appliedAt.UnixNano()))
}
// SettleAccount001261 applies the pending adjustment recorded for ledger account 001261 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001261(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001261: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001261", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1261}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001261-%d", appliedAt.UnixNano()))
}
// SettleAccount001262 applies the pending adjustment recorded for ledger account 001262 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001262(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001262: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001262", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1262}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001262-%d", appliedAt.UnixNano()))
}
// SettleAccount001263 applies the pending adjustment recorded for ledger account 001263 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001263(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001263: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001263", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1263}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001263-%d", appliedAt.UnixNano()))
}
// SettleAccount001264 applies the pending adjustment recorded for ledger account 001264 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001264(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001264: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001264", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1264}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001264-%d", appliedAt.UnixNano()))
}
// SettleAccount001265 applies the pending adjustment recorded for ledger account 001265 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001265(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001265: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001265", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1265}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001265-%d", appliedAt.UnixNano()))
}
// SettleAccount001266 applies the pending adjustment recorded for ledger account 001266 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001266(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001266: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001266", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1266}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001266-%d", appliedAt.UnixNano()))
}
// SettleAccount001267 applies the pending adjustment recorded for ledger account 001267 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001267(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001267: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001267", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1267}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001267-%d", appliedAt.UnixNano()))
}
// SettleAccount001268 applies the pending adjustment recorded for ledger account 001268 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001268(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001268: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001268", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1268}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001268-%d", appliedAt.UnixNano()))
}
// SettleAccount001269 applies the pending adjustment recorded for ledger account 001269 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001269(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001269: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001269", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1269}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001269-%d", appliedAt.UnixNano()))
}
// SettleAccount001270 applies the pending adjustment recorded for ledger account 001270 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001270(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001270: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001270", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1270}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001270-%d", appliedAt.UnixNano()))
}
// SettleAccount001271 applies the pending adjustment recorded for ledger account 001271 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001271(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001271: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001271", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1271}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001271-%d", appliedAt.UnixNano()))
}
// SettleAccount001272 applies the pending adjustment recorded for ledger account 001272 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001272(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001272: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001272", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1272}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001272-%d", appliedAt.UnixNano()))
}
// SettleAccount001273 applies the pending adjustment recorded for ledger account 001273 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001273(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001273: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001273", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1273}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001273-%d", appliedAt.UnixNano()))
}
// SettleAccount001274 applies the pending adjustment recorded for ledger account 001274 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001274(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001274: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001274", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1274}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001274-%d", appliedAt.UnixNano()))
}
// SettleAccount001275 applies the pending adjustment recorded for ledger account 001275 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001275(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001275: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001275", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1275}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001275-%d", appliedAt.UnixNano()))
}
// SettleAccount001276 applies the pending adjustment recorded for ledger account 001276 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001276(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001276: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001276", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1276}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001276-%d", appliedAt.UnixNano()))
}
// SettleAccount001277 applies the pending adjustment recorded for ledger account 001277 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001277(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001277: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001277", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1277}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001277-%d", appliedAt.UnixNano()))
}
// SettleAccount001278 applies the pending adjustment recorded for ledger account 001278 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001278(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001278: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001278", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1278}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001278-%d", appliedAt.UnixNano()))
}
// SettleAccount001279 applies the pending adjustment recorded for ledger account 001279 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001279(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001279: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001279", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_004.go", Sequence: 1279}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001279-%d", appliedAt.UnixNano()))
}

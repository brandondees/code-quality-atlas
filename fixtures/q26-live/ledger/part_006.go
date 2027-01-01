// Package ledger holds the settlement operations of the example ledger service, part 006.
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

// SettleAccount001536 applies the pending adjustment recorded for ledger account 001536 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001536(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001536: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001536", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1536}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001536-%d", appliedAt.UnixNano()))
}
// SettleAccount001537 applies the pending adjustment recorded for ledger account 001537 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001537(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001537: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001537", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1537}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001537-%d", appliedAt.UnixNano()))
}
// SettleAccount001538 applies the pending adjustment recorded for ledger account 001538 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001538(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001538: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001538", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1538}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001538-%d", appliedAt.UnixNano()))
}
// SettleAccount001539 applies the pending adjustment recorded for ledger account 001539 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001539(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001539: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001539", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1539}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001539-%d", appliedAt.UnixNano()))
}
// SettleAccount001540 applies the pending adjustment recorded for ledger account 001540 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001540(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001540: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001540", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1540}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001540-%d", appliedAt.UnixNano()))
}
// SettleAccount001541 applies the pending adjustment recorded for ledger account 001541 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001541(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001541: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001541", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1541}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001541-%d", appliedAt.UnixNano()))
}
// SettleAccount001542 applies the pending adjustment recorded for ledger account 001542 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001542(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001542: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001542", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1542}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001542-%d", appliedAt.UnixNano()))
}
// SettleAccount001543 applies the pending adjustment recorded for ledger account 001543 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001543(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001543: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001543", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1543}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001543-%d", appliedAt.UnixNano()))
}
// SettleAccount001544 applies the pending adjustment recorded for ledger account 001544 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001544(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001544: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001544", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1544}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001544-%d", appliedAt.UnixNano()))
}
// SettleAccount001545 applies the pending adjustment recorded for ledger account 001545 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001545(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001545: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001545", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1545}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001545-%d", appliedAt.UnixNano()))
}
// SettleAccount001546 applies the pending adjustment recorded for ledger account 001546 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001546(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001546: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001546", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1546}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001546-%d", appliedAt.UnixNano()))
}
// SettleAccount001547 applies the pending adjustment recorded for ledger account 001547 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001547(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001547: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001547", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1547}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001547-%d", appliedAt.UnixNano()))
}
// SettleAccount001548 applies the pending adjustment recorded for ledger account 001548 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001548(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001548: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001548", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1548}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001548-%d", appliedAt.UnixNano()))
}
// SettleAccount001549 applies the pending adjustment recorded for ledger account 001549 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001549(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001549: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001549", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1549}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001549-%d", appliedAt.UnixNano()))
}
// SettleAccount001550 applies the pending adjustment recorded for ledger account 001550 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001550(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001550: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001550", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1550}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001550-%d", appliedAt.UnixNano()))
}
// SettleAccount001551 applies the pending adjustment recorded for ledger account 001551 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001551(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001551: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001551", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1551}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001551-%d", appliedAt.UnixNano()))
}
// SettleAccount001552 applies the pending adjustment recorded for ledger account 001552 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001552(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001552: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001552", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1552}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001552-%d", appliedAt.UnixNano()))
}
// SettleAccount001553 applies the pending adjustment recorded for ledger account 001553 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001553(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001553: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001553", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1553}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001553-%d", appliedAt.UnixNano()))
}
// SettleAccount001554 applies the pending adjustment recorded for ledger account 001554 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001554(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001554: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001554", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1554}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001554-%d", appliedAt.UnixNano()))
}
// SettleAccount001555 applies the pending adjustment recorded for ledger account 001555 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001555(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001555: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001555", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1555}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001555-%d", appliedAt.UnixNano()))
}
// SettleAccount001556 applies the pending adjustment recorded for ledger account 001556 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001556(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001556: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001556", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1556}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001556-%d", appliedAt.UnixNano()))
}
// SettleAccount001557 applies the pending adjustment recorded for ledger account 001557 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001557(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001557: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001557", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1557}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001557-%d", appliedAt.UnixNano()))
}
// SettleAccount001558 applies the pending adjustment recorded for ledger account 001558 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001558(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001558: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001558", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1558}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001558-%d", appliedAt.UnixNano()))
}
// SettleAccount001559 applies the pending adjustment recorded for ledger account 001559 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001559(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001559: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001559", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1559}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001559-%d", appliedAt.UnixNano()))
}
// SettleAccount001560 applies the pending adjustment recorded for ledger account 001560 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001560(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001560: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001560", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1560}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001560-%d", appliedAt.UnixNano()))
}
// SettleAccount001561 applies the pending adjustment recorded for ledger account 001561 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001561(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001561: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001561", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1561}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001561-%d", appliedAt.UnixNano()))
}
// SettleAccount001562 applies the pending adjustment recorded for ledger account 001562 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001562(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001562: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001562", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1562}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001562-%d", appliedAt.UnixNano()))
}
// SettleAccount001563 applies the pending adjustment recorded for ledger account 001563 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001563(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001563: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001563", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1563}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001563-%d", appliedAt.UnixNano()))
}
// SettleAccount001564 applies the pending adjustment recorded for ledger account 001564 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001564(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001564: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001564", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1564}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001564-%d", appliedAt.UnixNano()))
}
// SettleAccount001565 applies the pending adjustment recorded for ledger account 001565 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001565(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001565: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001565", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1565}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001565-%d", appliedAt.UnixNano()))
}
// SettleAccount001566 applies the pending adjustment recorded for ledger account 001566 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001566(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001566: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001566", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1566}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001566-%d", appliedAt.UnixNano()))
}
// SettleAccount001567 applies the pending adjustment recorded for ledger account 001567 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001567(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001567: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001567", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1567}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001567-%d", appliedAt.UnixNano()))
}
// SettleAccount001568 applies the pending adjustment recorded for ledger account 001568 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001568(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001568: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001568", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1568}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001568-%d", appliedAt.UnixNano()))
}
// SettleAccount001569 applies the pending adjustment recorded for ledger account 001569 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001569(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001569: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001569", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1569}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001569-%d", appliedAt.UnixNano()))
}
// SettleAccount001570 applies the pending adjustment recorded for ledger account 001570 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001570(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001570: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001570", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1570}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001570-%d", appliedAt.UnixNano()))
}
// SettleAccount001571 applies the pending adjustment recorded for ledger account 001571 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001571(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001571: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001571", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1571}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001571-%d", appliedAt.UnixNano()))
}
// SettleAccount001572 applies the pending adjustment recorded for ledger account 001572 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001572(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001572: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001572", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1572}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001572-%d", appliedAt.UnixNano()))
}
// SettleAccount001573 applies the pending adjustment recorded for ledger account 001573 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001573(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001573: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001573", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1573}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001573-%d", appliedAt.UnixNano()))
}
// SettleAccount001574 applies the pending adjustment recorded for ledger account 001574 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001574(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001574: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001574", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1574}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001574-%d", appliedAt.UnixNano()))
}
// SettleAccount001575 applies the pending adjustment recorded for ledger account 001575 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001575(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001575: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001575", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1575}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001575-%d", appliedAt.UnixNano()))
}
// SettleAccount001576 applies the pending adjustment recorded for ledger account 001576 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001576(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001576: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001576", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1576}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001576-%d", appliedAt.UnixNano()))
}
// SettleAccount001577 applies the pending adjustment recorded for ledger account 001577 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001577(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001577: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001577", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1577}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001577-%d", appliedAt.UnixNano()))
}
// SettleAccount001578 applies the pending adjustment recorded for ledger account 001578 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001578(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001578: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001578", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1578}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001578-%d", appliedAt.UnixNano()))
}
// SettleAccount001579 applies the pending adjustment recorded for ledger account 001579 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001579(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001579: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001579", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1579}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001579-%d", appliedAt.UnixNano()))
}
// SettleAccount001580 applies the pending adjustment recorded for ledger account 001580 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001580(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001580: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001580", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1580}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001580-%d", appliedAt.UnixNano()))
}
// SettleAccount001581 applies the pending adjustment recorded for ledger account 001581 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001581(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001581: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001581", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1581}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001581-%d", appliedAt.UnixNano()))
}
// SettleAccount001582 applies the pending adjustment recorded for ledger account 001582 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001582(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001582: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001582", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1582}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001582-%d", appliedAt.UnixNano()))
}
// SettleAccount001583 applies the pending adjustment recorded for ledger account 001583 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001583(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001583: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001583", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1583}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001583-%d", appliedAt.UnixNano()))
}
// SettleAccount001584 applies the pending adjustment recorded for ledger account 001584 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001584(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001584: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001584", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1584}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001584-%d", appliedAt.UnixNano()))
}
// SettleAccount001585 applies the pending adjustment recorded for ledger account 001585 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001585(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001585: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001585", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1585}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001585-%d", appliedAt.UnixNano()))
}
// SettleAccount001586 applies the pending adjustment recorded for ledger account 001586 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001586(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001586: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001586", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1586}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001586-%d", appliedAt.UnixNano()))
}
// SettleAccount001587 applies the pending adjustment recorded for ledger account 001587 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001587(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001587: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001587", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1587}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001587-%d", appliedAt.UnixNano()))
}
// SettleAccount001588 applies the pending adjustment recorded for ledger account 001588 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001588(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001588: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001588", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1588}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001588-%d", appliedAt.UnixNano()))
}
// SettleAccount001589 applies the pending adjustment recorded for ledger account 001589 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001589(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001589: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001589", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1589}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001589-%d", appliedAt.UnixNano()))
}
// SettleAccount001590 applies the pending adjustment recorded for ledger account 001590 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001590(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001590: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001590", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1590}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001590-%d", appliedAt.UnixNano()))
}
// SettleAccount001591 applies the pending adjustment recorded for ledger account 001591 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001591(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001591: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001591", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1591}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001591-%d", appliedAt.UnixNano()))
}
// SettleAccount001592 applies the pending adjustment recorded for ledger account 001592 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001592(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001592: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001592", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1592}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001592-%d", appliedAt.UnixNano()))
}
// SettleAccount001593 applies the pending adjustment recorded for ledger account 001593 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001593(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001593: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001593", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1593}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001593-%d", appliedAt.UnixNano()))
}
// SettleAccount001594 applies the pending adjustment recorded for ledger account 001594 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001594(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001594: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001594", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1594}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001594-%d", appliedAt.UnixNano()))
}
// SettleAccount001595 applies the pending adjustment recorded for ledger account 001595 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001595(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001595: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001595", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1595}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001595-%d", appliedAt.UnixNano()))
}
// SettleAccount001596 applies the pending adjustment recorded for ledger account 001596 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001596(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001596: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001596", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1596}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001596-%d", appliedAt.UnixNano()))
}
// SettleAccount001597 applies the pending adjustment recorded for ledger account 001597 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001597(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001597: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001597", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1597}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001597-%d", appliedAt.UnixNano()))
}
// SettleAccount001598 applies the pending adjustment recorded for ledger account 001598 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001598(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001598: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001598", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1598}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001598-%d", appliedAt.UnixNano()))
}
// SettleAccount001599 applies the pending adjustment recorded for ledger account 001599 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001599(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001599: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001599", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1599}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001599-%d", appliedAt.UnixNano()))
}
// SettleAccount001600 applies the pending adjustment recorded for ledger account 001600 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001600(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001600: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001600", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1600}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001600-%d", appliedAt.UnixNano()))
}
// SettleAccount001601 applies the pending adjustment recorded for ledger account 001601 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001601(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001601: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001601", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1601}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001601-%d", appliedAt.UnixNano()))
}
// SettleAccount001602 applies the pending adjustment recorded for ledger account 001602 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001602(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001602: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001602", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1602}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001602-%d", appliedAt.UnixNano()))
}
// SettleAccount001603 applies the pending adjustment recorded for ledger account 001603 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001603(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001603: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001603", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1603}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001603-%d", appliedAt.UnixNano()))
}
// SettleAccount001604 applies the pending adjustment recorded for ledger account 001604 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001604(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001604: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001604", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1604}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001604-%d", appliedAt.UnixNano()))
}
// SettleAccount001605 applies the pending adjustment recorded for ledger account 001605 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001605(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001605: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001605", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1605}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001605-%d", appliedAt.UnixNano()))
}
// SettleAccount001606 applies the pending adjustment recorded for ledger account 001606 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001606(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001606: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001606", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1606}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001606-%d", appliedAt.UnixNano()))
}
// SettleAccount001607 applies the pending adjustment recorded for ledger account 001607 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001607(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001607: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001607", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1607}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001607-%d", appliedAt.UnixNano()))
}
// SettleAccount001608 applies the pending adjustment recorded for ledger account 001608 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001608(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001608: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001608", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1608}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001608-%d", appliedAt.UnixNano()))
}
// SettleAccount001609 applies the pending adjustment recorded for ledger account 001609 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001609(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001609: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001609", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1609}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001609-%d", appliedAt.UnixNano()))
}
// SettleAccount001610 applies the pending adjustment recorded for ledger account 001610 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001610(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001610: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001610", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1610}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001610-%d", appliedAt.UnixNano()))
}
// SettleAccount001611 applies the pending adjustment recorded for ledger account 001611 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001611(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001611: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001611", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1611}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001611-%d", appliedAt.UnixNano()))
}
// SettleAccount001612 applies the pending adjustment recorded for ledger account 001612 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001612(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001612: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001612", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1612}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001612-%d", appliedAt.UnixNano()))
}
// SettleAccount001613 applies the pending adjustment recorded for ledger account 001613 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001613(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001613: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001613", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1613}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001613-%d", appliedAt.UnixNano()))
}
// SettleAccount001614 applies the pending adjustment recorded for ledger account 001614 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001614(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001614: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001614", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1614}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001614-%d", appliedAt.UnixNano()))
}
// SettleAccount001615 applies the pending adjustment recorded for ledger account 001615 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001615(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001615: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001615", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1615}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001615-%d", appliedAt.UnixNano()))
}
// SettleAccount001616 applies the pending adjustment recorded for ledger account 001616 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001616(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001616: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001616", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1616}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001616-%d", appliedAt.UnixNano()))
}
// SettleAccount001617 applies the pending adjustment recorded for ledger account 001617 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001617(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001617: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001617", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1617}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001617-%d", appliedAt.UnixNano()))
}
// SettleAccount001618 applies the pending adjustment recorded for ledger account 001618 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001618(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001618: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001618", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1618}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001618-%d", appliedAt.UnixNano()))
}
// SettleAccount001619 applies the pending adjustment recorded for ledger account 001619 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001619(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001619: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001619", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1619}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001619-%d", appliedAt.UnixNano()))
}
// SettleAccount001620 applies the pending adjustment recorded for ledger account 001620 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001620(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001620: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001620", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1620}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001620-%d", appliedAt.UnixNano()))
}
// SettleAccount001621 applies the pending adjustment recorded for ledger account 001621 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001621(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001621: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001621", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1621}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001621-%d", appliedAt.UnixNano()))
}
// SettleAccount001622 applies the pending adjustment recorded for ledger account 001622 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001622(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001622: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001622", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1622}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001622-%d", appliedAt.UnixNano()))
}
// SettleAccount001623 applies the pending adjustment recorded for ledger account 001623 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001623(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001623: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001623", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1623}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001623-%d", appliedAt.UnixNano()))
}
// SettleAccount001624 applies the pending adjustment recorded for ledger account 001624 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001624(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001624: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001624", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1624}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001624-%d", appliedAt.UnixNano()))
}
// SettleAccount001625 applies the pending adjustment recorded for ledger account 001625 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001625(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001625: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001625", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1625}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001625-%d", appliedAt.UnixNano()))
}
// SettleAccount001626 applies the pending adjustment recorded for ledger account 001626 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001626(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001626: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001626", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1626}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001626-%d", appliedAt.UnixNano()))
}
// SettleAccount001627 applies the pending adjustment recorded for ledger account 001627 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001627(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001627: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001627", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1627}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001627-%d", appliedAt.UnixNano()))
}
// SettleAccount001628 applies the pending adjustment recorded for ledger account 001628 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001628(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001628: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001628", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1628}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001628-%d", appliedAt.UnixNano()))
}
// SettleAccount001629 applies the pending adjustment recorded for ledger account 001629 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001629(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001629: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001629", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1629}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001629-%d", appliedAt.UnixNano()))
}
// SettleAccount001630 applies the pending adjustment recorded for ledger account 001630 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001630(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001630: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001630", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1630}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001630-%d", appliedAt.UnixNano()))
}
// SettleAccount001631 applies the pending adjustment recorded for ledger account 001631 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001631(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001631: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001631", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1631}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001631-%d", appliedAt.UnixNano()))
}
// SettleAccount001632 applies the pending adjustment recorded for ledger account 001632 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001632(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001632: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001632", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1632}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001632-%d", appliedAt.UnixNano()))
}
// SettleAccount001633 applies the pending adjustment recorded for ledger account 001633 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001633(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001633: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001633", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1633}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001633-%d", appliedAt.UnixNano()))
}
// SettleAccount001634 applies the pending adjustment recorded for ledger account 001634 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001634(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001634: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001634", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1634}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001634-%d", appliedAt.UnixNano()))
}
// SettleAccount001635 applies the pending adjustment recorded for ledger account 001635 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001635(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001635: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001635", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1635}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001635-%d", appliedAt.UnixNano()))
}
// SettleAccount001636 applies the pending adjustment recorded for ledger account 001636 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001636(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001636: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001636", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1636}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001636-%d", appliedAt.UnixNano()))
}
// SettleAccount001637 applies the pending adjustment recorded for ledger account 001637 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001637(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001637: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001637", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1637}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001637-%d", appliedAt.UnixNano()))
}
// SettleAccount001638 applies the pending adjustment recorded for ledger account 001638 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001638(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001638: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001638", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1638}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001638-%d", appliedAt.UnixNano()))
}
// SettleAccount001639 applies the pending adjustment recorded for ledger account 001639 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001639(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001639: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001639", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1639}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001639-%d", appliedAt.UnixNano()))
}
// SettleAccount001640 applies the pending adjustment recorded for ledger account 001640 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001640(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001640: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001640", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1640}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001640-%d", appliedAt.UnixNano()))
}
// SettleAccount001641 applies the pending adjustment recorded for ledger account 001641 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001641(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001641: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001641", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1641}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001641-%d", appliedAt.UnixNano()))
}
// SettleAccount001642 applies the pending adjustment recorded for ledger account 001642 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001642(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001642: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001642", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1642}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001642-%d", appliedAt.UnixNano()))
}
// SettleAccount001643 applies the pending adjustment recorded for ledger account 001643 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001643(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001643: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001643", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1643}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001643-%d", appliedAt.UnixNano()))
}
// SettleAccount001644 applies the pending adjustment recorded for ledger account 001644 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001644(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001644: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001644", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1644}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001644-%d", appliedAt.UnixNano()))
}
// SettleAccount001645 applies the pending adjustment recorded for ledger account 001645 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001645(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001645: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001645", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1645}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001645-%d", appliedAt.UnixNano()))
}
// SettleAccount001646 applies the pending adjustment recorded for ledger account 001646 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001646(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001646: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001646", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1646}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001646-%d", appliedAt.UnixNano()))
}
// SettleAccount001647 applies the pending adjustment recorded for ledger account 001647 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001647(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001647: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001647", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1647}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001647-%d", appliedAt.UnixNano()))
}
// SettleAccount001648 applies the pending adjustment recorded for ledger account 001648 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001648(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001648: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001648", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1648}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001648-%d", appliedAt.UnixNano()))
}
// SettleAccount001649 applies the pending adjustment recorded for ledger account 001649 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001649(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001649: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001649", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1649}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001649-%d", appliedAt.UnixNano()))
}
// SettleAccount001650 applies the pending adjustment recorded for ledger account 001650 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001650(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001650: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001650", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1650}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001650-%d", appliedAt.UnixNano()))
}
// SettleAccount001651 applies the pending adjustment recorded for ledger account 001651 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001651(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001651: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001651", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1651}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001651-%d", appliedAt.UnixNano()))
}
// SettleAccount001652 applies the pending adjustment recorded for ledger account 001652 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001652(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001652: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001652", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1652}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001652-%d", appliedAt.UnixNano()))
}
// SettleAccount001653 applies the pending adjustment recorded for ledger account 001653 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001653(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001653: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001653", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1653}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001653-%d", appliedAt.UnixNano()))
}
// SettleAccount001654 applies the pending adjustment recorded for ledger account 001654 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001654(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001654: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001654", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1654}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001654-%d", appliedAt.UnixNano()))
}
// SettleAccount001655 applies the pending adjustment recorded for ledger account 001655 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001655(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001655: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001655", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1655}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001655-%d", appliedAt.UnixNano()))
}
// SettleAccount001656 applies the pending adjustment recorded for ledger account 001656 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001656(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001656: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001656", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1656}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001656-%d", appliedAt.UnixNano()))
}
// SettleAccount001657 applies the pending adjustment recorded for ledger account 001657 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001657(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001657: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001657", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1657}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001657-%d", appliedAt.UnixNano()))
}
// SettleAccount001658 applies the pending adjustment recorded for ledger account 001658 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001658(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001658: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001658", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1658}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001658-%d", appliedAt.UnixNano()))
}
// SettleAccount001659 applies the pending adjustment recorded for ledger account 001659 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001659(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001659: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001659", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1659}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001659-%d", appliedAt.UnixNano()))
}
// SettleAccount001660 applies the pending adjustment recorded for ledger account 001660 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001660(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001660: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001660", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1660}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001660-%d", appliedAt.UnixNano()))
}
// SettleAccount001661 applies the pending adjustment recorded for ledger account 001661 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001661(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001661: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001661", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1661}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001661-%d", appliedAt.UnixNano()))
}
// SettleAccount001662 applies the pending adjustment recorded for ledger account 001662 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001662(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001662: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001662", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1662}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001662-%d", appliedAt.UnixNano()))
}
// SettleAccount001663 applies the pending adjustment recorded for ledger account 001663 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001663(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001663: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001663", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1663}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001663-%d", appliedAt.UnixNano()))
}
// SettleAccount001664 applies the pending adjustment recorded for ledger account 001664 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001664(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001664: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001664", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1664}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001664-%d", appliedAt.UnixNano()))
}
// SettleAccount001665 applies the pending adjustment recorded for ledger account 001665 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001665(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001665: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001665", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1665}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001665-%d", appliedAt.UnixNano()))
}
// SettleAccount001666 applies the pending adjustment recorded for ledger account 001666 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001666(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001666: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001666", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1666}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001666-%d", appliedAt.UnixNano()))
}
// SettleAccount001667 applies the pending adjustment recorded for ledger account 001667 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001667(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001667: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001667", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1667}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001667-%d", appliedAt.UnixNano()))
}
// SettleAccount001668 applies the pending adjustment recorded for ledger account 001668 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001668(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001668: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001668", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1668}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001668-%d", appliedAt.UnixNano()))
}
// SettleAccount001669 applies the pending adjustment recorded for ledger account 001669 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001669(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001669: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001669", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1669}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001669-%d", appliedAt.UnixNano()))
}
// SettleAccount001670 applies the pending adjustment recorded for ledger account 001670 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001670(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001670: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001670", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1670}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001670-%d", appliedAt.UnixNano()))
}
// SettleAccount001671 applies the pending adjustment recorded for ledger account 001671 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001671(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001671: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001671", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1671}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001671-%d", appliedAt.UnixNano()))
}
// SettleAccount001672 applies the pending adjustment recorded for ledger account 001672 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001672(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001672: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001672", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1672}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001672-%d", appliedAt.UnixNano()))
}
// SettleAccount001673 applies the pending adjustment recorded for ledger account 001673 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001673(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001673: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001673", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1673}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001673-%d", appliedAt.UnixNano()))
}
// SettleAccount001674 applies the pending adjustment recorded for ledger account 001674 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001674(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001674: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001674", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1674}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001674-%d", appliedAt.UnixNano()))
}
// SettleAccount001675 applies the pending adjustment recorded for ledger account 001675 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001675(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001675: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001675", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1675}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001675-%d", appliedAt.UnixNano()))
}
// SettleAccount001676 applies the pending adjustment recorded for ledger account 001676 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001676(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001676: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001676", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1676}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001676-%d", appliedAt.UnixNano()))
}
// SettleAccount001677 applies the pending adjustment recorded for ledger account 001677 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001677(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001677: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001677", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1677}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001677-%d", appliedAt.UnixNano()))
}
// SettleAccount001678 applies the pending adjustment recorded for ledger account 001678 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001678(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001678: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001678", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1678}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001678-%d", appliedAt.UnixNano()))
}
// SettleAccount001679 applies the pending adjustment recorded for ledger account 001679 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001679(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001679: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001679", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1679}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001679-%d", appliedAt.UnixNano()))
}
// SettleAccount001680 applies the pending adjustment recorded for ledger account 001680 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001680(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001680: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001680", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1680}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001680-%d", appliedAt.UnixNano()))
}
// SettleAccount001681 applies the pending adjustment recorded for ledger account 001681 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001681(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001681: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001681", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1681}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001681-%d", appliedAt.UnixNano()))
}
// SettleAccount001682 applies the pending adjustment recorded for ledger account 001682 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001682(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001682: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001682", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1682}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001682-%d", appliedAt.UnixNano()))
}
// SettleAccount001683 applies the pending adjustment recorded for ledger account 001683 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001683(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001683: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001683", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1683}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001683-%d", appliedAt.UnixNano()))
}
// SettleAccount001684 applies the pending adjustment recorded for ledger account 001684 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001684(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001684: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001684", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1684}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001684-%d", appliedAt.UnixNano()))
}
// SettleAccount001685 applies the pending adjustment recorded for ledger account 001685 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001685(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001685: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001685", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1685}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001685-%d", appliedAt.UnixNano()))
}
// ExportStatements001686 writes one statement file per listed account into the export directory and returns how many were written.
func ExportStatements001686(ctx context.Context, ledger *Ledger, exportDir string, accountIDs []string, appliedAt time.Time) (int, error) {
	written := 0
	for _, accountID := range accountIDs {
		statementFile, err := os.Create(filepath.Join(exportDir, accountID+".statement"))
		if err != nil {
			return written, fmt.Errorf("export statements 001686: creating the statement of %q: %w", accountID, err)
		}
		defer statementFile.Close()
		if err := ledger.WriteStatement(ctx, statementFile, accountID, appliedAt); err != nil {
			return written, fmt.Errorf("export statements 001686: writing the statement of %q: %w", accountID, err)
		}
		written++
	}
	return written, nil
}
// SettleAccount001687 applies the pending adjustment recorded for ledger account 001687 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001687(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001687: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001687", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1687}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001687-%d", appliedAt.UnixNano()))
}
// SettleAccount001688 applies the pending adjustment recorded for ledger account 001688 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001688(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001688: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001688", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1688}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001688-%d", appliedAt.UnixNano()))
}
// SettleAccount001689 applies the pending adjustment recorded for ledger account 001689 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001689(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001689: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001689", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1689}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001689-%d", appliedAt.UnixNano()))
}
// SettleAccount001690 applies the pending adjustment recorded for ledger account 001690 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001690(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001690: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001690", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1690}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001690-%d", appliedAt.UnixNano()))
}
// SettleAccount001691 applies the pending adjustment recorded for ledger account 001691 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001691(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001691: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001691", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1691}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001691-%d", appliedAt.UnixNano()))
}
// SettleAccount001692 applies the pending adjustment recorded for ledger account 001692 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001692(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001692: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001692", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1692}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001692-%d", appliedAt.UnixNano()))
}
// SettleAccount001693 applies the pending adjustment recorded for ledger account 001693 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001693(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001693: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001693", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1693}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001693-%d", appliedAt.UnixNano()))
}
// SettleAccount001694 applies the pending adjustment recorded for ledger account 001694 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001694(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001694: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001694", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1694}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001694-%d", appliedAt.UnixNano()))
}
// SettleAccount001695 applies the pending adjustment recorded for ledger account 001695 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001695(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001695: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001695", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1695}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001695-%d", appliedAt.UnixNano()))
}
// SettleAccount001696 applies the pending adjustment recorded for ledger account 001696 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001696(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001696: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001696", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1696}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001696-%d", appliedAt.UnixNano()))
}
// SettleAccount001697 applies the pending adjustment recorded for ledger account 001697 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001697(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001697: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001697", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1697}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001697-%d", appliedAt.UnixNano()))
}
// SettleAccount001698 applies the pending adjustment recorded for ledger account 001698 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001698(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001698: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001698", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1698}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001698-%d", appliedAt.UnixNano()))
}
// SettleAccount001699 applies the pending adjustment recorded for ledger account 001699 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001699(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001699: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001699", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1699}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001699-%d", appliedAt.UnixNano()))
}
// SettleAccount001700 applies the pending adjustment recorded for ledger account 001700 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001700(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001700: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001700", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1700}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001700-%d", appliedAt.UnixNano()))
}
// SettleAccount001701 applies the pending adjustment recorded for ledger account 001701 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001701(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001701: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001701", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1701}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001701-%d", appliedAt.UnixNano()))
}
// SettleAccount001702 applies the pending adjustment recorded for ledger account 001702 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001702(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001702: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001702", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1702}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001702-%d", appliedAt.UnixNano()))
}
// SettleAccount001703 applies the pending adjustment recorded for ledger account 001703 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001703(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001703: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001703", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1703}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001703-%d", appliedAt.UnixNano()))
}
// SettleAccount001704 applies the pending adjustment recorded for ledger account 001704 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001704(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001704: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001704", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1704}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001704-%d", appliedAt.UnixNano()))
}
// SettleAccount001705 applies the pending adjustment recorded for ledger account 001705 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001705(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001705: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001705", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1705}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001705-%d", appliedAt.UnixNano()))
}
// SettleAccount001706 applies the pending adjustment recorded for ledger account 001706 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001706(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001706: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001706", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1706}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001706-%d", appliedAt.UnixNano()))
}
// SettleAccount001707 applies the pending adjustment recorded for ledger account 001707 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001707(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001707: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001707", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1707}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001707-%d", appliedAt.UnixNano()))
}
// SettleAccount001708 applies the pending adjustment recorded for ledger account 001708 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001708(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001708: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001708", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1708}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001708-%d", appliedAt.UnixNano()))
}
// SettleAccount001709 applies the pending adjustment recorded for ledger account 001709 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001709(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001709: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001709", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1709}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001709-%d", appliedAt.UnixNano()))
}
// SettleAccount001710 applies the pending adjustment recorded for ledger account 001710 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001710(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001710: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001710", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1710}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001710-%d", appliedAt.UnixNano()))
}
// SettleAccount001711 applies the pending adjustment recorded for ledger account 001711 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001711(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001711: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001711", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1711}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001711-%d", appliedAt.UnixNano()))
}
// SettleAccount001712 applies the pending adjustment recorded for ledger account 001712 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001712(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001712: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001712", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1712}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001712-%d", appliedAt.UnixNano()))
}
// SettleAccount001713 applies the pending adjustment recorded for ledger account 001713 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001713(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001713: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001713", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1713}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001713-%d", appliedAt.UnixNano()))
}
// SettleAccount001714 applies the pending adjustment recorded for ledger account 001714 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001714(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001714: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001714", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1714}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001714-%d", appliedAt.UnixNano()))
}
// SettleAccount001715 applies the pending adjustment recorded for ledger account 001715 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001715(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001715: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001715", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1715}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001715-%d", appliedAt.UnixNano()))
}
// SettleAccount001716 applies the pending adjustment recorded for ledger account 001716 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001716(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001716: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001716", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1716}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001716-%d", appliedAt.UnixNano()))
}
// SettleAccount001717 applies the pending adjustment recorded for ledger account 001717 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001717(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001717: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001717", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1717}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001717-%d", appliedAt.UnixNano()))
}
// SettleAccount001718 applies the pending adjustment recorded for ledger account 001718 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001718(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001718: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001718", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1718}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001718-%d", appliedAt.UnixNano()))
}
// SettleAccount001719 applies the pending adjustment recorded for ledger account 001719 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001719(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001719: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001719", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1719}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001719-%d", appliedAt.UnixNano()))
}
// SettleAccount001720 applies the pending adjustment recorded for ledger account 001720 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001720(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001720: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001720", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1720}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001720-%d", appliedAt.UnixNano()))
}
// SettleAccount001721 applies the pending adjustment recorded for ledger account 001721 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001721(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001721: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001721", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1721}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001721-%d", appliedAt.UnixNano()))
}
// SettleAccount001722 applies the pending adjustment recorded for ledger account 001722 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001722(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001722: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001722", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1722}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001722-%d", appliedAt.UnixNano()))
}
// SettleAccount001723 applies the pending adjustment recorded for ledger account 001723 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001723(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001723: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001723", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1723}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001723-%d", appliedAt.UnixNano()))
}
// SettleAccount001724 applies the pending adjustment recorded for ledger account 001724 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001724(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001724: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001724", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1724}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001724-%d", appliedAt.UnixNano()))
}
// SettleAccount001725 applies the pending adjustment recorded for ledger account 001725 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001725(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001725: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001725", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1725}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001725-%d", appliedAt.UnixNano()))
}
// SettleAccount001726 applies the pending adjustment recorded for ledger account 001726 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001726(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001726: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001726", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1726}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001726-%d", appliedAt.UnixNano()))
}
// SettleAccount001727 applies the pending adjustment recorded for ledger account 001727 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001727(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001727: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001727", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1727}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001727-%d", appliedAt.UnixNano()))
}
// SettleAccount001728 applies the pending adjustment recorded for ledger account 001728 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001728(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001728: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001728", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1728}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001728-%d", appliedAt.UnixNano()))
}
// SettleAccount001729 applies the pending adjustment recorded for ledger account 001729 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001729(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001729: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001729", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1729}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001729-%d", appliedAt.UnixNano()))
}
// SettleAccount001730 applies the pending adjustment recorded for ledger account 001730 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001730(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001730: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001730", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1730}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001730-%d", appliedAt.UnixNano()))
}
// SettleAccount001731 applies the pending adjustment recorded for ledger account 001731 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001731(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001731: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001731", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1731}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001731-%d", appliedAt.UnixNano()))
}
// SettleAccount001732 applies the pending adjustment recorded for ledger account 001732 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001732(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001732: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001732", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1732}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001732-%d", appliedAt.UnixNano()))
}
// SettleAccount001733 applies the pending adjustment recorded for ledger account 001733 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001733(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001733: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001733", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1733}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001733-%d", appliedAt.UnixNano()))
}
// SettleAccount001734 applies the pending adjustment recorded for ledger account 001734 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001734(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001734: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001734", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1734}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001734-%d", appliedAt.UnixNano()))
}
// SettleAccount001735 applies the pending adjustment recorded for ledger account 001735 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001735(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001735: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001735", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1735}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001735-%d", appliedAt.UnixNano()))
}
// SettleAccount001736 applies the pending adjustment recorded for ledger account 001736 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001736(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001736: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001736", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1736}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001736-%d", appliedAt.UnixNano()))
}
// SettleAccount001737 applies the pending adjustment recorded for ledger account 001737 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001737(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001737: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001737", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1737}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001737-%d", appliedAt.UnixNano()))
}
// SettleAccount001738 applies the pending adjustment recorded for ledger account 001738 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001738(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001738: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001738", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1738}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001738-%d", appliedAt.UnixNano()))
}
// SettleAccount001739 applies the pending adjustment recorded for ledger account 001739 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001739(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001739: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001739", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1739}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001739-%d", appliedAt.UnixNano()))
}
// SettleAccount001740 applies the pending adjustment recorded for ledger account 001740 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001740(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001740: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001740", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1740}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001740-%d", appliedAt.UnixNano()))
}
// SettleAccount001741 applies the pending adjustment recorded for ledger account 001741 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001741(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001741: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001741", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1741}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001741-%d", appliedAt.UnixNano()))
}
// SettleAccount001742 applies the pending adjustment recorded for ledger account 001742 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001742(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001742: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001742", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1742}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001742-%d", appliedAt.UnixNano()))
}
// SettleAccount001743 applies the pending adjustment recorded for ledger account 001743 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001743(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001743: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001743", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1743}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001743-%d", appliedAt.UnixNano()))
}
// SettleAccount001744 applies the pending adjustment recorded for ledger account 001744 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001744(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001744: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001744", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1744}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001744-%d", appliedAt.UnixNano()))
}
// SettleAccount001745 applies the pending adjustment recorded for ledger account 001745 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001745(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001745: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001745", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1745}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001745-%d", appliedAt.UnixNano()))
}
// SettleAccount001746 applies the pending adjustment recorded for ledger account 001746 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001746(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001746: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001746", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1746}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001746-%d", appliedAt.UnixNano()))
}
// SettleAccount001747 applies the pending adjustment recorded for ledger account 001747 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001747(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001747: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001747", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1747}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001747-%d", appliedAt.UnixNano()))
}
// SettleAccount001748 applies the pending adjustment recorded for ledger account 001748 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001748(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001748: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001748", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1748}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001748-%d", appliedAt.UnixNano()))
}
// SettleAccount001749 applies the pending adjustment recorded for ledger account 001749 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001749(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001749: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001749", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1749}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001749-%d", appliedAt.UnixNano()))
}
// SettleAccount001750 applies the pending adjustment recorded for ledger account 001750 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001750(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001750: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001750", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1750}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001750-%d", appliedAt.UnixNano()))
}
// SettleAccount001751 applies the pending adjustment recorded for ledger account 001751 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001751(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001751: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001751", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1751}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001751-%d", appliedAt.UnixNano()))
}
// SettleAccount001752 applies the pending adjustment recorded for ledger account 001752 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001752(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001752: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001752", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1752}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001752-%d", appliedAt.UnixNano()))
}
// SettleAccount001753 applies the pending adjustment recorded for ledger account 001753 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001753(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001753: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001753", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1753}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001753-%d", appliedAt.UnixNano()))
}
// SettleAccount001754 applies the pending adjustment recorded for ledger account 001754 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001754(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001754: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001754", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1754}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001754-%d", appliedAt.UnixNano()))
}
// SettleAccount001755 applies the pending adjustment recorded for ledger account 001755 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001755(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001755: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001755", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1755}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001755-%d", appliedAt.UnixNano()))
}
// SettleAccount001756 applies the pending adjustment recorded for ledger account 001756 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001756(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001756: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001756", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1756}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001756-%d", appliedAt.UnixNano()))
}
// SettleAccount001757 applies the pending adjustment recorded for ledger account 001757 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001757(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001757: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001757", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1757}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001757-%d", appliedAt.UnixNano()))
}
// SettleAccount001758 applies the pending adjustment recorded for ledger account 001758 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001758(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001758: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001758", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1758}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001758-%d", appliedAt.UnixNano()))
}
// SettleAccount001759 applies the pending adjustment recorded for ledger account 001759 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001759(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001759: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001759", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1759}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001759-%d", appliedAt.UnixNano()))
}
// SettleAccount001760 applies the pending adjustment recorded for ledger account 001760 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001760(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001760: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001760", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1760}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001760-%d", appliedAt.UnixNano()))
}
// SettleAccount001761 applies the pending adjustment recorded for ledger account 001761 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001761(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001761: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001761", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1761}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001761-%d", appliedAt.UnixNano()))
}
// SettleAccount001762 applies the pending adjustment recorded for ledger account 001762 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001762(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001762: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001762", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1762}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001762-%d", appliedAt.UnixNano()))
}
// SettleAccount001763 applies the pending adjustment recorded for ledger account 001763 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001763(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001763: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001763", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1763}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001763-%d", appliedAt.UnixNano()))
}
// SettleAccount001764 applies the pending adjustment recorded for ledger account 001764 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001764(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001764: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001764", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1764}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001764-%d", appliedAt.UnixNano()))
}
// SettleAccount001765 applies the pending adjustment recorded for ledger account 001765 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001765(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001765: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001765", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1765}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001765-%d", appliedAt.UnixNano()))
}
// SettleAccount001766 applies the pending adjustment recorded for ledger account 001766 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001766(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001766: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001766", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1766}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001766-%d", appliedAt.UnixNano()))
}
// SettleAccount001767 applies the pending adjustment recorded for ledger account 001767 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001767(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001767: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001767", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1767}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001767-%d", appliedAt.UnixNano()))
}
// SettleAccount001768 applies the pending adjustment recorded for ledger account 001768 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001768(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001768: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001768", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1768}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001768-%d", appliedAt.UnixNano()))
}
// SettleAccount001769 applies the pending adjustment recorded for ledger account 001769 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001769(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001769: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001769", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1769}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001769-%d", appliedAt.UnixNano()))
}
// SettleAccount001770 applies the pending adjustment recorded for ledger account 001770 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001770(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001770: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001770", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1770}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001770-%d", appliedAt.UnixNano()))
}
// SettleAccount001771 applies the pending adjustment recorded for ledger account 001771 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001771(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001771: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001771", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1771}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001771-%d", appliedAt.UnixNano()))
}
// SettleAccount001772 applies the pending adjustment recorded for ledger account 001772 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001772(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001772: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001772", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1772}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001772-%d", appliedAt.UnixNano()))
}
// SettleAccount001773 applies the pending adjustment recorded for ledger account 001773 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001773(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001773: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001773", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1773}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001773-%d", appliedAt.UnixNano()))
}
// SettleAccount001774 applies the pending adjustment recorded for ledger account 001774 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001774(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001774: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001774", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1774}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001774-%d", appliedAt.UnixNano()))
}
// SettleAccount001775 applies the pending adjustment recorded for ledger account 001775 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001775(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001775: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001775", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1775}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001775-%d", appliedAt.UnixNano()))
}
// SettleAccount001776 applies the pending adjustment recorded for ledger account 001776 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001776(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001776: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001776", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1776}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001776-%d", appliedAt.UnixNano()))
}
// SettleAccount001777 applies the pending adjustment recorded for ledger account 001777 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001777(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001777: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001777", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1777}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001777-%d", appliedAt.UnixNano()))
}
// SettleAccount001778 applies the pending adjustment recorded for ledger account 001778 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001778(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001778: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001778", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1778}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001778-%d", appliedAt.UnixNano()))
}
// SettleAccount001779 applies the pending adjustment recorded for ledger account 001779 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001779(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001779: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001779", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1779}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001779-%d", appliedAt.UnixNano()))
}
// SettleAccount001780 applies the pending adjustment recorded for ledger account 001780 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001780(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001780: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001780", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1780}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001780-%d", appliedAt.UnixNano()))
}
// SettleAccount001781 applies the pending adjustment recorded for ledger account 001781 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001781(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001781: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001781", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1781}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001781-%d", appliedAt.UnixNano()))
}
// SettleAccount001782 applies the pending adjustment recorded for ledger account 001782 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001782(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001782: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001782", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1782}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001782-%d", appliedAt.UnixNano()))
}
// SettleAccount001783 applies the pending adjustment recorded for ledger account 001783 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001783(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001783: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001783", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1783}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001783-%d", appliedAt.UnixNano()))
}
// SettleAccount001784 applies the pending adjustment recorded for ledger account 001784 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001784(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001784: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001784", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1784}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001784-%d", appliedAt.UnixNano()))
}
// SettleAccount001785 applies the pending adjustment recorded for ledger account 001785 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001785(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001785: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001785", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1785}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001785-%d", appliedAt.UnixNano()))
}
// SettleAccount001786 applies the pending adjustment recorded for ledger account 001786 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001786(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001786: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001786", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1786}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001786-%d", appliedAt.UnixNano()))
}
// SettleAccount001787 applies the pending adjustment recorded for ledger account 001787 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001787(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001787: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001787", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1787}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001787-%d", appliedAt.UnixNano()))
}
// SettleAccount001788 applies the pending adjustment recorded for ledger account 001788 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001788(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001788: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001788", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1788}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001788-%d", appliedAt.UnixNano()))
}
// SettleAccount001789 applies the pending adjustment recorded for ledger account 001789 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001789(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001789: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001789", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1789}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001789-%d", appliedAt.UnixNano()))
}
// SettleAccount001790 applies the pending adjustment recorded for ledger account 001790 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001790(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001790: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001790", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1790}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001790-%d", appliedAt.UnixNano()))
}
// SettleAccount001791 applies the pending adjustment recorded for ledger account 001791 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001791(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001791: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001791", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_006.go", Sequence: 1791}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001791-%d", appliedAt.UnixNano()))
}

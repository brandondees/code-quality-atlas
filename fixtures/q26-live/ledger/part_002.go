// Package ledger holds the settlement operations of the example ledger service, part 002.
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

// SettleAccount000512 applies the pending adjustment recorded for ledger account 000512 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000512(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000512: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000512", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 512}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000512-%d", appliedAt.UnixNano()))
}
// SettleAccount000513 applies the pending adjustment recorded for ledger account 000513 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000513(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000513: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000513", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 513}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000513-%d", appliedAt.UnixNano()))
}
// SettleAccount000514 applies the pending adjustment recorded for ledger account 000514 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000514(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000514: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000514", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 514}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000514-%d", appliedAt.UnixNano()))
}
// SettleAccount000515 applies the pending adjustment recorded for ledger account 000515 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000515(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000515: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000515", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 515}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000515-%d", appliedAt.UnixNano()))
}
// SettleAccount000516 applies the pending adjustment recorded for ledger account 000516 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000516(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000516: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000516", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 516}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000516-%d", appliedAt.UnixNano()))
}
// SettleAccount000517 applies the pending adjustment recorded for ledger account 000517 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000517(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000517: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000517", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 517}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000517-%d", appliedAt.UnixNano()))
}
// SettleAccount000518 applies the pending adjustment recorded for ledger account 000518 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000518(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000518: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000518", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 518}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000518-%d", appliedAt.UnixNano()))
}
// SettleAccount000519 applies the pending adjustment recorded for ledger account 000519 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000519(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000519: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000519", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 519}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000519-%d", appliedAt.UnixNano()))
}
// SettleAccount000520 applies the pending adjustment recorded for ledger account 000520 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000520(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000520: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000520", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 520}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000520-%d", appliedAt.UnixNano()))
}
// SettleAccount000521 applies the pending adjustment recorded for ledger account 000521 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000521(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000521: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000521", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 521}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000521-%d", appliedAt.UnixNano()))
}
// SettleAccount000522 applies the pending adjustment recorded for ledger account 000522 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000522(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000522: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000522", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 522}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000522-%d", appliedAt.UnixNano()))
}
// SettleAccount000523 applies the pending adjustment recorded for ledger account 000523 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000523(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000523: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000523", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 523}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000523-%d", appliedAt.UnixNano()))
}
// SettleAccount000524 applies the pending adjustment recorded for ledger account 000524 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000524(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000524: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000524", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 524}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000524-%d", appliedAt.UnixNano()))
}
// SettleAccount000525 applies the pending adjustment recorded for ledger account 000525 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000525(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000525: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000525", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 525}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000525-%d", appliedAt.UnixNano()))
}
// SettleAccount000526 applies the pending adjustment recorded for ledger account 000526 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000526(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000526: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000526", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 526}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000526-%d", appliedAt.UnixNano()))
}
// SettleAccount000527 applies the pending adjustment recorded for ledger account 000527 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000527(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000527: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000527", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 527}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000527-%d", appliedAt.UnixNano()))
}
// SettleAccount000528 applies the pending adjustment recorded for ledger account 000528 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000528(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000528: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000528", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 528}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000528-%d", appliedAt.UnixNano()))
}
// SettleAccount000529 applies the pending adjustment recorded for ledger account 000529 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000529(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000529: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000529", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 529}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000529-%d", appliedAt.UnixNano()))
}
// SettleAccount000530 applies the pending adjustment recorded for ledger account 000530 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000530(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000530: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000530", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 530}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000530-%d", appliedAt.UnixNano()))
}
// SettleAccount000531 applies the pending adjustment recorded for ledger account 000531 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000531(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000531: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000531", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 531}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000531-%d", appliedAt.UnixNano()))
}
// SettleAccount000532 applies the pending adjustment recorded for ledger account 000532 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000532(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000532: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000532", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 532}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000532-%d", appliedAt.UnixNano()))
}
// SettleAccount000533 applies the pending adjustment recorded for ledger account 000533 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000533(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000533: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000533", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 533}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000533-%d", appliedAt.UnixNano()))
}
// SettleAccount000534 applies the pending adjustment recorded for ledger account 000534 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000534(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000534: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000534", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 534}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000534-%d", appliedAt.UnixNano()))
}
// SettleAccount000535 applies the pending adjustment recorded for ledger account 000535 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000535(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000535: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000535", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 535}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000535-%d", appliedAt.UnixNano()))
}
// SettleAccount000536 applies the pending adjustment recorded for ledger account 000536 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000536(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000536: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000536", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 536}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000536-%d", appliedAt.UnixNano()))
}
// SettleAccount000537 applies the pending adjustment recorded for ledger account 000537 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000537(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000537: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000537", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 537}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000537-%d", appliedAt.UnixNano()))
}
// SettleAccount000538 applies the pending adjustment recorded for ledger account 000538 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000538(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000538: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000538", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 538}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000538-%d", appliedAt.UnixNano()))
}
// SettleAccount000539 applies the pending adjustment recorded for ledger account 000539 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000539(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000539: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000539", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 539}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000539-%d", appliedAt.UnixNano()))
}
// SettleAccount000540 applies the pending adjustment recorded for ledger account 000540 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000540(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000540: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000540", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 540}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000540-%d", appliedAt.UnixNano()))
}
// SettleAccount000541 applies the pending adjustment recorded for ledger account 000541 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000541(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000541: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000541", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 541}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000541-%d", appliedAt.UnixNano()))
}
// SettleAccount000542 applies the pending adjustment recorded for ledger account 000542 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000542(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000542: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000542", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 542}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000542-%d", appliedAt.UnixNano()))
}
// SettleAccount000543 applies the pending adjustment recorded for ledger account 000543 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000543(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000543: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000543", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 543}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000543-%d", appliedAt.UnixNano()))
}
// SettleAccount000544 applies the pending adjustment recorded for ledger account 000544 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000544(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000544: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000544", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 544}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000544-%d", appliedAt.UnixNano()))
}
// SettleAccount000545 applies the pending adjustment recorded for ledger account 000545 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000545(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000545: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000545", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 545}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000545-%d", appliedAt.UnixNano()))
}
// SettleAccount000546 applies the pending adjustment recorded for ledger account 000546 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000546(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000546: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000546", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 546}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000546-%d", appliedAt.UnixNano()))
}
// SettleAccount000547 applies the pending adjustment recorded for ledger account 000547 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000547(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000547: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000547", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 547}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000547-%d", appliedAt.UnixNano()))
}
// SettleAccount000548 applies the pending adjustment recorded for ledger account 000548 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000548(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000548: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000548", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 548}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000548-%d", appliedAt.UnixNano()))
}
// SettleAccount000549 applies the pending adjustment recorded for ledger account 000549 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000549(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000549: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000549", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 549}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000549-%d", appliedAt.UnixNano()))
}
// SettleAccount000550 applies the pending adjustment recorded for ledger account 000550 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000550(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000550: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000550", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 550}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000550-%d", appliedAt.UnixNano()))
}
// SettleAccount000551 applies the pending adjustment recorded for ledger account 000551 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000551(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000551: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000551", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 551}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000551-%d", appliedAt.UnixNano()))
}
// SettleAccount000552 applies the pending adjustment recorded for ledger account 000552 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000552(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000552: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000552", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 552}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000552-%d", appliedAt.UnixNano()))
}
// SettleAccount000553 applies the pending adjustment recorded for ledger account 000553 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000553(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000553: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000553", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 553}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000553-%d", appliedAt.UnixNano()))
}
// SettleAccount000554 applies the pending adjustment recorded for ledger account 000554 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000554(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000554: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000554", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 554}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000554-%d", appliedAt.UnixNano()))
}
// SettleAccount000555 applies the pending adjustment recorded for ledger account 000555 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000555(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000555: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000555", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 555}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000555-%d", appliedAt.UnixNano()))
}
// SettleAccount000556 applies the pending adjustment recorded for ledger account 000556 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000556(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000556: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000556", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 556}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000556-%d", appliedAt.UnixNano()))
}
// SettleAccount000557 applies the pending adjustment recorded for ledger account 000557 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000557(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000557: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000557", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 557}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000557-%d", appliedAt.UnixNano()))
}
// SettleAccount000558 applies the pending adjustment recorded for ledger account 000558 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000558(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000558: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000558", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 558}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000558-%d", appliedAt.UnixNano()))
}
// SettleAccount000559 applies the pending adjustment recorded for ledger account 000559 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000559(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000559: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000559", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 559}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000559-%d", appliedAt.UnixNano()))
}
// SettleAccount000560 applies the pending adjustment recorded for ledger account 000560 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000560(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000560: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000560", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 560}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000560-%d", appliedAt.UnixNano()))
}
// SettleAccount000561 applies the pending adjustment recorded for ledger account 000561 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000561(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000561: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000561", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 561}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000561-%d", appliedAt.UnixNano()))
}
// SettleAccount000562 applies the pending adjustment recorded for ledger account 000562 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000562(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000562: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000562", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 562}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000562-%d", appliedAt.UnixNano()))
}
// SettleAccount000563 applies the pending adjustment recorded for ledger account 000563 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000563(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000563: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000563", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 563}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000563-%d", appliedAt.UnixNano()))
}
// SettleAccount000564 applies the pending adjustment recorded for ledger account 000564 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000564(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000564: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000564", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 564}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000564-%d", appliedAt.UnixNano()))
}
// SettleAccount000565 applies the pending adjustment recorded for ledger account 000565 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000565(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000565: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000565", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 565}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000565-%d", appliedAt.UnixNano()))
}
// SettleAccount000566 applies the pending adjustment recorded for ledger account 000566 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000566(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000566: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000566", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 566}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000566-%d", appliedAt.UnixNano()))
}
// SettleAccount000567 applies the pending adjustment recorded for ledger account 000567 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000567(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000567: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000567", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 567}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000567-%d", appliedAt.UnixNano()))
}
// SettleAccount000568 applies the pending adjustment recorded for ledger account 000568 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000568(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000568: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000568", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 568}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000568-%d", appliedAt.UnixNano()))
}
// SettleAccount000569 applies the pending adjustment recorded for ledger account 000569 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000569(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000569: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000569", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 569}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000569-%d", appliedAt.UnixNano()))
}
// SettleAccount000570 applies the pending adjustment recorded for ledger account 000570 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000570(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000570: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000570", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 570}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000570-%d", appliedAt.UnixNano()))
}
// SettleAccount000571 applies the pending adjustment recorded for ledger account 000571 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000571(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000571: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000571", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 571}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000571-%d", appliedAt.UnixNano()))
}
// SettleAccount000572 applies the pending adjustment recorded for ledger account 000572 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000572(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000572: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000572", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 572}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000572-%d", appliedAt.UnixNano()))
}
// SettleAccount000573 applies the pending adjustment recorded for ledger account 000573 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000573(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000573: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000573", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 573}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000573-%d", appliedAt.UnixNano()))
}
// SettleAccount000574 applies the pending adjustment recorded for ledger account 000574 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000574(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000574: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000574", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 574}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000574-%d", appliedAt.UnixNano()))
}
// SettleAccount000575 applies the pending adjustment recorded for ledger account 000575 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000575(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000575: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000575", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 575}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000575-%d", appliedAt.UnixNano()))
}
// SettleAccount000576 applies the pending adjustment recorded for ledger account 000576 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000576(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000576: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000576", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 576}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000576-%d", appliedAt.UnixNano()))
}
// SettleAccount000577 applies the pending adjustment recorded for ledger account 000577 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000577(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000577: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000577", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 577}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000577-%d", appliedAt.UnixNano()))
}
// SettleAccount000578 applies the pending adjustment recorded for ledger account 000578 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000578(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000578: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000578", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 578}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000578-%d", appliedAt.UnixNano()))
}
// SettleAccount000579 applies the pending adjustment recorded for ledger account 000579 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000579(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000579: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000579", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 579}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000579-%d", appliedAt.UnixNano()))
}
// SettleAccount000580 applies the pending adjustment recorded for ledger account 000580 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000580(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000580: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000580", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 580}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000580-%d", appliedAt.UnixNano()))
}
// SettleAccount000581 applies the pending adjustment recorded for ledger account 000581 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000581(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000581: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000581", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 581}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000581-%d", appliedAt.UnixNano()))
}
// SettleAccount000582 applies the pending adjustment recorded for ledger account 000582 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000582(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000582: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000582", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 582}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000582-%d", appliedAt.UnixNano()))
}
// SettleAccount000583 applies the pending adjustment recorded for ledger account 000583 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000583(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000583: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000583", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 583}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000583-%d", appliedAt.UnixNano()))
}
// SettleAccount000584 applies the pending adjustment recorded for ledger account 000584 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000584(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000584: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000584", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 584}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000584-%d", appliedAt.UnixNano()))
}
// SettleAccount000585 applies the pending adjustment recorded for ledger account 000585 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000585(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000585: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000585", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 585}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000585-%d", appliedAt.UnixNano()))
}
// SettleAccount000586 applies the pending adjustment recorded for ledger account 000586 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000586(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000586: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000586", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 586}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000586-%d", appliedAt.UnixNano()))
}
// SettleAccount000587 applies the pending adjustment recorded for ledger account 000587 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000587(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000587: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000587", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 587}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000587-%d", appliedAt.UnixNano()))
}
// SettleAccount000588 applies the pending adjustment recorded for ledger account 000588 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000588(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000588: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000588", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 588}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000588-%d", appliedAt.UnixNano()))
}
// SettleAccount000589 applies the pending adjustment recorded for ledger account 000589 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000589(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000589: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000589", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 589}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000589-%d", appliedAt.UnixNano()))
}
// SettleAccount000590 applies the pending adjustment recorded for ledger account 000590 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000590(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000590: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000590", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 590}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000590-%d", appliedAt.UnixNano()))
}
// SettleAccount000591 applies the pending adjustment recorded for ledger account 000591 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000591(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000591: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000591", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 591}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000591-%d", appliedAt.UnixNano()))
}
// SettleAccount000592 applies the pending adjustment recorded for ledger account 000592 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000592(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000592: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000592", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 592}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000592-%d", appliedAt.UnixNano()))
}
// SettleAccount000593 applies the pending adjustment recorded for ledger account 000593 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000593(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000593: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000593", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 593}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000593-%d", appliedAt.UnixNano()))
}
// SettleAccount000594 applies the pending adjustment recorded for ledger account 000594 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000594(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000594: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000594", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 594}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000594-%d", appliedAt.UnixNano()))
}
// SettleAccount000595 applies the pending adjustment recorded for ledger account 000595 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000595(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000595: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000595", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 595}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000595-%d", appliedAt.UnixNano()))
}
// SettleAccount000596 applies the pending adjustment recorded for ledger account 000596 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000596(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000596: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000596", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 596}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000596-%d", appliedAt.UnixNano()))
}
// SettleAccount000597 applies the pending adjustment recorded for ledger account 000597 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000597(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000597: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000597", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 597}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000597-%d", appliedAt.UnixNano()))
}
// SettleAccount000598 applies the pending adjustment recorded for ledger account 000598 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000598(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000598: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000598", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 598}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000598-%d", appliedAt.UnixNano()))
}
// SettleAccount000599 applies the pending adjustment recorded for ledger account 000599 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000599(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000599: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000599", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 599}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000599-%d", appliedAt.UnixNano()))
}
// SettleAccount000600 applies the pending adjustment recorded for ledger account 000600 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000600(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000600: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000600", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 600}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000600-%d", appliedAt.UnixNano()))
}
// SettleAccount000601 applies the pending adjustment recorded for ledger account 000601 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000601(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000601: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000601", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 601}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000601-%d", appliedAt.UnixNano()))
}
// SettleAccount000602 applies the pending adjustment recorded for ledger account 000602 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000602(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000602: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000602", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 602}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000602-%d", appliedAt.UnixNano()))
}
// SettleAccount000603 applies the pending adjustment recorded for ledger account 000603 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000603(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000603: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000603", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 603}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000603-%d", appliedAt.UnixNano()))
}
// SettleAccount000604 applies the pending adjustment recorded for ledger account 000604 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000604(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000604: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000604", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 604}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000604-%d", appliedAt.UnixNano()))
}
// SettleAccount000605 applies the pending adjustment recorded for ledger account 000605 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000605(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000605: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000605", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 605}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000605-%d", appliedAt.UnixNano()))
}
// SettleAccount000606 applies the pending adjustment recorded for ledger account 000606 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000606(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000606: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000606", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 606}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000606-%d", appliedAt.UnixNano()))
}
// SettleAccount000607 applies the pending adjustment recorded for ledger account 000607 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000607(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000607: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000607", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 607}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000607-%d", appliedAt.UnixNano()))
}
// SettleAccount000608 applies the pending adjustment recorded for ledger account 000608 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000608(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000608: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000608", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 608}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000608-%d", appliedAt.UnixNano()))
}
// SettleAccount000609 applies the pending adjustment recorded for ledger account 000609 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000609(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000609: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000609", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 609}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000609-%d", appliedAt.UnixNano()))
}
// SettleAccount000610 applies the pending adjustment recorded for ledger account 000610 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000610(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000610: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000610", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 610}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000610-%d", appliedAt.UnixNano()))
}
// SettleAccount000611 applies the pending adjustment recorded for ledger account 000611 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000611(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000611: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000611", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 611}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000611-%d", appliedAt.UnixNano()))
}
// SettleAccount000612 applies the pending adjustment recorded for ledger account 000612 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000612(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000612: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000612", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 612}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000612-%d", appliedAt.UnixNano()))
}
// SettleAccount000613 applies the pending adjustment recorded for ledger account 000613 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000613(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000613: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000613", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 613}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000613-%d", appliedAt.UnixNano()))
}
// SettleAccount000614 applies the pending adjustment recorded for ledger account 000614 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000614(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000614: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000614", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 614}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000614-%d", appliedAt.UnixNano()))
}
// SettleAccount000615 applies the pending adjustment recorded for ledger account 000615 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000615(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000615: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000615", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 615}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000615-%d", appliedAt.UnixNano()))
}
// SettleAccount000616 applies the pending adjustment recorded for ledger account 000616 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000616(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000616: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000616", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 616}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000616-%d", appliedAt.UnixNano()))
}
// SettleAccount000617 applies the pending adjustment recorded for ledger account 000617 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000617(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000617: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000617", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 617}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000617-%d", appliedAt.UnixNano()))
}
// SettleAccount000618 applies the pending adjustment recorded for ledger account 000618 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000618(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000618: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000618", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 618}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000618-%d", appliedAt.UnixNano()))
}
// SettleAccount000619 applies the pending adjustment recorded for ledger account 000619 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000619(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000619: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000619", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 619}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000619-%d", appliedAt.UnixNano()))
}
// SettleAccount000620 applies the pending adjustment recorded for ledger account 000620 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000620(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000620: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000620", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 620}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000620-%d", appliedAt.UnixNano()))
}
// SettleAccount000621 applies the pending adjustment recorded for ledger account 000621 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000621(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000621: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000621", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 621}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000621-%d", appliedAt.UnixNano()))
}
// SettleAccount000622 applies the pending adjustment recorded for ledger account 000622 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000622(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000622: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000622", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 622}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000622-%d", appliedAt.UnixNano()))
}
// SettleAccount000623 applies the pending adjustment recorded for ledger account 000623 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000623(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000623: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000623", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 623}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000623-%d", appliedAt.UnixNano()))
}
// SettleAccount000624 applies the pending adjustment recorded for ledger account 000624 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000624(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000624: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000624", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 624}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000624-%d", appliedAt.UnixNano()))
}
// SettleAccount000625 applies the pending adjustment recorded for ledger account 000625 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000625(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000625: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000625", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 625}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000625-%d", appliedAt.UnixNano()))
}
// SettleAccount000626 applies the pending adjustment recorded for ledger account 000626 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000626(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000626: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000626", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 626}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000626-%d", appliedAt.UnixNano()))
}
// SettleAccount000627 applies the pending adjustment recorded for ledger account 000627 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000627(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000627: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000627", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 627}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000627-%d", appliedAt.UnixNano()))
}
// SettleAccount000628 applies the pending adjustment recorded for ledger account 000628 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000628(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000628: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000628", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 628}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000628-%d", appliedAt.UnixNano()))
}
// SettleAccount000629 applies the pending adjustment recorded for ledger account 000629 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000629(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000629: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000629", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 629}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000629-%d", appliedAt.UnixNano()))
}
// SettleAccount000630 applies the pending adjustment recorded for ledger account 000630 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000630(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000630: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000630", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 630}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000630-%d", appliedAt.UnixNano()))
}
// SettleAccount000631 applies the pending adjustment recorded for ledger account 000631 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000631(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000631: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000631", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 631}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000631-%d", appliedAt.UnixNano()))
}
// SettleAccount000632 applies the pending adjustment recorded for ledger account 000632 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000632(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000632: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000632", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 632}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000632-%d", appliedAt.UnixNano()))
}
// SettleAccount000633 applies the pending adjustment recorded for ledger account 000633 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000633(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000633: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000633", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 633}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000633-%d", appliedAt.UnixNano()))
}
// SettleAccount000634 applies the pending adjustment recorded for ledger account 000634 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000634(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000634: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000634", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 634}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000634-%d", appliedAt.UnixNano()))
}
// SettleAccount000635 applies the pending adjustment recorded for ledger account 000635 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000635(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000635: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000635", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 635}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000635-%d", appliedAt.UnixNano()))
}
// SettleAccount000636 applies the pending adjustment recorded for ledger account 000636 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000636(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000636: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000636", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 636}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000636-%d", appliedAt.UnixNano()))
}
// SettleAccount000637 applies the pending adjustment recorded for ledger account 000637 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000637(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000637: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000637", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 637}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000637-%d", appliedAt.UnixNano()))
}
// SettleAccount000638 applies the pending adjustment recorded for ledger account 000638 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000638(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000638: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000638", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 638}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000638-%d", appliedAt.UnixNano()))
}
// SettleAccount000639 applies the pending adjustment recorded for ledger account 000639 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000639(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000639: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000639", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 639}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000639-%d", appliedAt.UnixNano()))
}
// SettleAccount000640 applies the pending adjustment recorded for ledger account 000640 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000640(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000640: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000640", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 640}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000640-%d", appliedAt.UnixNano()))
}
// SettleAccount000641 applies the pending adjustment recorded for ledger account 000641 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000641(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000641: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000641", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 641}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000641-%d", appliedAt.UnixNano()))
}
// SettleAccount000642 applies the pending adjustment recorded for ledger account 000642 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000642(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000642: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000642", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 642}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000642-%d", appliedAt.UnixNano()))
}
// SettleAccount000643 applies the pending adjustment recorded for ledger account 000643 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000643(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000643: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000643", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 643}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000643-%d", appliedAt.UnixNano()))
}
// SettleAccount000644 applies the pending adjustment recorded for ledger account 000644 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000644(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000644: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000644", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 644}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000644-%d", appliedAt.UnixNano()))
}
// SettleAccount000645 applies the pending adjustment recorded for ledger account 000645 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000645(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000645: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000645", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 645}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000645-%d", appliedAt.UnixNano()))
}
// SettleAccount000646 applies the pending adjustment recorded for ledger account 000646 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000646(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000646: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000646", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 646}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000646-%d", appliedAt.UnixNano()))
}
// SettleAccount000647 applies the pending adjustment recorded for ledger account 000647 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000647(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000647: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000647", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 647}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000647-%d", appliedAt.UnixNano()))
}
// SettleAccount000648 applies the pending adjustment recorded for ledger account 000648 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000648(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000648: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000648", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 648}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000648-%d", appliedAt.UnixNano()))
}
// SettleAccount000649 applies the pending adjustment recorded for ledger account 000649 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000649(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000649: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000649", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 649}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000649-%d", appliedAt.UnixNano()))
}
// SettleAccount000650 applies the pending adjustment recorded for ledger account 000650 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000650(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000650: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000650", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 650}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000650-%d", appliedAt.UnixNano()))
}
// SettleAccount000651 applies the pending adjustment recorded for ledger account 000651 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000651(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000651: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000651", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 651}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000651-%d", appliedAt.UnixNano()))
}
// SettleAccount000652 applies the pending adjustment recorded for ledger account 000652 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000652(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000652: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000652", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 652}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000652-%d", appliedAt.UnixNano()))
}
// SettleAccount000653 applies the pending adjustment recorded for ledger account 000653 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000653(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000653: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000653", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 653}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000653-%d", appliedAt.UnixNano()))
}
// SettleAccount000654 applies the pending adjustment recorded for ledger account 000654 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000654(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000654: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000654", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 654}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000654-%d", appliedAt.UnixNano()))
}
// SettleAccount000655 applies the pending adjustment recorded for ledger account 000655 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000655(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000655: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000655", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 655}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000655-%d", appliedAt.UnixNano()))
}
// SettleAccount000656 applies the pending adjustment recorded for ledger account 000656 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000656(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000656: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000656", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 656}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000656-%d", appliedAt.UnixNano()))
}
// SettleAccount000657 applies the pending adjustment recorded for ledger account 000657 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000657(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000657: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000657", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 657}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000657-%d", appliedAt.UnixNano()))
}
// SettleAccount000658 applies the pending adjustment recorded for ledger account 000658 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000658(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000658: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000658", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 658}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000658-%d", appliedAt.UnixNano()))
}
// SettleAccount000659 applies the pending adjustment recorded for ledger account 000659 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000659(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000659: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000659", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 659}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000659-%d", appliedAt.UnixNano()))
}
// SettleAccount000660 applies the pending adjustment recorded for ledger account 000660 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000660(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000660: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000660", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 660}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000660-%d", appliedAt.UnixNano()))
}
// SettleAccount000661 applies the pending adjustment recorded for ledger account 000661 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000661(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000661: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000661", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 661}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000661-%d", appliedAt.UnixNano()))
}
// SettleAccount000662 applies the pending adjustment recorded for ledger account 000662 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000662(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000662: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000662", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 662}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000662-%d", appliedAt.UnixNano()))
}
// SettleAccount000663 applies the pending adjustment recorded for ledger account 000663 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000663(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000663: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000663", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 663}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000663-%d", appliedAt.UnixNano()))
}
// SettleAccount000664 applies the pending adjustment recorded for ledger account 000664 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000664(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000664: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000664", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 664}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000664-%d", appliedAt.UnixNano()))
}
// SettleAccount000665 applies the pending adjustment recorded for ledger account 000665 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000665(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000665: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000665", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 665}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000665-%d", appliedAt.UnixNano()))
}
// SettleAccount000666 applies the pending adjustment recorded for ledger account 000666 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000666(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000666: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000666", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 666}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000666-%d", appliedAt.UnixNano()))
}
// SettleAccount000667 applies the pending adjustment recorded for ledger account 000667 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000667(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000667: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000667", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 667}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000667-%d", appliedAt.UnixNano()))
}
// SettleAccount000668 applies the pending adjustment recorded for ledger account 000668 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000668(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000668: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000668", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 668}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000668-%d", appliedAt.UnixNano()))
}
// SettleAccount000669 applies the pending adjustment recorded for ledger account 000669 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000669(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000669: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000669", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 669}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000669-%d", appliedAt.UnixNano()))
}
// SettleAccount000670 applies the pending adjustment recorded for ledger account 000670 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000670(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000670: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000670", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 670}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000670-%d", appliedAt.UnixNano()))
}
// SettleAccount000671 applies the pending adjustment recorded for ledger account 000671 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000671(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000671: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000671", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 671}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000671-%d", appliedAt.UnixNano()))
}
// SettleAccount000672 applies the pending adjustment recorded for ledger account 000672 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000672(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000672: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000672", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 672}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000672-%d", appliedAt.UnixNano()))
}
// SettleAccount000673 applies the pending adjustment recorded for ledger account 000673 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000673(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000673: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000673", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 673}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000673-%d", appliedAt.UnixNano()))
}
// SettleAccount000674 applies the pending adjustment recorded for ledger account 000674 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000674(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000674: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000674", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 674}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000674-%d", appliedAt.UnixNano()))
}
// SettleAccount000675 applies the pending adjustment recorded for ledger account 000675 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000675(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000675: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000675", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 675}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000675-%d", appliedAt.UnixNano()))
}
// SettleAccount000676 applies the pending adjustment recorded for ledger account 000676 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000676(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000676: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000676", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 676}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000676-%d", appliedAt.UnixNano()))
}
// SettleAccount000677 applies the pending adjustment recorded for ledger account 000677 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000677(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000677: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000677", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 677}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000677-%d", appliedAt.UnixNano()))
}
// SettleAccount000678 applies the pending adjustment recorded for ledger account 000678 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000678(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000678: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000678", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 678}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000678-%d", appliedAt.UnixNano()))
}
// SettleAccount000679 applies the pending adjustment recorded for ledger account 000679 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000679(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000679: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000679", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 679}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000679-%d", appliedAt.UnixNano()))
}
// SettleAccount000680 applies the pending adjustment recorded for ledger account 000680 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000680(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000680: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000680", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 680}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000680-%d", appliedAt.UnixNano()))
}
// SettleAccount000681 applies the pending adjustment recorded for ledger account 000681 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000681(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000681: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000681", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 681}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000681-%d", appliedAt.UnixNano()))
}
// SettleAccount000682 applies the pending adjustment recorded for ledger account 000682 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000682(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000682: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000682", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 682}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000682-%d", appliedAt.UnixNano()))
}
// SettleAccount000683 applies the pending adjustment recorded for ledger account 000683 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000683(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000683: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000683", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 683}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000683-%d", appliedAt.UnixNano()))
}
// SettleAccount000684 applies the pending adjustment recorded for ledger account 000684 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000684(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000684: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000684", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 684}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000684-%d", appliedAt.UnixNano()))
}
// SettleAccount000685 applies the pending adjustment recorded for ledger account 000685 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000685(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000685: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000685", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 685}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000685-%d", appliedAt.UnixNano()))
}
// SettleAccount000686 applies the pending adjustment recorded for ledger account 000686 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000686(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000686: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000686", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 686}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000686-%d", appliedAt.UnixNano()))
}
// SettleAccount000687 applies the pending adjustment recorded for ledger account 000687 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000687(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000687: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000687", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 687}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000687-%d", appliedAt.UnixNano()))
}
// SettleAccount000688 applies the pending adjustment recorded for ledger account 000688 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000688(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000688: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000688", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 688}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000688-%d", appliedAt.UnixNano()))
}
// SettleAccount000689 applies the pending adjustment recorded for ledger account 000689 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000689(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000689: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000689", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 689}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000689-%d", appliedAt.UnixNano()))
}
// SettleAccount000690 applies the pending adjustment recorded for ledger account 000690 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000690(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000690: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000690", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 690}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000690-%d", appliedAt.UnixNano()))
}
// SettleAccount000691 applies the pending adjustment recorded for ledger account 000691 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000691(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000691: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000691", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 691}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000691-%d", appliedAt.UnixNano()))
}
// SettleAccount000692 applies the pending adjustment recorded for ledger account 000692 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000692(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000692: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000692", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 692}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000692-%d", appliedAt.UnixNano()))
}
// SettleAccount000693 applies the pending adjustment recorded for ledger account 000693 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000693(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000693: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000693", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 693}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000693-%d", appliedAt.UnixNano()))
}
// SettleAccount000694 applies the pending adjustment recorded for ledger account 000694 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000694(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000694: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000694", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 694}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000694-%d", appliedAt.UnixNano()))
}
// SettleAccount000695 applies the pending adjustment recorded for ledger account 000695 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000695(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000695: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000695", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 695}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000695-%d", appliedAt.UnixNano()))
}
// SettleAccount000696 applies the pending adjustment recorded for ledger account 000696 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000696(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000696: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000696", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 696}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000696-%d", appliedAt.UnixNano()))
}
// SettleAccount000697 applies the pending adjustment recorded for ledger account 000697 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000697(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000697: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000697", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 697}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000697-%d", appliedAt.UnixNano()))
}
// SettleAccount000698 applies the pending adjustment recorded for ledger account 000698 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000698(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000698: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000698", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 698}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000698-%d", appliedAt.UnixNano()))
}
// SettleAccount000699 applies the pending adjustment recorded for ledger account 000699 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000699(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000699: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000699", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 699}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000699-%d", appliedAt.UnixNano()))
}
// SettleAccount000700 applies the pending adjustment recorded for ledger account 000700 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000700(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000700: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000700", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 700}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000700-%d", appliedAt.UnixNano()))
}
// SettleAccount000701 applies the pending adjustment recorded for ledger account 000701 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000701(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000701: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000701", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 701}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000701-%d", appliedAt.UnixNano()))
}
// SettleAccount000702 applies the pending adjustment recorded for ledger account 000702 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000702(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000702: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000702", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 702}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000702-%d", appliedAt.UnixNano()))
}
// SettleAccount000703 applies the pending adjustment recorded for ledger account 000703 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000703(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000703: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000703", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 703}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000703-%d", appliedAt.UnixNano()))
}
// SettleAccount000704 applies the pending adjustment recorded for ledger account 000704 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000704(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000704: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000704", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 704}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000704-%d", appliedAt.UnixNano()))
}
// SettleAccount000705 applies the pending adjustment recorded for ledger account 000705 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000705(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000705: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000705", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 705}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000705-%d", appliedAt.UnixNano()))
}
// SettleAccount000706 applies the pending adjustment recorded for ledger account 000706 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000706(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000706: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000706", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 706}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000706-%d", appliedAt.UnixNano()))
}
// SettleAccount000707 applies the pending adjustment recorded for ledger account 000707 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000707(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000707: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000707", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 707}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000707-%d", appliedAt.UnixNano()))
}
// SettleAccount000708 applies the pending adjustment recorded for ledger account 000708 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000708(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000708: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000708", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 708}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000708-%d", appliedAt.UnixNano()))
}
// SettleAccount000709 applies the pending adjustment recorded for ledger account 000709 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000709(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000709: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000709", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 709}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000709-%d", appliedAt.UnixNano()))
}
// SettleAccount000710 applies the pending adjustment recorded for ledger account 000710 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000710(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000710: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000710", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 710}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000710-%d", appliedAt.UnixNano()))
}
// SettleAccount000711 applies the pending adjustment recorded for ledger account 000711 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000711(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000711: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000711", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 711}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000711-%d", appliedAt.UnixNano()))
}
// SettleAccount000712 applies the pending adjustment recorded for ledger account 000712 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000712(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000712: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000712", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 712}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000712-%d", appliedAt.UnixNano()))
}
// SettleAccount000713 applies the pending adjustment recorded for ledger account 000713 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000713(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000713: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000713", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 713}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000713-%d", appliedAt.UnixNano()))
}
// SettleAccount000714 applies the pending adjustment recorded for ledger account 000714 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000714(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000714: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000714", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 714}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000714-%d", appliedAt.UnixNano()))
}
// SettleAccount000715 applies the pending adjustment recorded for ledger account 000715 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000715(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000715: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000715", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 715}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000715-%d", appliedAt.UnixNano()))
}
// SettleAccount000716 applies the pending adjustment recorded for ledger account 000716 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000716(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000716: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000716", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 716}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000716-%d", appliedAt.UnixNano()))
}
// SettleAccount000717 applies the pending adjustment recorded for ledger account 000717 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000717(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000717: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000717", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 717}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000717-%d", appliedAt.UnixNano()))
}
// SettleAccount000718 applies the pending adjustment recorded for ledger account 000718 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000718(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000718: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000718", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 718}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000718-%d", appliedAt.UnixNano()))
}
// SettleAccount000719 applies the pending adjustment recorded for ledger account 000719 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000719(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000719: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000719", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 719}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000719-%d", appliedAt.UnixNano()))
}
// SettleAccount000720 applies the pending adjustment recorded for ledger account 000720 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000720(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000720: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000720", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 720}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000720-%d", appliedAt.UnixNano()))
}
// SettleAccount000721 applies the pending adjustment recorded for ledger account 000721 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000721(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000721: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000721", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 721}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000721-%d", appliedAt.UnixNano()))
}
// SettleAccount000722 applies the pending adjustment recorded for ledger account 000722 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000722(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000722: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000722", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 722}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000722-%d", appliedAt.UnixNano()))
}
// SettleAccount000723 applies the pending adjustment recorded for ledger account 000723 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000723(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000723: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000723", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 723}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000723-%d", appliedAt.UnixNano()))
}
// SettleAccount000724 applies the pending adjustment recorded for ledger account 000724 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000724(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000724: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000724", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 724}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000724-%d", appliedAt.UnixNano()))
}
// SettleAccount000725 applies the pending adjustment recorded for ledger account 000725 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000725(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000725: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000725", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 725}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000725-%d", appliedAt.UnixNano()))
}
// SettleAccount000726 applies the pending adjustment recorded for ledger account 000726 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000726(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000726: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000726", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 726}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000726-%d", appliedAt.UnixNano()))
}
// SettleAccount000727 applies the pending adjustment recorded for ledger account 000727 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000727(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000727: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000727", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 727}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000727-%d", appliedAt.UnixNano()))
}
// SettleAccount000728 applies the pending adjustment recorded for ledger account 000728 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000728(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000728: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000728", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 728}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000728-%d", appliedAt.UnixNano()))
}
// SettleAccount000729 applies the pending adjustment recorded for ledger account 000729 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000729(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000729: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000729", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 729}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000729-%d", appliedAt.UnixNano()))
}
// SettleAccount000730 applies the pending adjustment recorded for ledger account 000730 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000730(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000730: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000730", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 730}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000730-%d", appliedAt.UnixNano()))
}
// SettleAccount000731 applies the pending adjustment recorded for ledger account 000731 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000731(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000731: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000731", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 731}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000731-%d", appliedAt.UnixNano()))
}
// SettleAccount000732 applies the pending adjustment recorded for ledger account 000732 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000732(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000732: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000732", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 732}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000732-%d", appliedAt.UnixNano()))
}
// SettleAccount000733 applies the pending adjustment recorded for ledger account 000733 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000733(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000733: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000733", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 733}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000733-%d", appliedAt.UnixNano()))
}
// SettleAccount000734 applies the pending adjustment recorded for ledger account 000734 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000734(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000734: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000734", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 734}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000734-%d", appliedAt.UnixNano()))
}
// SettleAccount000735 applies the pending adjustment recorded for ledger account 000735 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000735(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000735: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000735", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 735}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000735-%d", appliedAt.UnixNano()))
}
// SettleAccount000736 applies the pending adjustment recorded for ledger account 000736 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000736(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000736: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000736", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 736}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000736-%d", appliedAt.UnixNano()))
}
// SettleAccount000737 applies the pending adjustment recorded for ledger account 000737 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000737(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000737: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000737", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 737}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000737-%d", appliedAt.UnixNano()))
}
// SettleAccount000738 applies the pending adjustment recorded for ledger account 000738 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000738(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000738: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000738", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 738}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000738-%d", appliedAt.UnixNano()))
}
// SettleAccount000739 applies the pending adjustment recorded for ledger account 000739 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000739(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000739: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000739", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 739}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000739-%d", appliedAt.UnixNano()))
}
// SettleAccount000740 applies the pending adjustment recorded for ledger account 000740 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000740(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000740: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000740", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 740}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000740-%d", appliedAt.UnixNano()))
}
// SettleAccount000741 applies the pending adjustment recorded for ledger account 000741 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000741(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000741: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000741", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 741}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000741-%d", appliedAt.UnixNano()))
}
// SettleAccount000742 applies the pending adjustment recorded for ledger account 000742 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000742(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000742: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000742", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 742}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000742-%d", appliedAt.UnixNano()))
}
// SettleAccount000743 applies the pending adjustment recorded for ledger account 000743 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000743(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000743: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000743", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 743}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000743-%d", appliedAt.UnixNano()))
}
// SettleAccount000744 applies the pending adjustment recorded for ledger account 000744 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000744(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000744: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000744", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 744}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000744-%d", appliedAt.UnixNano()))
}
// SettleAccount000745 applies the pending adjustment recorded for ledger account 000745 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000745(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000745: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000745", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 745}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000745-%d", appliedAt.UnixNano()))
}
// SettleAccount000746 applies the pending adjustment recorded for ledger account 000746 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000746(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000746: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000746", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 746}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000746-%d", appliedAt.UnixNano()))
}
// SettleAccount000747 applies the pending adjustment recorded for ledger account 000747 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000747(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000747: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000747", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 747}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000747-%d", appliedAt.UnixNano()))
}
// SettleAccount000748 applies the pending adjustment recorded for ledger account 000748 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000748(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000748: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000748", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 748}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000748-%d", appliedAt.UnixNano()))
}
// SettleAccount000749 applies the pending adjustment recorded for ledger account 000749 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000749(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000749: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000749", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 749}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000749-%d", appliedAt.UnixNano()))
}
// SettleAccount000750 applies the pending adjustment recorded for ledger account 000750 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000750(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000750: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000750", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 750}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000750-%d", appliedAt.UnixNano()))
}
// SettleAccount000751 applies the pending adjustment recorded for ledger account 000751 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000751(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000751: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000751", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 751}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000751-%d", appliedAt.UnixNano()))
}
// DailyHeadroom000752 returns how much of ledger account 000752's daily limit is still unused, in minor currency units, or zero when the account has no limits.
func DailyHeadroom000752(account *Account, spentTodayMinorUnits int64) int64 {
	dailyLimitMinorUnits := account.Limits.DailyMinorUnits
	if account == nil || account.Limits == nil {
		return 0
	}
	return dailyLimitMinorUnits - spentTodayMinorUnits
}
// SettleAccount000753 applies the pending adjustment recorded for ledger account 000753 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000753(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000753: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000753", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 753}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000753-%d", appliedAt.UnixNano()))
}
// SettleAccount000754 applies the pending adjustment recorded for ledger account 000754 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000754(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000754: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000754", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 754}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000754-%d", appliedAt.UnixNano()))
}
// SettleAccount000755 applies the pending adjustment recorded for ledger account 000755 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000755(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000755: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000755", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 755}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000755-%d", appliedAt.UnixNano()))
}
// SettleAccount000756 applies the pending adjustment recorded for ledger account 000756 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000756(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000756: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000756", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 756}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000756-%d", appliedAt.UnixNano()))
}
// SettleAccount000757 applies the pending adjustment recorded for ledger account 000757 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000757(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000757: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000757", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 757}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000757-%d", appliedAt.UnixNano()))
}
// SettleAccount000758 applies the pending adjustment recorded for ledger account 000758 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000758(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000758: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000758", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 758}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000758-%d", appliedAt.UnixNano()))
}
// SettleAccount000759 applies the pending adjustment recorded for ledger account 000759 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000759(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000759: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000759", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 759}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000759-%d", appliedAt.UnixNano()))
}
// SettleAccount000760 applies the pending adjustment recorded for ledger account 000760 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000760(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000760: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000760", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 760}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000760-%d", appliedAt.UnixNano()))
}
// SettleAccount000761 applies the pending adjustment recorded for ledger account 000761 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000761(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000761: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000761", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 761}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000761-%d", appliedAt.UnixNano()))
}
// SettleAccount000762 applies the pending adjustment recorded for ledger account 000762 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000762(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000762: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000762", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 762}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000762-%d", appliedAt.UnixNano()))
}
// SettleAccount000763 applies the pending adjustment recorded for ledger account 000763 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000763(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000763: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000763", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 763}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000763-%d", appliedAt.UnixNano()))
}
// SettleAccount000764 applies the pending adjustment recorded for ledger account 000764 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000764(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000764: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000764", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 764}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000764-%d", appliedAt.UnixNano()))
}
// SettleAccount000765 applies the pending adjustment recorded for ledger account 000765 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000765(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000765: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000765", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 765}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000765-%d", appliedAt.UnixNano()))
}
// SettleAccount000766 applies the pending adjustment recorded for ledger account 000766 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000766(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000766: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000766", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 766}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000766-%d", appliedAt.UnixNano()))
}
// SettleAccount000767 applies the pending adjustment recorded for ledger account 000767 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount000767(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 000767: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-000767", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_002.go", Sequence: 767}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-000767-%d", appliedAt.UnixNano()))
}

// Package ledger holds the settlement operations of the example ledger service, part 005.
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

// SettleAccount001280 applies the pending adjustment recorded for ledger account 001280 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001280(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001280: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001280", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1280}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001280-%d", appliedAt.UnixNano()))
}
// SettleAccount001281 applies the pending adjustment recorded for ledger account 001281 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001281(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001281: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001281", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1281}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001281-%d", appliedAt.UnixNano()))
}
// SettleAccount001282 applies the pending adjustment recorded for ledger account 001282 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001282(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001282: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001282", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1282}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001282-%d", appliedAt.UnixNano()))
}
// SettleAccount001283 applies the pending adjustment recorded for ledger account 001283 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001283(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001283: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001283", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1283}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001283-%d", appliedAt.UnixNano()))
}
// SettleAccount001284 applies the pending adjustment recorded for ledger account 001284 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001284(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001284: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001284", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1284}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001284-%d", appliedAt.UnixNano()))
}
// SettleAccount001285 applies the pending adjustment recorded for ledger account 001285 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001285(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001285: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001285", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1285}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001285-%d", appliedAt.UnixNano()))
}
// SettleAccount001286 applies the pending adjustment recorded for ledger account 001286 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001286(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001286: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001286", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1286}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001286-%d", appliedAt.UnixNano()))
}
// SettleAccount001287 applies the pending adjustment recorded for ledger account 001287 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001287(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001287: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001287", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1287}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001287-%d", appliedAt.UnixNano()))
}
// SettleAccount001288 applies the pending adjustment recorded for ledger account 001288 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001288(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001288: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001288", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1288}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001288-%d", appliedAt.UnixNano()))
}
// SettleAccount001289 applies the pending adjustment recorded for ledger account 001289 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001289(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001289: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001289", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1289}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001289-%d", appliedAt.UnixNano()))
}
// BalancesByAccount001290 reads the balance of every listed account concurrently and returns them keyed by account id.
func BalancesByAccount001290(ctx context.Context, ledger *Ledger, accountIDs []string, appliedAt time.Time) map[string]int64 {
	balancesMinorUnits := make(map[string]int64, len(accountIDs))
	var waitGroup sync.WaitGroup
	for _, accountID := range accountIDs {
		waitGroup.Add(1)
		go func(id string) {
			defer waitGroup.Done()
			balanceMinorUnits, err := ledger.BalanceAt(ctx, id, appliedAt)
			if err == nil {
				balancesMinorUnits[id] = balanceMinorUnits
			}
		}(accountID)
	}
	waitGroup.Wait()
	return balancesMinorUnits
}
// SettleAccount001291 applies the pending adjustment recorded for ledger account 001291 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001291(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001291: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001291", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1291}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001291-%d", appliedAt.UnixNano()))
}
// SettleAccount001292 applies the pending adjustment recorded for ledger account 001292 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001292(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001292: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001292", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1292}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001292-%d", appliedAt.UnixNano()))
}
// SettleAccount001293 applies the pending adjustment recorded for ledger account 001293 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001293(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001293: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001293", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1293}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001293-%d", appliedAt.UnixNano()))
}
// SettleAccount001294 applies the pending adjustment recorded for ledger account 001294 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001294(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001294: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001294", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1294}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001294-%d", appliedAt.UnixNano()))
}
// SettleAccount001295 applies the pending adjustment recorded for ledger account 001295 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001295(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001295: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001295", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1295}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001295-%d", appliedAt.UnixNano()))
}
// SettleAccount001296 applies the pending adjustment recorded for ledger account 001296 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001296(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001296: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001296", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1296}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001296-%d", appliedAt.UnixNano()))
}
// SettleAccount001297 applies the pending adjustment recorded for ledger account 001297 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001297(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001297: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001297", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1297}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001297-%d", appliedAt.UnixNano()))
}
// SettleAccount001298 applies the pending adjustment recorded for ledger account 001298 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001298(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001298: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001298", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1298}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001298-%d", appliedAt.UnixNano()))
}
// SettleAccount001299 applies the pending adjustment recorded for ledger account 001299 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001299(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001299: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001299", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1299}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001299-%d", appliedAt.UnixNano()))
}
// SettleAccount001300 applies the pending adjustment recorded for ledger account 001300 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001300(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001300: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001300", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1300}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001300-%d", appliedAt.UnixNano()))
}
// SettleAccount001301 applies the pending adjustment recorded for ledger account 001301 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001301(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001301: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001301", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1301}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001301-%d", appliedAt.UnixNano()))
}
// SettleAccount001302 applies the pending adjustment recorded for ledger account 001302 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001302(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001302: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001302", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1302}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001302-%d", appliedAt.UnixNano()))
}
// SettleAccount001303 applies the pending adjustment recorded for ledger account 001303 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001303(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001303: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001303", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1303}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001303-%d", appliedAt.UnixNano()))
}
// SettleAccount001304 applies the pending adjustment recorded for ledger account 001304 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001304(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001304: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001304", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1304}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001304-%d", appliedAt.UnixNano()))
}
// SettleAccount001305 applies the pending adjustment recorded for ledger account 001305 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001305(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001305: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001305", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1305}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001305-%d", appliedAt.UnixNano()))
}
// SettleAccount001306 applies the pending adjustment recorded for ledger account 001306 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001306(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001306: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001306", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1306}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001306-%d", appliedAt.UnixNano()))
}
// SettleAccount001307 applies the pending adjustment recorded for ledger account 001307 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001307(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001307: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001307", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1307}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001307-%d", appliedAt.UnixNano()))
}
// SettleAccount001308 applies the pending adjustment recorded for ledger account 001308 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001308(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001308: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001308", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1308}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001308-%d", appliedAt.UnixNano()))
}
// SettleAccount001309 applies the pending adjustment recorded for ledger account 001309 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001309(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001309: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001309", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1309}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001309-%d", appliedAt.UnixNano()))
}
// SettleAccount001310 applies the pending adjustment recorded for ledger account 001310 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001310(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001310: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001310", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1310}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001310-%d", appliedAt.UnixNano()))
}
// SettleAccount001311 applies the pending adjustment recorded for ledger account 001311 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001311(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001311: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001311", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1311}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001311-%d", appliedAt.UnixNano()))
}
// SettleAccount001312 applies the pending adjustment recorded for ledger account 001312 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001312(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001312: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001312", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1312}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001312-%d", appliedAt.UnixNano()))
}
// SettleAccount001313 applies the pending adjustment recorded for ledger account 001313 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001313(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001313: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001313", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1313}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001313-%d", appliedAt.UnixNano()))
}
// SettleAccount001314 applies the pending adjustment recorded for ledger account 001314 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001314(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001314: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001314", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1314}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001314-%d", appliedAt.UnixNano()))
}
// SettleAccount001315 applies the pending adjustment recorded for ledger account 001315 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001315(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001315: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001315", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1315}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001315-%d", appliedAt.UnixNano()))
}
// SettleAccount001316 applies the pending adjustment recorded for ledger account 001316 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001316(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001316: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001316", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1316}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001316-%d", appliedAt.UnixNano()))
}
// SettleAccount001317 applies the pending adjustment recorded for ledger account 001317 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001317(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001317: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001317", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1317}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001317-%d", appliedAt.UnixNano()))
}
// SettleAccount001318 applies the pending adjustment recorded for ledger account 001318 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001318(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001318: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001318", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1318}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001318-%d", appliedAt.UnixNano()))
}
// SettleAccount001319 applies the pending adjustment recorded for ledger account 001319 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001319(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001319: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001319", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1319}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001319-%d", appliedAt.UnixNano()))
}
// SettleAccount001320 applies the pending adjustment recorded for ledger account 001320 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001320(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001320: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001320", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1320}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001320-%d", appliedAt.UnixNano()))
}
// SettleAccount001321 applies the pending adjustment recorded for ledger account 001321 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001321(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001321: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001321", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1321}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001321-%d", appliedAt.UnixNano()))
}
// SettleAccount001322 applies the pending adjustment recorded for ledger account 001322 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001322(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001322: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001322", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1322}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001322-%d", appliedAt.UnixNano()))
}
// SettleAccount001323 applies the pending adjustment recorded for ledger account 001323 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001323(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001323: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001323", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1323}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001323-%d", appliedAt.UnixNano()))
}
// SettleAccount001324 applies the pending adjustment recorded for ledger account 001324 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001324(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001324: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001324", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1324}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001324-%d", appliedAt.UnixNano()))
}
// SettleAccount001325 applies the pending adjustment recorded for ledger account 001325 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001325(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001325: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001325", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1325}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001325-%d", appliedAt.UnixNano()))
}
// SettleAccount001326 applies the pending adjustment recorded for ledger account 001326 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001326(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001326: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001326", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1326}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001326-%d", appliedAt.UnixNano()))
}
// SettleAccount001327 applies the pending adjustment recorded for ledger account 001327 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001327(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001327: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001327", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1327}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001327-%d", appliedAt.UnixNano()))
}
// SettleAccount001328 applies the pending adjustment recorded for ledger account 001328 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001328(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001328: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001328", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1328}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001328-%d", appliedAt.UnixNano()))
}
// SettleAccount001329 applies the pending adjustment recorded for ledger account 001329 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001329(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001329: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001329", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1329}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001329-%d", appliedAt.UnixNano()))
}
// SettleAccount001330 applies the pending adjustment recorded for ledger account 001330 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001330(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001330: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001330", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1330}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001330-%d", appliedAt.UnixNano()))
}
// SettleAccount001331 applies the pending adjustment recorded for ledger account 001331 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001331(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001331: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001331", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1331}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001331-%d", appliedAt.UnixNano()))
}
// SettleAccount001332 applies the pending adjustment recorded for ledger account 001332 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001332(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001332: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001332", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1332}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001332-%d", appliedAt.UnixNano()))
}
// SettleAccount001333 applies the pending adjustment recorded for ledger account 001333 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001333(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001333: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001333", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1333}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001333-%d", appliedAt.UnixNano()))
}
// SettleAccount001334 applies the pending adjustment recorded for ledger account 001334 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001334(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001334: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001334", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1334}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001334-%d", appliedAt.UnixNano()))
}
// SettleAccount001335 applies the pending adjustment recorded for ledger account 001335 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001335(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001335: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001335", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1335}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001335-%d", appliedAt.UnixNano()))
}
// SettleAccount001336 applies the pending adjustment recorded for ledger account 001336 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001336(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001336: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001336", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1336}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001336-%d", appliedAt.UnixNano()))
}
// SettleAccount001337 applies the pending adjustment recorded for ledger account 001337 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001337(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001337: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001337", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1337}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001337-%d", appliedAt.UnixNano()))
}
// SettleAccount001338 applies the pending adjustment recorded for ledger account 001338 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001338(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001338: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001338", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1338}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001338-%d", appliedAt.UnixNano()))
}
// SettleAccount001339 applies the pending adjustment recorded for ledger account 001339 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001339(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001339: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001339", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1339}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001339-%d", appliedAt.UnixNano()))
}
// SettleAccount001340 applies the pending adjustment recorded for ledger account 001340 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001340(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001340: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001340", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1340}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001340-%d", appliedAt.UnixNano()))
}
// SettleAccount001341 applies the pending adjustment recorded for ledger account 001341 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001341(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001341: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001341", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1341}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001341-%d", appliedAt.UnixNano()))
}
// SettleAccount001342 applies the pending adjustment recorded for ledger account 001342 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001342(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001342: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001342", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1342}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001342-%d", appliedAt.UnixNano()))
}
// SettleAccount001343 applies the pending adjustment recorded for ledger account 001343 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001343(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001343: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001343", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1343}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001343-%d", appliedAt.UnixNano()))
}
// SettleAccount001344 applies the pending adjustment recorded for ledger account 001344 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001344(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001344: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001344", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1344}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001344-%d", appliedAt.UnixNano()))
}
// SettleAccount001345 applies the pending adjustment recorded for ledger account 001345 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001345(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001345: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001345", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1345}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001345-%d", appliedAt.UnixNano()))
}
// SettleAccount001346 applies the pending adjustment recorded for ledger account 001346 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001346(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001346: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001346", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1346}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001346-%d", appliedAt.UnixNano()))
}
// SettleAccount001347 applies the pending adjustment recorded for ledger account 001347 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001347(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001347: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001347", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1347}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001347-%d", appliedAt.UnixNano()))
}
// SettleAccount001348 applies the pending adjustment recorded for ledger account 001348 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001348(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001348: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001348", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1348}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001348-%d", appliedAt.UnixNano()))
}
// SettleAccount001349 applies the pending adjustment recorded for ledger account 001349 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001349(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001349: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001349", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1349}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001349-%d", appliedAt.UnixNano()))
}
// SettleAccount001350 applies the pending adjustment recorded for ledger account 001350 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001350(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001350: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001350", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1350}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001350-%d", appliedAt.UnixNano()))
}
// SettleAccount001351 applies the pending adjustment recorded for ledger account 001351 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001351(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001351: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001351", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1351}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001351-%d", appliedAt.UnixNano()))
}
// SettleAccount001352 applies the pending adjustment recorded for ledger account 001352 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001352(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001352: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001352", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1352}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001352-%d", appliedAt.UnixNano()))
}
// SettleAccount001353 applies the pending adjustment recorded for ledger account 001353 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001353(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001353: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001353", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1353}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001353-%d", appliedAt.UnixNano()))
}
// SettleAccount001354 applies the pending adjustment recorded for ledger account 001354 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001354(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001354: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001354", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1354}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001354-%d", appliedAt.UnixNano()))
}
// SettleAccount001355 applies the pending adjustment recorded for ledger account 001355 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001355(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001355: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001355", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1355}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001355-%d", appliedAt.UnixNano()))
}
// SettleAccount001356 applies the pending adjustment recorded for ledger account 001356 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001356(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001356: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001356", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1356}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001356-%d", appliedAt.UnixNano()))
}
// SettleAccount001357 applies the pending adjustment recorded for ledger account 001357 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001357(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001357: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001357", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1357}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001357-%d", appliedAt.UnixNano()))
}
// SettleAccount001358 applies the pending adjustment recorded for ledger account 001358 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001358(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001358: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001358", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1358}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001358-%d", appliedAt.UnixNano()))
}
// SettleAccount001359 applies the pending adjustment recorded for ledger account 001359 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001359(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001359: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001359", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1359}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001359-%d", appliedAt.UnixNano()))
}
// SettleAccount001360 applies the pending adjustment recorded for ledger account 001360 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001360(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001360: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001360", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1360}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001360-%d", appliedAt.UnixNano()))
}
// SettleAccount001361 applies the pending adjustment recorded for ledger account 001361 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001361(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001361: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001361", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1361}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001361-%d", appliedAt.UnixNano()))
}
// SettleAccount001362 applies the pending adjustment recorded for ledger account 001362 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001362(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001362: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001362", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1362}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001362-%d", appliedAt.UnixNano()))
}
// SettleAccount001363 applies the pending adjustment recorded for ledger account 001363 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001363(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001363: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001363", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1363}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001363-%d", appliedAt.UnixNano()))
}
// SettleAccount001364 applies the pending adjustment recorded for ledger account 001364 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001364(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001364: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001364", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1364}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001364-%d", appliedAt.UnixNano()))
}
// SettleAccount001365 applies the pending adjustment recorded for ledger account 001365 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001365(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001365: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001365", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1365}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001365-%d", appliedAt.UnixNano()))
}
// SettleAccount001366 applies the pending adjustment recorded for ledger account 001366 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001366(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001366: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001366", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1366}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001366-%d", appliedAt.UnixNano()))
}
// SettleAccount001367 applies the pending adjustment recorded for ledger account 001367 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001367(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001367: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001367", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1367}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001367-%d", appliedAt.UnixNano()))
}
// SettleAccount001368 applies the pending adjustment recorded for ledger account 001368 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001368(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001368: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001368", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1368}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001368-%d", appliedAt.UnixNano()))
}
// SettleAccount001369 applies the pending adjustment recorded for ledger account 001369 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001369(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001369: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001369", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1369}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001369-%d", appliedAt.UnixNano()))
}
// SettleAccount001370 applies the pending adjustment recorded for ledger account 001370 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001370(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001370: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001370", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1370}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001370-%d", appliedAt.UnixNano()))
}
// SettleAccount001371 applies the pending adjustment recorded for ledger account 001371 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001371(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001371: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001371", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1371}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001371-%d", appliedAt.UnixNano()))
}
// SettleAccount001372 applies the pending adjustment recorded for ledger account 001372 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001372(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001372: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001372", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1372}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001372-%d", appliedAt.UnixNano()))
}
// SettleAccount001373 applies the pending adjustment recorded for ledger account 001373 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001373(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001373: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001373", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1373}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001373-%d", appliedAt.UnixNano()))
}
// SettleAccount001374 applies the pending adjustment recorded for ledger account 001374 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001374(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001374: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001374", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1374}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001374-%d", appliedAt.UnixNano()))
}
// SettleAccount001375 applies the pending adjustment recorded for ledger account 001375 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001375(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001375: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001375", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1375}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001375-%d", appliedAt.UnixNano()))
}
// SettleAccount001376 applies the pending adjustment recorded for ledger account 001376 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001376(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001376: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001376", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1376}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001376-%d", appliedAt.UnixNano()))
}
// SettleAccount001377 applies the pending adjustment recorded for ledger account 001377 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001377(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001377: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001377", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1377}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001377-%d", appliedAt.UnixNano()))
}
// SettleAccount001378 applies the pending adjustment recorded for ledger account 001378 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001378(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001378: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001378", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1378}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001378-%d", appliedAt.UnixNano()))
}
// SettleAccount001379 applies the pending adjustment recorded for ledger account 001379 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001379(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001379: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001379", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1379}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001379-%d", appliedAt.UnixNano()))
}
// SettleAccount001380 applies the pending adjustment recorded for ledger account 001380 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001380(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001380: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001380", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1380}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001380-%d", appliedAt.UnixNano()))
}
// SettleAccount001381 applies the pending adjustment recorded for ledger account 001381 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001381(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001381: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001381", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1381}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001381-%d", appliedAt.UnixNano()))
}
// SettleAccount001382 applies the pending adjustment recorded for ledger account 001382 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001382(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001382: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001382", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1382}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001382-%d", appliedAt.UnixNano()))
}
// SettleAccount001383 applies the pending adjustment recorded for ledger account 001383 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001383(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001383: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001383", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1383}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001383-%d", appliedAt.UnixNano()))
}
// SettleAccount001384 applies the pending adjustment recorded for ledger account 001384 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001384(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001384: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001384", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1384}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001384-%d", appliedAt.UnixNano()))
}
// SettleAccount001385 applies the pending adjustment recorded for ledger account 001385 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001385(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001385: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001385", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1385}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001385-%d", appliedAt.UnixNano()))
}
// SettleAccount001386 applies the pending adjustment recorded for ledger account 001386 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001386(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001386: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001386", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1386}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001386-%d", appliedAt.UnixNano()))
}
// SettleAccount001387 applies the pending adjustment recorded for ledger account 001387 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001387(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001387: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001387", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1387}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001387-%d", appliedAt.UnixNano()))
}
// SettleAccount001388 applies the pending adjustment recorded for ledger account 001388 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001388(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001388: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001388", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1388}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001388-%d", appliedAt.UnixNano()))
}
// SettleAccount001389 applies the pending adjustment recorded for ledger account 001389 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001389(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001389: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001389", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1389}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001389-%d", appliedAt.UnixNano()))
}
// SettleAccount001390 applies the pending adjustment recorded for ledger account 001390 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001390(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001390: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001390", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1390}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001390-%d", appliedAt.UnixNano()))
}
// SettleAccount001391 applies the pending adjustment recorded for ledger account 001391 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001391(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001391: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001391", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1391}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001391-%d", appliedAt.UnixNano()))
}
// SettleAccount001392 applies the pending adjustment recorded for ledger account 001392 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001392(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001392: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001392", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1392}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001392-%d", appliedAt.UnixNano()))
}
// SettleAccount001393 applies the pending adjustment recorded for ledger account 001393 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001393(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001393: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001393", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1393}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001393-%d", appliedAt.UnixNano()))
}
// SettleAccount001394 applies the pending adjustment recorded for ledger account 001394 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001394(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001394: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001394", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1394}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001394-%d", appliedAt.UnixNano()))
}
// SettleAccount001395 applies the pending adjustment recorded for ledger account 001395 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001395(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001395: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001395", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1395}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001395-%d", appliedAt.UnixNano()))
}
// SettleAccount001396 applies the pending adjustment recorded for ledger account 001396 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001396(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001396: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001396", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1396}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001396-%d", appliedAt.UnixNano()))
}
// SettleAccount001397 applies the pending adjustment recorded for ledger account 001397 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001397(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001397: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001397", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1397}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001397-%d", appliedAt.UnixNano()))
}
// SettleAccount001398 applies the pending adjustment recorded for ledger account 001398 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001398(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001398: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001398", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1398}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001398-%d", appliedAt.UnixNano()))
}
// SettleAccount001399 applies the pending adjustment recorded for ledger account 001399 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001399(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001399: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001399", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1399}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001399-%d", appliedAt.UnixNano()))
}
// SettleAccount001400 applies the pending adjustment recorded for ledger account 001400 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001400(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001400: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001400", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1400}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001400-%d", appliedAt.UnixNano()))
}
// SettleAccount001401 applies the pending adjustment recorded for ledger account 001401 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001401(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001401: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001401", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1401}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001401-%d", appliedAt.UnixNano()))
}
// SettleAccount001402 applies the pending adjustment recorded for ledger account 001402 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001402(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001402: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001402", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1402}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001402-%d", appliedAt.UnixNano()))
}
// SettleAccount001403 applies the pending adjustment recorded for ledger account 001403 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001403(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001403: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001403", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1403}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001403-%d", appliedAt.UnixNano()))
}
// SettleAccount001404 applies the pending adjustment recorded for ledger account 001404 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001404(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001404: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001404", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1404}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001404-%d", appliedAt.UnixNano()))
}
// SettleAccount001405 applies the pending adjustment recorded for ledger account 001405 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001405(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001405: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001405", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1405}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001405-%d", appliedAt.UnixNano()))
}
// SettleAccount001406 applies the pending adjustment recorded for ledger account 001406 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001406(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001406: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001406", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1406}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001406-%d", appliedAt.UnixNano()))
}
// SettleAccount001407 applies the pending adjustment recorded for ledger account 001407 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001407(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001407: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001407", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1407}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001407-%d", appliedAt.UnixNano()))
}
// SettleAccount001408 applies the pending adjustment recorded for ledger account 001408 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001408(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001408: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001408", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1408}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001408-%d", appliedAt.UnixNano()))
}
// SettleAccount001409 applies the pending adjustment recorded for ledger account 001409 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001409(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001409: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001409", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1409}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001409-%d", appliedAt.UnixNano()))
}
// SettleAccount001410 applies the pending adjustment recorded for ledger account 001410 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001410(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001410: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001410", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1410}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001410-%d", appliedAt.UnixNano()))
}
// SettleAccount001411 applies the pending adjustment recorded for ledger account 001411 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001411(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001411: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001411", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1411}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001411-%d", appliedAt.UnixNano()))
}
// SettleAccount001412 applies the pending adjustment recorded for ledger account 001412 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001412(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001412: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001412", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1412}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001412-%d", appliedAt.UnixNano()))
}
// SettleAccount001413 applies the pending adjustment recorded for ledger account 001413 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001413(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001413: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001413", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1413}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001413-%d", appliedAt.UnixNano()))
}
// SettleAccount001414 applies the pending adjustment recorded for ledger account 001414 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001414(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001414: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001414", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1414}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001414-%d", appliedAt.UnixNano()))
}
// SettleAccount001415 applies the pending adjustment recorded for ledger account 001415 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001415(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001415: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001415", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1415}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001415-%d", appliedAt.UnixNano()))
}
// SettleAccount001416 applies the pending adjustment recorded for ledger account 001416 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001416(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001416: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001416", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1416}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001416-%d", appliedAt.UnixNano()))
}
// SettleAccount001417 applies the pending adjustment recorded for ledger account 001417 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001417(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001417: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001417", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1417}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001417-%d", appliedAt.UnixNano()))
}
// SettleAccount001418 applies the pending adjustment recorded for ledger account 001418 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001418(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001418: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001418", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1418}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001418-%d", appliedAt.UnixNano()))
}
// SettleAccount001419 applies the pending adjustment recorded for ledger account 001419 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001419(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001419: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001419", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1419}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001419-%d", appliedAt.UnixNano()))
}
// SettleAccount001420 applies the pending adjustment recorded for ledger account 001420 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001420(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001420: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001420", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1420}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001420-%d", appliedAt.UnixNano()))
}
// SettleAccount001421 applies the pending adjustment recorded for ledger account 001421 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001421(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001421: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001421", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1421}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001421-%d", appliedAt.UnixNano()))
}
// SettleAccount001422 applies the pending adjustment recorded for ledger account 001422 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001422(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001422: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001422", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1422}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001422-%d", appliedAt.UnixNano()))
}
// SettleAccount001423 applies the pending adjustment recorded for ledger account 001423 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001423(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001423: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001423", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1423}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001423-%d", appliedAt.UnixNano()))
}
// SettleAccount001424 applies the pending adjustment recorded for ledger account 001424 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001424(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001424: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001424", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1424}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001424-%d", appliedAt.UnixNano()))
}
// SettleAccount001425 applies the pending adjustment recorded for ledger account 001425 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001425(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001425: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001425", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1425}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001425-%d", appliedAt.UnixNano()))
}
// SettleAccount001426 applies the pending adjustment recorded for ledger account 001426 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001426(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001426: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001426", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1426}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001426-%d", appliedAt.UnixNano()))
}
// SettleAccount001427 applies the pending adjustment recorded for ledger account 001427 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001427(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001427: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001427", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1427}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001427-%d", appliedAt.UnixNano()))
}
// SettleAccount001428 applies the pending adjustment recorded for ledger account 001428 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001428(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001428: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001428", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1428}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001428-%d", appliedAt.UnixNano()))
}
// SettleAccount001429 applies the pending adjustment recorded for ledger account 001429 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001429(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001429: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001429", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1429}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001429-%d", appliedAt.UnixNano()))
}
// SettleAccount001430 applies the pending adjustment recorded for ledger account 001430 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001430(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001430: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001430", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1430}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001430-%d", appliedAt.UnixNano()))
}
// SettleAccount001431 applies the pending adjustment recorded for ledger account 001431 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001431(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001431: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001431", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1431}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001431-%d", appliedAt.UnixNano()))
}
// SettleAccount001432 applies the pending adjustment recorded for ledger account 001432 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001432(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001432: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001432", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1432}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001432-%d", appliedAt.UnixNano()))
}
// SettleAccount001433 applies the pending adjustment recorded for ledger account 001433 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001433(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001433: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001433", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1433}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001433-%d", appliedAt.UnixNano()))
}
// SettleAccount001434 applies the pending adjustment recorded for ledger account 001434 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001434(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001434: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001434", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1434}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001434-%d", appliedAt.UnixNano()))
}
// SettleAccount001435 applies the pending adjustment recorded for ledger account 001435 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001435(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001435: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001435", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1435}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001435-%d", appliedAt.UnixNano()))
}
// SettleAccount001436 applies the pending adjustment recorded for ledger account 001436 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001436(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001436: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001436", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1436}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001436-%d", appliedAt.UnixNano()))
}
// SettleAccount001437 applies the pending adjustment recorded for ledger account 001437 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001437(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001437: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001437", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1437}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001437-%d", appliedAt.UnixNano()))
}
// SettleAccount001438 applies the pending adjustment recorded for ledger account 001438 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001438(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001438: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001438", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1438}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001438-%d", appliedAt.UnixNano()))
}
// SettleAccount001439 applies the pending adjustment recorded for ledger account 001439 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001439(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001439: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001439", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1439}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001439-%d", appliedAt.UnixNano()))
}
// SettleAccount001440 applies the pending adjustment recorded for ledger account 001440 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001440(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001440: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001440", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1440}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001440-%d", appliedAt.UnixNano()))
}
// SettleAccount001441 applies the pending adjustment recorded for ledger account 001441 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001441(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001441: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001441", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1441}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001441-%d", appliedAt.UnixNano()))
}
// SettleAccount001442 applies the pending adjustment recorded for ledger account 001442 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001442(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001442: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001442", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1442}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001442-%d", appliedAt.UnixNano()))
}
// SettleAccount001443 applies the pending adjustment recorded for ledger account 001443 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001443(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001443: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001443", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1443}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001443-%d", appliedAt.UnixNano()))
}
// SettleAccount001444 applies the pending adjustment recorded for ledger account 001444 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001444(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001444: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001444", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1444}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001444-%d", appliedAt.UnixNano()))
}
// SettleAccount001445 applies the pending adjustment recorded for ledger account 001445 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001445(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001445: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001445", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1445}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001445-%d", appliedAt.UnixNano()))
}
// SettleAccount001446 applies the pending adjustment recorded for ledger account 001446 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001446(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001446: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001446", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1446}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001446-%d", appliedAt.UnixNano()))
}
// SettleAccount001447 applies the pending adjustment recorded for ledger account 001447 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001447(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001447: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001447", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1447}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001447-%d", appliedAt.UnixNano()))
}
// SettleAccount001448 applies the pending adjustment recorded for ledger account 001448 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001448(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001448: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001448", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1448}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001448-%d", appliedAt.UnixNano()))
}
// SettleAccount001449 applies the pending adjustment recorded for ledger account 001449 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001449(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001449: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001449", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1449}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001449-%d", appliedAt.UnixNano()))
}
// SettleAccount001450 applies the pending adjustment recorded for ledger account 001450 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001450(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001450: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001450", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1450}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001450-%d", appliedAt.UnixNano()))
}
// SettleAccount001451 applies the pending adjustment recorded for ledger account 001451 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001451(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001451: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001451", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1451}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001451-%d", appliedAt.UnixNano()))
}
// SettleAccount001452 applies the pending adjustment recorded for ledger account 001452 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001452(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001452: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001452", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1452}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001452-%d", appliedAt.UnixNano()))
}
// SettleAccount001453 applies the pending adjustment recorded for ledger account 001453 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001453(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001453: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001453", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1453}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001453-%d", appliedAt.UnixNano()))
}
// SettleAccount001454 applies the pending adjustment recorded for ledger account 001454 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001454(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001454: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001454", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1454}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001454-%d", appliedAt.UnixNano()))
}
// SettleAccount001455 applies the pending adjustment recorded for ledger account 001455 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001455(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001455: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001455", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1455}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001455-%d", appliedAt.UnixNano()))
}
// SettleAccount001456 applies the pending adjustment recorded for ledger account 001456 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001456(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001456: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001456", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1456}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001456-%d", appliedAt.UnixNano()))
}
// SettleAccount001457 applies the pending adjustment recorded for ledger account 001457 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001457(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001457: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001457", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1457}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001457-%d", appliedAt.UnixNano()))
}
// SettleAccount001458 applies the pending adjustment recorded for ledger account 001458 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001458(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001458: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001458", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1458}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001458-%d", appliedAt.UnixNano()))
}
// SettleAccount001459 applies the pending adjustment recorded for ledger account 001459 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001459(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001459: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001459", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1459}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001459-%d", appliedAt.UnixNano()))
}
// SettleAccount001460 applies the pending adjustment recorded for ledger account 001460 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001460(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001460: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001460", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1460}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001460-%d", appliedAt.UnixNano()))
}
// SettleAccount001461 applies the pending adjustment recorded for ledger account 001461 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001461(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001461: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001461", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1461}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001461-%d", appliedAt.UnixNano()))
}
// SettleAccount001462 applies the pending adjustment recorded for ledger account 001462 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001462(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001462: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001462", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1462}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001462-%d", appliedAt.UnixNano()))
}
// SettleAccount001463 applies the pending adjustment recorded for ledger account 001463 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001463(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001463: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001463", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1463}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001463-%d", appliedAt.UnixNano()))
}
// SettleAccount001464 applies the pending adjustment recorded for ledger account 001464 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001464(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001464: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001464", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1464}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001464-%d", appliedAt.UnixNano()))
}
// SettleAccount001465 applies the pending adjustment recorded for ledger account 001465 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001465(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001465: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001465", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1465}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001465-%d", appliedAt.UnixNano()))
}
// SettleAccount001466 applies the pending adjustment recorded for ledger account 001466 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001466(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001466: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001466", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1466}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001466-%d", appliedAt.UnixNano()))
}
// SettleAccount001467 applies the pending adjustment recorded for ledger account 001467 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001467(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001467: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001467", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1467}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001467-%d", appliedAt.UnixNano()))
}
// SettleAccount001468 applies the pending adjustment recorded for ledger account 001468 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001468(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001468: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001468", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1468}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001468-%d", appliedAt.UnixNano()))
}
// SettleAccount001469 applies the pending adjustment recorded for ledger account 001469 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001469(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001469: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001469", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1469}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001469-%d", appliedAt.UnixNano()))
}
// SettleAccount001470 applies the pending adjustment recorded for ledger account 001470 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001470(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001470: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001470", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1470}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001470-%d", appliedAt.UnixNano()))
}
// SettleAccount001471 applies the pending adjustment recorded for ledger account 001471 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001471(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001471: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001471", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1471}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001471-%d", appliedAt.UnixNano()))
}
// SettleAccount001472 applies the pending adjustment recorded for ledger account 001472 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001472(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001472: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001472", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1472}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001472-%d", appliedAt.UnixNano()))
}
// SettleAccount001473 applies the pending adjustment recorded for ledger account 001473 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001473(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001473: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001473", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1473}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001473-%d", appliedAt.UnixNano()))
}
// SettleAccount001474 applies the pending adjustment recorded for ledger account 001474 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001474(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001474: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001474", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1474}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001474-%d", appliedAt.UnixNano()))
}
// SettleAccount001475 applies the pending adjustment recorded for ledger account 001475 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001475(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001475: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001475", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1475}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001475-%d", appliedAt.UnixNano()))
}
// SettleAccount001476 applies the pending adjustment recorded for ledger account 001476 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001476(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001476: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001476", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1476}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001476-%d", appliedAt.UnixNano()))
}
// SettleAccount001477 applies the pending adjustment recorded for ledger account 001477 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001477(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001477: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001477", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1477}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001477-%d", appliedAt.UnixNano()))
}
// SettleAccount001478 applies the pending adjustment recorded for ledger account 001478 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001478(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001478: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001478", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1478}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001478-%d", appliedAt.UnixNano()))
}
// SettleAccount001479 applies the pending adjustment recorded for ledger account 001479 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001479(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001479: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001479", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1479}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001479-%d", appliedAt.UnixNano()))
}
// SettleAccount001480 applies the pending adjustment recorded for ledger account 001480 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001480(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001480: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001480", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1480}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001480-%d", appliedAt.UnixNano()))
}
// SettleAccount001481 applies the pending adjustment recorded for ledger account 001481 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001481(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001481: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001481", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1481}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001481-%d", appliedAt.UnixNano()))
}
// SettleAccount001482 applies the pending adjustment recorded for ledger account 001482 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001482(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001482: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001482", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1482}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001482-%d", appliedAt.UnixNano()))
}
// SettleAccount001483 applies the pending adjustment recorded for ledger account 001483 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001483(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001483: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001483", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1483}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001483-%d", appliedAt.UnixNano()))
}
// SettleAccount001484 applies the pending adjustment recorded for ledger account 001484 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001484(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001484: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001484", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1484}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001484-%d", appliedAt.UnixNano()))
}
// SettleAccount001485 applies the pending adjustment recorded for ledger account 001485 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001485(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001485: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001485", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1485}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001485-%d", appliedAt.UnixNano()))
}
// SettleAccount001486 applies the pending adjustment recorded for ledger account 001486 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001486(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001486: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001486", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1486}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001486-%d", appliedAt.UnixNano()))
}
// SettleAccount001487 applies the pending adjustment recorded for ledger account 001487 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001487(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001487: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001487", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1487}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001487-%d", appliedAt.UnixNano()))
}
// SettleAccount001488 applies the pending adjustment recorded for ledger account 001488 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001488(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001488: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001488", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1488}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001488-%d", appliedAt.UnixNano()))
}
// SettleAccount001489 applies the pending adjustment recorded for ledger account 001489 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001489(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001489: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001489", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1489}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001489-%d", appliedAt.UnixNano()))
}
// SettleAccount001490 applies the pending adjustment recorded for ledger account 001490 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001490(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001490: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001490", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1490}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001490-%d", appliedAt.UnixNano()))
}
// SettleAccount001491 applies the pending adjustment recorded for ledger account 001491 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001491(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001491: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001491", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1491}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001491-%d", appliedAt.UnixNano()))
}
// SettleAccount001492 applies the pending adjustment recorded for ledger account 001492 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001492(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001492: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001492", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1492}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001492-%d", appliedAt.UnixNano()))
}
// SettleAccount001493 applies the pending adjustment recorded for ledger account 001493 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001493(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001493: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001493", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1493}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001493-%d", appliedAt.UnixNano()))
}
// SettleAccount001494 applies the pending adjustment recorded for ledger account 001494 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001494(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001494: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001494", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1494}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001494-%d", appliedAt.UnixNano()))
}
// SettleAccount001495 applies the pending adjustment recorded for ledger account 001495 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001495(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001495: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001495", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1495}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001495-%d", appliedAt.UnixNano()))
}
// SettleAccount001496 applies the pending adjustment recorded for ledger account 001496 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001496(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001496: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001496", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1496}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001496-%d", appliedAt.UnixNano()))
}
// SettleAccount001497 applies the pending adjustment recorded for ledger account 001497 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001497(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001497: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001497", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1497}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001497-%d", appliedAt.UnixNano()))
}
// SettleAccount001498 applies the pending adjustment recorded for ledger account 001498 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001498(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001498: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001498", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1498}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001498-%d", appliedAt.UnixNano()))
}
// SettleAccount001499 applies the pending adjustment recorded for ledger account 001499 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001499(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001499: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001499", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1499}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001499-%d", appliedAt.UnixNano()))
}
// SettleAccount001500 applies the pending adjustment recorded for ledger account 001500 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001500(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001500: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001500", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1500}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001500-%d", appliedAt.UnixNano()))
}
// SettleAccount001501 applies the pending adjustment recorded for ledger account 001501 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001501(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001501: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001501", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1501}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001501-%d", appliedAt.UnixNano()))
}
// SettleAccount001502 applies the pending adjustment recorded for ledger account 001502 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001502(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001502: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001502", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1502}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001502-%d", appliedAt.UnixNano()))
}
// SettleAccount001503 applies the pending adjustment recorded for ledger account 001503 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001503(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001503: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001503", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1503}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001503-%d", appliedAt.UnixNano()))
}
// SettleAccount001504 applies the pending adjustment recorded for ledger account 001504 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001504(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001504: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001504", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1504}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001504-%d", appliedAt.UnixNano()))
}
// SettleAccount001505 applies the pending adjustment recorded for ledger account 001505 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001505(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001505: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001505", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1505}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001505-%d", appliedAt.UnixNano()))
}
// SettleAccount001506 applies the pending adjustment recorded for ledger account 001506 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001506(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001506: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001506", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1506}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001506-%d", appliedAt.UnixNano()))
}
// SettleAccount001507 applies the pending adjustment recorded for ledger account 001507 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001507(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001507: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001507", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1507}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001507-%d", appliedAt.UnixNano()))
}
// SettleAccount001508 applies the pending adjustment recorded for ledger account 001508 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001508(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001508: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001508", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1508}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001508-%d", appliedAt.UnixNano()))
}
// SettleAccount001509 applies the pending adjustment recorded for ledger account 001509 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001509(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001509: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001509", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1509}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001509-%d", appliedAt.UnixNano()))
}
// SettleAccount001510 applies the pending adjustment recorded for ledger account 001510 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001510(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001510: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001510", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1510}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001510-%d", appliedAt.UnixNano()))
}
// SettleAccount001511 applies the pending adjustment recorded for ledger account 001511 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001511(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001511: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001511", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1511}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001511-%d", appliedAt.UnixNano()))
}
// SettleAccount001512 applies the pending adjustment recorded for ledger account 001512 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001512(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001512: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001512", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1512}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001512-%d", appliedAt.UnixNano()))
}
// SettleAccount001513 applies the pending adjustment recorded for ledger account 001513 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001513(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001513: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001513", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1513}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001513-%d", appliedAt.UnixNano()))
}
// SettleAccount001514 applies the pending adjustment recorded for ledger account 001514 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001514(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001514: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001514", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1514}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001514-%d", appliedAt.UnixNano()))
}
// SettleAccount001515 applies the pending adjustment recorded for ledger account 001515 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001515(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001515: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001515", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1515}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001515-%d", appliedAt.UnixNano()))
}
// SettleAccount001516 applies the pending adjustment recorded for ledger account 001516 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001516(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001516: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001516", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1516}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001516-%d", appliedAt.UnixNano()))
}
// SettleAccount001517 applies the pending adjustment recorded for ledger account 001517 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001517(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001517: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001517", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1517}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001517-%d", appliedAt.UnixNano()))
}
// SettleAccount001518 applies the pending adjustment recorded for ledger account 001518 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001518(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001518: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001518", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1518}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001518-%d", appliedAt.UnixNano()))
}
// SettleAccount001519 applies the pending adjustment recorded for ledger account 001519 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001519(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001519: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001519", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1519}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001519-%d", appliedAt.UnixNano()))
}
// SettleAccount001520 applies the pending adjustment recorded for ledger account 001520 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001520(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001520: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001520", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1520}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001520-%d", appliedAt.UnixNano()))
}
// SettleAccount001521 applies the pending adjustment recorded for ledger account 001521 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001521(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001521: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001521", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1521}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001521-%d", appliedAt.UnixNano()))
}
// SettleAccount001522 applies the pending adjustment recorded for ledger account 001522 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001522(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001522: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001522", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1522}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001522-%d", appliedAt.UnixNano()))
}
// SettleAccount001523 applies the pending adjustment recorded for ledger account 001523 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001523(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001523: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001523", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1523}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001523-%d", appliedAt.UnixNano()))
}
// SettleAccount001524 applies the pending adjustment recorded for ledger account 001524 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001524(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001524: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001524", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1524}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001524-%d", appliedAt.UnixNano()))
}
// SettleAccount001525 applies the pending adjustment recorded for ledger account 001525 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001525(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001525: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001525", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1525}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001525-%d", appliedAt.UnixNano()))
}
// SettleAccount001526 applies the pending adjustment recorded for ledger account 001526 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001526(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001526: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001526", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1526}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001526-%d", appliedAt.UnixNano()))
}
// SettleAccount001527 applies the pending adjustment recorded for ledger account 001527 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001527(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001527: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001527", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1527}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001527-%d", appliedAt.UnixNano()))
}
// SettleAccount001528 applies the pending adjustment recorded for ledger account 001528 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001528(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001528: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001528", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1528}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001528-%d", appliedAt.UnixNano()))
}
// SettleAccount001529 applies the pending adjustment recorded for ledger account 001529 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001529(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001529: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001529", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1529}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001529-%d", appliedAt.UnixNano()))
}
// SettleAccount001530 applies the pending adjustment recorded for ledger account 001530 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001530(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001530: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001530", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1530}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001530-%d", appliedAt.UnixNano()))
}
// SettleAccount001531 applies the pending adjustment recorded for ledger account 001531 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001531(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001531: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001531", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1531}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001531-%d", appliedAt.UnixNano()))
}
// SettleAccount001532 applies the pending adjustment recorded for ledger account 001532 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001532(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001532: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001532", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1532}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001532-%d", appliedAt.UnixNano()))
}
// SettleAccount001533 applies the pending adjustment recorded for ledger account 001533 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001533(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001533: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001533", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1533}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001533-%d", appliedAt.UnixNano()))
}
// SettleAccount001534 applies the pending adjustment recorded for ledger account 001534 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001534(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001534: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001534", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1534}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001534-%d", appliedAt.UnixNano()))
}
// SettleAccount001535 applies the pending adjustment recorded for ledger account 001535 at the given instant and returns the resulting balance in minor currency units.
func SettleAccount001535(ctx context.Context, ledger *Ledger, accountID string, amountMinorUnits int64, appliedAt time.Time) (int64, error) {
	currentBalanceMinorUnits, err := ledger.BalanceAt(ctx, accountID, appliedAt)
	if err != nil {
		return 0, fmt.Errorf("settle account 001535: reading the balance of %q at %s: %w", accountID, appliedAt.Format(time.RFC3339), err)
	}
	auditRecord := AuditRecord{Account: accountID, Operation: "settlement-001535", RequestedAt: appliedAt, PreviousBalanceMinorUnits: currentBalanceMinorUnits, AdjustmentMinorUnits: amountMinorUnits, Source: "ledger/part_005.go", Sequence: 1535}
	return ledger.ApplyAdjustment(ctx, auditRecord, currentBalanceMinorUnits+amountMinorUnits, fmt.Sprintf("settlement-001535-%d", appliedAt.UnixNano()))
}

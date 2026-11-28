# TerraMind Studio — Recovery & Backup Runbook (Phase 3 Release Reference)

**Authoritative Repository:** `/home/fuadyahya/terramind-phase1`  
**Recovery Bundle Vault:** `/home/fuadyahya/terramind_recovery/`  
**Database Backup Directory:** `/home/fuadyahya/terramind-phase1/database/backups/`

> **Non-Negotiable Safeguard:** Never run destructive recovery drills against `/home/fuadyahya/terramind-phase1/database/terramind.db` or `delivery/`. Always test recovery procedures in an isolated temporary directory first.

---

## 1. Preventive Backup Procedures

### 1.1 Consistent SQLite Online Backup (`0600` Permissions)
Uses SQLite's online backup API via `DatabaseManager.backup()` and verifies `PRAGMA integrity_check`:
```bash
cd /home/fuadyahya/terramind-phase1
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
.venv/bin/python - <<PY
import sqlite3
from pathlib import Path
from database import DatabaseManager

mgr = DatabaseManager(Path("database/terramind.db"))
out = mgr.backup(Path(f"database/backups/terramind_backup_${STAMP}.db"))
conn = sqlite3.connect(f"file:{out}?mode=ro&immutable=1", uri=True)
assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
conn.close()
print("Verified 0600 backup:", out)
PY
```

### 1.2 Offline Full-Repository Git Bundle
```bash
cd /home/fuadyahya/terramind-phase1
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BUNDLE="/home/fuadyahya/terramind_recovery/terramind-studio-${STAMP}.bundle"
git bundle create "$BUNDLE" --all
git bundle verify "$BUNDLE"
sha256sum "$BUNDLE"
```

### 1.3 Verified Episode & Asset Archive
```bash
tar -czf "/home/fuadyahya/terramind_recovery/terramind-assets-${STAMP}.tar.gz" \
  -C /home/fuadyahya/terramind-phase1 config/golden_reference_manifest.json delivery/jobs
chmod 600 "/home/fuadyahya/terramind_recovery/terramind-assets-${STAMP}.tar.gz"
```

---

## 2. Application Crash, Power Loss & Interrupted-Job Recovery

When the Screening Room server or a render worker terminates unexpectedly (power loss, `SIGKILL`, host reboot):

1. **Start Screening Room** (`scripts/start_screening_room.sh`).
2. **Trigger Automated Restart Recovery** (via UI **System Health → `Scan & Recover Interrupted Jobs`** or CLI):
   ```bash
   curl -sS -X POST http://127.0.0.1:8080/api/episodes/recover-restart | python3 -m json.tool
   ```
   *What this does deterministically:*
   - Detects dead-PID `job.lock` files across `delivery/jobs/*` and removes only stale locks (live PIDs are never touched).
   - Removes partial `.tmp.*` image/JSON scratch files (`cleanup_temp_artifacts`) without deleting completed stage outputs.
   - Marks orphaned `RUNNING` jobs as `FAILED` (`InterruptedByRestart`) so they appear in `Failed & Recoverable Jobs`.
   - Reconciles `CheckpointStore` (`RUNNING` → `RECOVERABLE` and SHA-256 verification of all `PASSED` stage outputs) and recovers stalled `ProductionOrchestrator` Daily Queue slots.
3. **Resume or Retry From Checkpoint:**
   - Open the interrupted episode in **Production Monitor** and click **`Resume from checkpoint ↻`** (reuses all upstream `PASSED` stages whose on-disk artifacts match their recorded SHA-256) or **`Retry failed stage`**.

---

## 3. Corrupted SQLite Database Recovery Procedure

If `PRAGMA integrity_check` or **System Health** reports SQLite corruption:

1. **Stop the Screening Room server** so no writer holds `database/terramind.db`.
2. **Quarantine (never delete) the damaged DB files:**
   ```bash
   cd /home/fuadyahya/terramind-phase1/database
   STAMP=$(date -u +%Y%m%dT%H%M%SZ)
   mkdir -p quarantined_${STAMP}
   mv terramind.db terramind.db-wal terramind.db-shm quarantined_${STAMP}/ 2>/dev/null || true
   ```
3. **Verify the latest clean backup in immutable read-only mode before restoring:**
   ```bash
   LATEST_BK=$(ls -1t /home/fuadyahya/terramind-phase1/database/backups/*.db | head -n 1)
   sqlite3 "file:${LATEST_BK}?mode=ro&immutable=1" "PRAGMA integrity_check; PRAGMA foreign_key_check;"
   ```
4. **Restore backup & re-synchronize on-disk job directories:**
   ```bash
   cp -p "$LATEST_BK" /home/fuadyahya/terramind-phase1/database/terramind.db
   chmod 600 /home/fuadyahya/terramind-phase1/database/terramind.db
   cd /home/fuadyahya/terramind-phase1
   .venv/bin/python scripts/init_database.py --sync
   ```
5. **Verify relational & approval integrity:**
   - Note: any episode whose `film.mp4` or `production_report.json` changed after the backup timestamp will automatically show `Approval Invalidated` (`PENDING_HUMAN_REVIEW`) and require fresh human sign-off before delivery.

---

## 4. Full Repository Restoration From Offline Git Bundle

If the working repository is lost or damaged and GitHub is unreachable:

```bash
# 1. Verify bundle integrity
BUNDLE="/home/fuadyahya/terramind_recovery/terramind-phase3-baseline-20261127T053829Z.bundle"
git bundle verify "$BUNDLE"

# 2. Clone into a clean target directory
git clone "$BUNDLE" /home/fuadyahya/terramind-restored
cd /home/fuadyahya/terramind-restored
git checkout phase3-qa-stress-release

# 3. Provision .venv, restore .env (0600) and latest verified SQLite backup, then run pre-flight
scripts/bootstrap_ubuntu.sh --no-apt --with-tts
.venv/bin/python studio.py doctor
```

---

## 5. Corrupted Scene Asset Replacement

If a single scene plate PNG in a job directory is corrupted or rejected during human visual review:
1. Open the episode in **Production Monitor → Editorial review & approval → Visual assets & replacement**.
2. Select the target scene (`Scene 1`–`Scene 6`), choose a valid `720×1280` PNG, and click **`Replace Plate PNG`**.
3. The server validates PNG headers and dimensions via Pillow, writes atomically, updates `assets/asset_manifest.json` SHA-256 and `replacement_history`, and **automatically invalidates any prior approvals** so the episode must be re-rendered/re-approved by a human before delivery.

---

## 6. CredentialVault Migration (`tmv1:` → `tmv2:` AES-256-GCM) & Rollback

By default, `CredentialVault` uses `tmv1:` so existing deployments experience zero silent format changes. When `cryptography>=42.0` is installed in `.venv`, operators can migrate stored platform OAuth tokens to `tmv2:` (`AES-256-GCM`, 600k PBKDF2-SHA256 iterations, 96-bit nonce, AAD):

### 6.1 Verified Migration
```bash
cd /home/fuadyahya/terramind-phase1
.venv/bin/python - <<'PY'
from pathlib import Path
from database import DatabaseManager
from publishing.credentials import CredentialVault, migrate_vault_records

db = DatabaseManager(Path("database/terramind.db"))
vault = CredentialVault()
res = migrate_vault_records(db, vault, target_version="tmv2")
print("Migration result:", res)
PY
```
*(Automatically writes a `0600` pre-migration JSON backup and verifies read-back decryption equality on every row before committing.)*

### 6.2 Verified Rollback
```bash
cd /home/fuadyahya/terramind-phase1
.venv/bin/python - <<'PY'
from pathlib import Path
from database import DatabaseManager
from publishing.credentials import CredentialVault, rollback_vault_records

db = DatabaseManager(Path("database/terramind.db"))
vault = CredentialVault()
res = rollback_vault_records(db, vault, backup_path=Path("<PATH_TO_0600_VAULT_BACKUP_JSON>"))
print("Rollback result:", res)
PY
```

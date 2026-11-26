# TerraMind Studio — Recovery & Backup Runbook (`docs/RECOVERY_AND_BACKUP_RUNBOOK.md`)

**Authoritative Repo:** `/home/fuadyahya/terramind-phase1`  
**Phase 1 Starting Recovery Point:** `e7be80eec14a4c4b4a957f99349f4f9c846ff18a`  

## 1. Local Offline Recovery Point (VERIFIED)
- **Offline Bundle:** `/home/fuadyahya/terramind_recovery/terramind-phase1-e7be80e.bundle` (`2.4 MB`)
- **Recovery Manifest:** `/home/fuadyahya/terramind_recovery/recovery_manifest_e7be80e.json`
- **Verification Results:**
  - `git bundle verify /home/fuadyahya/terramind_recovery/terramind-phase1-e7be80e.bundle` → **`The bundle records a complete history` (OK)**.
  - All **5 branches** (`main`, `phase3-remediation`, `animation-quality-upgrade`, `ultimate-production-readiness`, `multi-provider-resilience`) and **19 milestone tags** verified inside bundle.
  - Non-destructive clean clone round-trip into `/tmp/terramind_p1_bundle_verify` matched `HEAD = e7be80eec14a4c4b4a957f99349f4f9c846ff18a` and `298` tracked files.

## 2. GitHub Remote Backup Authorization Packet (AWAITING OWNER AUTHORIZATION)
No remote has been added and no push has been performed. Upon explicit owner approval, execute the remote backup cleanly:

- **Recommended New Repository:** `https://github.com/fuadyahya/terramind-studio` (**Private** visibility)
- **Historical Repo Protection:** Leave `fuadyahya/curiosity_lab_studio` **completely untouched** (different root commit history; zero shared commits; never force-push).
- **Exact Branches to Push (5+current Phase 1 commits):**
  - `multi-provider-resilience` (current HEAD after Milestone 6 commit)
  - `main` (`3c44f264c6d3920dae5a960f954f982bf8f18380`)
  - `phase3-remediation` (`63bccf1e5f888a1882e7bc263e0f0b01fc436fbe`)
  - `animation-quality-upgrade` (`56ce1f5701cb4a3d2e8129b9d4b49b8d85d2181b`)
  - `ultimate-production-readiness` (`959caba8e8a69f55f1a29291ed69f50a5b9015de`)
- **Exact Tags to Push (all 19):** `creative-qa-calibrated`, `golden-regression-added`, `phase1-universal-audit`, `phase2-final-refinement`, `phase2-universal-creative-engine`, `pre-animation-upgrade`, `pre-multi-provider-resilience`, `pre-phase2-rebuild`, `pre-phase2-refinement`, `pre-post-production-quality`, `pre-semantic-integration`, `pre-targeted-upgrade`, `pre-ultimate-readiness`, `pre-universal-semantic`, `reliability-delivery-fixed`, `seismic-semantic-fix`, `universal-semantic-integrated`, `universal-semantic-v1`, `visual-defects-fixed`.
- **Pre-Push Secret Scan & Exclusions:**
  - `.env`, `database/.terramind_vault.key`, `database/terramind.db`, `delivery/`, `jobs/`, `*.mkv`, `*.db-wal`, `*.db-shm`, and `.venv/` are excluded by `.gitignore` and **NOT** tracked or included.
  - **Known Benign Synthetic Test Fixtures:**
    - `tests/test_multi_provider_resilience.py:465-467` (`sk-proj-SUPERSECRETKEY...`, `gsk_SUPERSECRETGROQKEY...`, `AIzaSySUPERSECRETGEMINIKEY...`)
    - `tests/test_phase1_resilience_and_evidence.py` (`AIzaSyTESTDUMMYKEY...`, `sk-proj-SECRETTOKEN...`)
    - Both contain strictly fake test strings asserting that `redact_secrets()` scrubs keys from logs/errors. Approve them under GitHub Push Protection as test fixtures if prompted.
- **Authorized Creation & Push Commands:**
  ```bash
  cd /home/fuadyahya/terramind-phase1
  gh repo create fuadyahya/terramind-studio --private --description "TerraMind Studio authoritative repository"
  git remote add origin https://github.com/fuadyahya/terramind-studio.git
  git push -u origin --all
  git push origin --tags
  git ls-remote origin
  ```

## 3. Rollback & Restore Procedures
- **Restore repo cleanly from offline bundle (zero remote dependency):**
  ```bash
  git clone /home/fuadyahya/terramind_recovery/terramind-phase1-e7be80e.bundle /home/fuadyahya/terramind-restored -b multi-provider-resilience
  ```
- **Revert Phase 1 commits on local branch (non-destructive reverse):**
  `git revert <commit_sha>` (never `git reset --hard` if already pushed; before pushing, `git branch backup-phase1 && git reset --hard e7be80e` restores exact pre-Phase-1 HEAD).
- **Undo accidental remote add:** `git remote remove origin`.

# TerraMind Studio — Provenance Verification Design (P1.6A)

**Status: DESIGN — not implemented.** Nothing in P1.5 (or any P1.x)
changes as part of this document. This document must be approved by the
owner before any P1.6B/C implementation begins.

Baseline: `a1a68313af0bc6194208ed0c5c949e4ee6d2c5ec` (`a1a6831`, P1.5).
Date: 2026-11-17.

---

## 1. Executive summary

TerraMind's post-hoc run manifest (P1.2) honestly records
`provenance_verification: "unverified"` for every run, because nothing in
the production pipeline currently records where the artifacts came from,
and no component can prove it after the fact. P1.5 correctly refuses a
final PASS in that state. The missing capability is a **verifiable
provenance record produced at run time, plus an offline checker that
establishes trust in it**.

This design proposes:

* a **signed provenance statement** (`terramind.provenance/1`) created by
  the production run at completion time, binding run identity, repository
  identity, configuration fingerprint, and the SHA-256 of every artifact
  the run claims to have produced;
* a **local asymmetric keypair** (ed25519) as trust anchor — private key
  on the operator's laptop only, public key fingerprint pinned in the
  repository — with no cloud dependency;
* an **offline verifier** (`P1.6C`, not designed-in-detail here but
  specified) that re-checks artifact hashes and the signature against the
  pinned key and emits a machine-checkable result consumed unchanged by
  P1.2/P1.3/P1.4/P1.5;
* **no weakening of P1.5**: missing provenance stays INCOMPLETE, an
  untrusted-but-valid hash stays INCOMPLETE (hash integrity alone never
  yields PASS), no provenance mechanism can override QC BLOCKED or
  authorize publishing.

Recommended approach: **Design B — ed25519 signatures with a repo-pinned
public key fingerprint**, compared against Design A (symmetric HMAC) in
§5.3. Threat model in §6 covers accidental corruption, stale artifacts,
tampering, replay, configuration drift and key compromise. Migration in
§10 is strictly additive; old manifests remain `unverified` forever and
are never reinterpreted.

---

## 2. Current-state analysis

### 2.1 How provenance flows today

```
core/director.py (production pipeline)
   │   completes; writes job directory artifacts; NO provenance recorded
   ▼
scripts/run_manifest.py  (P1.2 — post-hoc inspection)
   │   hashes artifacts (SHA-256), reads package_index.json /
   │   09_quality_report.json, CC1–CC16 cross-checks
   │   source block is hard-coded post-hoc defaults:
   │     commit: "unknown", branch: "unknown", worktree_dirty: null,
   │     provenance_verification: "unverified",
   │     provenance_source: "post-hoc-default"
   ▼
scripts/pipeline_qa.py  (P1.3)
   │   cross_checks evidence + artifacts → EVIDENCE_* classification;
   │   PROVENANCE_UNVERIFIED → informational finding; verdict stays null
   ▼
scripts/studio_qa.py  (P1.4)
   │   preserves pipeline QA verbatim (provenance included); verdict null
   ▼
scripts/final_qa.py  (P1.5)
   │   policy P1.5-v1: PASS requires provenance_verification == "verified"
   │   → today, every real run: INCOMPLETE (INCOMPLETE_PROVENANCE_NOT_VERIFIED)
```

### 2.2 Components inspected and their roles

| Component | Role in provenance |
|---|---|
| `scripts/run_manifest.py` | Computes SHA-256 per artifact (integrity). Fabricates nothing: records `unverified` honestly. |
| `scripts/pipeline_qa.py` | Consumes provenance read-only; `PROVENANCE_UNVERIFIED` is informational; never upgrades. |
| `scripts/studio_qa.py` | Preserves the pipeline provenance block verbatim (`provenance_verification`, commit, source). |
| `scripts/final_qa.py` | Enforces the P1.5-v1 rule that PASS requires `verified`; provenance is preserved, never upgraded. |
| `config/qa_artifact_contract.json` | `run_manifest.provenance_rule`: provenance is `verified` only when recorded **at run time** or **unambiguously supplied by the operator**. |
| `config/settings.json` | No provenance keys exist; `auto_publish_allowed` stays false. |

### 2.3 What "unverified" means operationally today

1. No run record is created when the production run starts.
2. No cryptographic binding exists between code revision and artifacts.
3. SHA-256 in the manifest is computed post-hoc by the collector — it
   proves "these two hashes match right now", not "this code made these
   artifacts".
4. Even a perfect post-hoc hash of a tampered artifact set is
   self-consistent and would look `CONSISTENT` to P1.3.

### 2.4 Why hashes alone are insufficient

A SHA-256 digest establishes *integrity of a known-good reference*, not
*authenticity of origin*. An attacker (or an honest mistake) who rewrites
`artifact.bin` can recompute `sha256(artifact.bin)` and paste it into the
manifest. Nothing in today's chain distinguishes that from a legitimate
run. What is missing is a **trust anchor**: something that proves the
manifest (and its hashes) were produced by an authorized run identity —
signature verification plus an independently pinned public key.

---

## 3. Root cause

1. **Instrumentation gap.** The production director finishes a job and
   writes artifacts, but never emits a signed run record. There is no
   signing call anywhere in the completion path.
2. **Collector is post-hoc by design** (P1.2) and deliberately forbids
   attributing current HEAD to historical artifacts
   (`qa_artifact_contract.json` → `run_manifest.provenance_rule`).
3. **No key exists, no trust anchor exists, no verification path
   exists.** `provenance_verification: "verified"` is unreachable in the
   current codebase — deliberately, as a fail-closed placeholder.
4. **No run ledger.** Nothing prevents two different jobs from claiming
   the same `job_id`, nothing detects interrupted/duplicated evidence.

The fix must therefore happen **at run time** (or as unambiguously as
possible at collection time), not by relaxing the post-hoc rule.

---

## 4. Proposed provenance data model

### 4.1 `terramind.provenance/1` (sidecar attestation, proposed name)

Emitted by the production run, next to the artifacts — e.g.
`<job_dir>/07_provenance.json` (name TBD in P1.6B; P1.2's artifact
inventory will gain it as an optional/required contract entry in P1.6C —
see §9):

```json
{
  "schema": "terramind.provenance/1",
  "attestation_version": 1,
  "run": {
    "run_id": "01J…uuid7 or job-issued uuid",
    "job_id": "2026-11-17_some-slug",
    "episode_id": "ep_001",
    "mode": "production",
    "mode_class": "production",
    "started_at_utc": "2026-11-17T10:00:00+00:00",
    "finished_at_utc": "2026-11-17T10:41:37+00:00"
  },
  "repository": {
    "remote_url": "https://github.com/fuadyahya/curiosity_lab_studio",
    "commit": "a1a6831…full-sha",
    "branch": "arena/p1-...",
    "worktree_dirty": false,
    "tree_sha": "…(git write-tree equivalent if available)"
  },
  "environment": {
    "python_version": "3.11.x",
    "contract_version": "terramind.artifact_contract/1",
    "renderer": {"name": "ffmpeg", "version": "…"},
    "tts": {"name": "…", "version": "…"},
    "config_fingerprint": "sha256 of canonicalized config/settings.json subset",
    "dependency_fingerprint": "sha256 of normalized pip freeze | lockfile"
  },
  "artifacts": [
    {"artifact_id": "package_index", "relative_path": "package_index.json",
     "sha256": "…", "size_bytes": 12345, "producer_stage": "publisher",
     "required": true, "present": true},
    {"artifact_id": "video", "relative_path": "render/final.mp4",
     "sha256": "…", "size_bytes": 9876543, "producer_stage": "editor",
     "required": false, "present": true}
  ],
  "completion": {
    "terminal_state": "complete",
    "package_index_sha256": "…"
  },
  "key_id": "terramind-release-ed25519-2026-01",
  "signature": "base64url(ed25519(canonical_json_of(all_fields_except_signature)))"
}
```

Field notes:

* **`run_id`** is generated at run start and embedded in every stage
  report path or, at minimum, in the attestation. Uniqueness is enforced
  by the signer and the optional ledger (§6, replay).
* **`config_fingerprint`** covers only release-relevant settings
  (provider, voice/renderer flags, auto-publish, model ids) — not the
  whole file — so spurious edits don't invalidate runs. Exact subset and
  canonicalization are explicit P1.6B decisions (§15).
* **`artifacts[]`** is the same vocabulary P1.2 uses, attested at signing
  time rather than post-hoc.
* **`key_id`** allows rotation without ambiguity.
* **`signature`** covers everything except `signature` itself, over a
  canonical serialization. Canonicalization must be pinned exactly
  (e.g. RFC 8785 JCS, or Python `json.dumps(sort_keys=True,
  separators=(",", ":"), ensure_ascii=False)` — one, not both; see §15).

### 4.2 What the manifest (`terramind.runmanifest/1`) carries after P1.6C

Additive optional block only (see §9):

```json
"source": {
  "commit": "a1a6831…",          // now filled FROM the verified attestation
  "branch": "arena/…",
  "worktree_dirty": false,
  "provenance_verification": "verified",   // only if verifier succeeds
  "provenance_source": "signed-attestation",
  "key_id": "terramind-release-ed25519-2026-01",
  "attestation_sha256": "…",
  "note": "set by verifier <name>@<version>; never by the collector"
}
```

The collector never sets `verified`. Only the verifier (P1.6C) does, and
only after every check in §7 passes.

### 4.3 Trust statement — three levels, explicitly distinguished

| Level | Meaning | Example |
|---|---|---|
| **Claimed** | Artifact says it is authentic | A manifest literally containing `"provenance_verification": "verified"` written by hand |
| **Integrity-verified** | Bytes match a signed statement | Attestation signature verifies and all artifact SHA-256s match the attestation |
| **Origin-verified (trusted)** | The signing key is independently pinned and authorized for this repo/release | Attestation verifies **and** `key_id` ∈ pinned trust list **and** pinned fingerprint matches, checked against a key fingerprint recorded outside the run |

Only **origin-verified** counts as `verified`. A manifest that "claims
verified" or even hashes consistently is not enough — the verifier must
not trust any field it cannot check.

---

## 5. Trust anchor architecture

### 5.1 Design A — symmetric HMAC on a shared secret

* One secret on the laptop; producer and verifier share it; manifest
  carries `hmac_sha256(secret, payload)`.
* Pros: trivial, stdlib-only (`hmac`, `hashlib`), zero key infrastructure.
* Cons: the verifier holds the same secret — **anyone who can verify can
  also forge**. No separation of duties, no "public" verification story,
  poor multi-machine story, key appears in every verification context.
  If the secret leaks, every past and future attestation is forgeable
  and there is no clean way to distinguish.

### 5.2 Design C — CI/Sigstore-style attestations (considered, rejected)

* Sign in CI with OIDC identity; consumers verify against a transparency
  log. Gold standard for public artifacts.
* Cons for TerraMind: production runs are **local on one laptop**;
  requiring network/cloud or a hosted CI contradicts the local-first
  architecture; Sigstore adds operational overhead out of proportion to
  the threat; adds a supply-chain dependency on third-party
  infrastructure. Not justified here. (Revisit only if TerraMind gains
  hosted/CI-produced artifacts.)

### 5.3 Design B — ed25519 keypair with repo-pinned public-key fingerprint (RECOMMENDED)

* One-time, offline key generation:
  `openssl genpkey -algorithm ed25519` (or `cryptography` equivalent at
  implementation time).
* **Private key**: stored only on the laptop, e.g.
  `~/.config/terramind/keys/terramind-release-2026-01.key`, mode `0600`,
  outside the repo, never in artifacts, never in git, never logged.
  Optionally wrapped by OS secret storage (macOS Keychain / libsecret)
  later — file+0600 is acceptable for v1 on a single-operator machine.
* **Public key**: committed to the repo (e.g.
  `config/provenance_trust.json` or `docs/qa/provenance_trust.md`) as
  `key_id` + `ed25519 public key (base64url)` + `sha256 fingerprint`.
  Trust is **pinned**, not discovered: the verifier hard-codes/reads the
  pinned fingerprints, never trusts a fingerprint embedded in the
  attestation itself.
* **Verifier** checks: (1) canonical payload signature verifies against
  the pinned key matching `key_id`; (2) attestation schema/version;
  (3) re-hash every listed artifact; (4) run identity sanity;
  (5) pinned-key fingerprint equals the repo-pinned value.

Comparison summary:

| Criterion | A (HMAC) | B (ed25519 + pin) | C (CI/Sigstore) |
|---|---|---|---|
| Offline | yes | yes | no (needs network/CI) |
| Separation verify vs forge | no | yes | yes |
| Local-first compatible | yes | yes | no |
| Key rotation | awkward | clean (`key_id`) | clean |
| Compromise blast radius | total history + future | pinned key only, rotatable | provider-dependent |
| Complexity | low | low–medium | high |
| External dependency | none | none (ed25519 stdlib-class or `cryptography`) | cloud services |
| Fits P1.5 fail-closed policy | yes | yes | yes |

**Recommendation: Design B.** It satisfies local-first operation, keeps
verification/forgery capability separated, rotates cleanly, and needs no
infrastructure. ed25519 is fast, small, and modern; implementation may
use the `cryptography` package (pinned, declared) — that dependency
decision is explicitly deferred to owner approval (§15) because this task
is design-only.

### 5.4 Key management

* **Generation**: operator runs a keygen tool once per key generation;
  private key written with `0600`; a recovery printout of the public
  fingerprint is stored separately (owner's password manager).
* **Storage**: private key on laptop only; public key + fingerprint in
  repo (safe to commit — it is public). Private key never enters the
  repo, CI logs, artifacts, or the attestation.
* **Rotation**: new keypair → new `key_id` (e.g. `…-2027-01`) → trust
  file gains the new fingerprint (old kept for verification of old runs
  until owner decides to drop it) → first signed run after rotation is
  verified by owner observation. Rotation is a deliberate owner action,
  never automatic.
* **Compromise**: (1) remove the compromised fingerprint from the trust
  file; (2) treat all attestations signed by that key as
  unverifiable; (3) any PASS derived while the key was compromised must
  be re-evaluated; (4) post-mortem: was any release published under the
  compromised key? (Published artifacts themselves are out of scope for
  this repo but must be flagged to the owner.)
* **Loss**: a lost private key cannot verify old runs (they stay
  `unverified`/INCOMPLETE — fail-closed, correct) and cannot sign new
  runs. Recovery = generate new keypair, pin it, re-run/release future
  jobs with the new key. No backdoor re-signing of old artifacts; stale
  jobs are never retroactively verified.
* **Fingerprint pinning**: the trust file is the root of trust; it is
  reviewed like code. Verifier must refuse to run if the trust file is
  missing/unparseable rather than "trust whatever the attestation says".

---

## 6. Threat model and mitigations

| Threat | Detection | Mitigation |
|---|---|---|
| **Accidental artifact modification** (crash mid-write, editor accident, partial FFmpeg output) | Re-hash during verification ≠ attestation hash | Verifier reports mismatch → `unverified` (or explicit integrity-failure reason); P1.3/P1.5 stay INCOMPLETE/FAIL as evidence warrants; file can be re-collected only by re-running the job, never re-signed by hand |
| **Stale artifacts from previous runs** (job dir reused) | `run_id` mismatch between attestation and manifest; `finished_at_utc` older than job dir state; ledger hit with different artifact set | Attestation binds exact artifact list; verifier cross-checks run identity; optional run ledger (append-only `~/.local/share/terramind/run_ledger.jsonl`) records `run_id` + digest set → replay/duplicate detection; job dirs must be unique per job (already TerraMind convention) |
| **Manifest tampering** (edit `run_manifest.json` after collection) | Manifest contains no signature; edits are undetectable *within the file itself* — hence the attestation sidecar covers artifact hashes, and P1.5 requires `verified` from the verifier, never from the manifest's own claim | The manifest's `provenance_verification` is set only by the verifier process; verification re-derives everything from the artifacts + pinned key; a hand-edited manifest fails artifact re-hash or signature verification |
| **Forged provenance fields** (hand-written claims of commit/branch) | Signature covers `repository.commit`, `branch`, `worktree_dirty`, environment, config fingerprint | Unsigned/forged fields fail signature verification; verifier never reads provenance claims without checking the signature first |
| **Repository commit mismatch** (artifacts built elsewhere / HEAD moved after signing) | Attestation `repository.commit` vs the commit the owner expects for release (pinned release tag, or recorded at QA commissioning) | Mismatch ⇒ **INCOMPLETE**, distinct reason code (`COMMIT_MISMATCH`) — not proof of tampering, just untrusted pairing; re-running QA on the correct checkout or re-attesting fixes it. Proven tampering (hash/signature failure) remains a separate, stronger signal |
| **Configuration drift** (settings edited after run; model/provider changed silently) | `config_fingerprint` mismatch vs the fingerprint allowlist recorded at sign time; release policy may require a specific settings profile | Fingerprint is part of the signed payload; drift → verification fails or the run reports `config_mismatch` (INCOMPLETE); intentionally scoped subset avoids false positives |
| **Symlink/path manipulation** (artifact path redirected outside job dir) | P1.2 already does containment-first `_safe_stat` (resolve + ensure path stays within job dir, follows symlinks deliberately after containment) | Verifier repeats containment check on every attested relative_path before hashing; symlink escape → mismatch → INCOMPLETE/FAIL, never a silent pass |
| **Compromised local signing key** | Key fingerprint no longer trusted by owner; unusual signing activity (ledger shows unexpected runs) | Trust-file rotation + revocation (§5.4); all verification after revocation fails-closed; no automatic re-signing |
| **Replayed / duplicated run evidence** (same attestation copy-pasted into a new job dir) | Ledger replay detection (`run_id` seen with different artifact hashes); `job_id` uniqueness; `finished_at_utc` vs file mtimes | Ledger (optional but recommended) + mandatory `run_id` binding; verifier refuses duplicate `run_id` with different payload digests; duplicates with identical digest are flagged as copies, still verifiable but reported |
| **Partial / interrupted production runs** (crash, power loss, OOM) | Signing happens only when the run reaches `terminal_state: complete` with a written `package_index.json`; interrupted runs produce `error.json` or nothing → **no attestation is signed** | Missing/invalid attestation ⇒ provenance `unverified` ⇒ P1.5 INCOMPLETE. Interrupted runs can never PASS. QC BLOCKED still applies unchanged |
| **Loss of signing key** | Cannot sign/verify going forward | §5.4 recovery; old runs stay unverified; never retroactively trust |
| **Attestation substitution between jobs** (swap 07_provenance.json) | Attestation `run_id`/`job_id` vs manifest and directory | Mismatch → INCOMPLETE; never mix evidence across jobs |

### 6.1 What this threat model explicitly does NOT cover

* A fully compromised laptop (attacker can read the private key and rewrite
  anything) — out of scope; mitigation is OS hardening and owner practice,
  not QA tooling.
* Malicious *authorized* signing (owner signs junk deliberately) — out of
  scope; key custody is an operational control.
* Side-channel extraction of ed25519 keys — out of scope for a local
  content pipeline; noted honestly.

---

## 7. Verification workflow

```
run completes → (P1.6B) signer writes artifacts + 07_provenance.json
                (ed25519 signature over canonical payload with release key)
                          │
Qa time:  P1.2 collector ─┘ (unchanged: hashes artifacts post-hoc,
                              records unverified by default, NO trust yet)
                ▼
        P1.6C verifier (NEW, not implemented):
          1. locate attestation in job dir (or --attestation PATH)
          2. parse + schema/version checks (terramind.provenance/1)
          3. canonical re-serialization; verify signature against the
             pinned key whose key_id matches (trust file required)
          4. re-hash every artifact in the attestation; compare sha256
             + size; check containment (path inside job dir)
          5. cross-check run identity: attestation.run.run_id ==
             run_manifest.run-derived id; job_id/episode/mode match;
             finished_at_utc present and sane (start ≤ finish, not future)
          6. recompute/compare config_fingerprint (optional strict mode)
          7. check ledger for run_id replay with different digests
             (optional, if ledger enabled)
          8. emit terramind.provenance_check/1 (or extend P1.2 via
             --attestation flag): sets
             provenance_verification := verified | unverified (+ reason)
                          │
                          ▼
        P1.3 → P1.4 → P1.5 unchanged; P1.5 reads provenance_verification
        exactly as today: verified required for PASS.
```

Verification must be **offline**, must **not execute the pipeline**, must
**not contact the network**, and must be **deterministic apart from its
timestamp** (same inputs + same trust file + same `now` ⇒ byte-identical
report), mirroring P1.2–P1.5 conventions.

QC BLOCKED is never overridden: even a perfect `verified` attestation
leaves a QC-BLOCKED run at P1.5 FAIL.

---

## 8. Key management strategy (summary)

| Concern | v1 decision |
|---|---|
| Algorithm | ed25519 |
| Private key location | `~/.config/terramind/keys/<key_id>.key` (0600), laptop only |
| Public key location | committed `config/provenance_trust.json` (or docs) + owner password manager copy |
| Fingerprint pinning | trust file lists `key_id` → public key + SHA-256 fingerprint; verifier enforces equality |
| Rotation | owner generates new keypair; trust file gains new entry; old runs remain verifiable with old entry; rotation is manual |
| Compromise | remove entry from trust file → all attestations by that key become unverifiable → affected releases re-reviewed by owner |
| Loss | new keypair; old runs never re-trusted; re-run required |
| Revocation | trust-file edit in its own reviewed commit; verifier logs the active trust-file hash for audit |
| Storage of trust file | git (integrity by review) — it is public data; its *integrity* is protected by code review + CI tests, not secrecy |

---

## 9. Schema compatibility

### 9.1 Changes by contract

| Contract | Change | Justification |
|---|---|---|
| `terramind.artifact_contract/1` (P1.1) | Optional: document `07_provenance.json` as a contract entry (required in P1.6B only after explicit approval); update `provenance_rule` text to reference the verifier | Documentation-level; no verdict semantics change; only when P1.6B approved |
| `terramind.runmanifest/1` (P1.2) | **Additive optional fields only** in `source`: `key_id`, `attestation_sha256`, verifier-set `provenance_verification`/`provenance_source`. Collector keeps writing `unverified` by default | Backward compatible: all new fields optional; consumers ignoring them see unchanged v1 manifests |
| `terramind.pipeline_qa/1` (P1.3) | None required — passes provenance through; optional: treat verifier-attested `verified` as informational note only (no verdict change) | Frozen semantics |
| `terramind.studio_qa/1` (P1.4) | None | Frozen semantics |
| `terramind.final_qa/1` (P1.5) | **None.** PASS still requires `verified` | Frozen semantics, explicitly required by this task |
| `config/settings.json` | None | Untouched |

### 9.2 Migration strategy

1. **Old manifests are never upgraded.** They remain `unverified`
   forever. Re-collection does not verify them.
2. **P1.6B**: signer implemented at/behind the production completion
   hook (design decision: see §15). Produces attestation for new runs
   only. Demo mode is never signed (demo is untrusted by definition →
   provenance unverified, which remains fine and honest).
3. **P1.6C**: verifier implemented; P1.2 gains optional
   `--attestation PATH` (or separate `scripts/provenance_check.py`) which
   calls the verifier and MAY write `verified` into the manifest it
   emits. Absent the flag, behavior is byte-identical to today.
4. **P1.5 as shipped** already consumes `verified` correctly. When a
   verified attestation exists and all other preconditions hold, PASS
   becomes reachable — with no code change to P1.5.
5. Rollback: removing the verifier/trust file returns the system to
   `unverified`/INCOMPLETE. Nothing is irreversible.
6. **Never reinterpret old `unverified` as verified.** The verifier's
   reason codes distinguish `attestation_missing`, `signature_invalid`,
   `hash_mismatch`, `commit_mismatch`, `untrusted_key`, `replay_suspected`
   — none of which is coerced into verified.

### 9.3 Backward-compatibility guarantees

* Readers that ignore the new `source.*` fields are unaffected.
* Writers (collector) default to exactly today's behavior.
* The P0 `terramind.qa/1` schema and verdict semantics are untouched.

---

## 10. Failure semantics

| Condition | `provenance_verification` | P1.5 outcome |
|---|---|---|
| No attestation exists (interrupted/old/unsigned run) | `unverified` | INCOMPLETE |
| Attestation exists, signature verifies, key pinned, all hashes match, run identity matches | `verified` | Eligible for PASS (all other preconditions still required) |
| Attestation exists, key not pinned / removed from trust file | `unverified` | INCOMPLETE |
| Attestation exists, signature invalid | `unverified` | INCOMPLETE (integrity failure recorded) |
| Artifact hash mismatch post-signing | `unverified` | INCOMPLETE (or FAIL if pipeline evidence separately blocks) |
| Commit mismatch (attestation vs expected release commit) | `unverified` | INCOMPLETE (`COMMIT_MISMATCH`) — distinguishable from tampering |
| Replay/duplicate detected | `unverified` | INCOMPLETE (`REPLAY_SUSPECTED`) |
| Config fingerprint mismatch | `unverified` (strict) or `verified` + note (lenient) — **owner decision, §15** | INCOMPLETE under strict |
| QC BLOCKED in pipeline | unchanged | **FAIL regardless of provenance** |
| Provenance verified, auto-publish attempt | unchanged | publishing still impossible without separate human-gated change; P1.5 says nothing about publishing |

Failure semantics never upgrade to PASS; never silently downgrade a FAIL.

---

## 11. Testing strategy (for P1.6B/C implementations)

Synthetic fixtures only; no production execution; no network; temp dirs.

1. Signer → verifier round-trip on a synthetic job (attestation verifies; manifest becomes `verified`).
2. Hash one artifact after signing → mismatch reason; not verified.
3. Edit attestation field (commit) → signature invalid; not verified.
4. Wrong key_id / unpinned key → not verified.
5. Cross-job attestation swap → run identity mismatch; not verified.
6. Replay same `run_id` with different artifact set → replay reason.
7. Interrupted run (error.json, no package_index) → signer refuses to sign; verifier reports missing attestation; P1.5 INCOMPLETE.
8. Old/absent attestation → collector behavior byte-identical to today.
9. Tampered manifest field `provenance_verification: verified` written by hand → verifier overwrites/ignores; INCOMPLETE (the file's claim is never trusted).
10. Demo-mode job → signer refuses (or signs? — decide, §15); provenance stays unverified.
11. Path containment: artifact relative_path escaping job dir → mismatch; not verified.
12. Strict config fingerprint: settings change between sign and verify → not verified.
13. Trust-file rotation: both keys valid during transition; revoked key rejected.
14. Full P1.2 → P1.3 → P1.4 → P1.5 chain with verified attestation → PASS; with QC BLOCKED → FAIL; with tampered artifact → INCOMPLETE.
15. Determinism: identical inputs + fixed `now` → byte-identical verifier report.

---

## 12. Resource and operational costs

* One-time: keygen (seconds), trust file creation (minutes), owner
  password-manager copy.
* Per run: signer adds ~milliseconds; attestation size ~1–5 KB.
* Verification: re-hash of all artifacts. For a ~100–500 MB job this is
  sub-second to seconds; for multi-GB footage, hashing dominates (still
  minutes at worst, local NVMe). No network.
* No infrastructure: no servers, no CI, no cloud, no new daemons.
* Storage: one small JSON sidecar per job.
* Human: owner pins the key once; rotates deliberately (rare); revocation
  edits one file.

---

## 13. Implementation phases

| Phase | Content | Exit criteria |
|---|---|---|
| **P1.6A (this document)** | Design only | Owner review & approval |
| **P1.6B** | Signer: `run_id` issuance at run start; completion-time attestation signing; keygen CLI (`scripts/provenance_sign.py` or inside a new `terramind_provenance` module); `--in-place` P1.2 compatibility | New synthetic jobs produce verifiable attestations; old jobs unchanged; signer refuses interrupted runs |
| **P1.6C** | Verifier: `terramind.provenance/1` parser, canonicalization, signature check, re-hash, ledger, `provenance_check/1` report; P1.2 optional `--attestation` flag; `config/provenance_trust.json` | Tests §11 green; offline; P1.2 byte-identical without flag |
| **P1.6D** | Documentation only: contract text update (P1.1 follow-up if approved), owner runbook for key rotation/compromise | No code change |
| **(Optional) P1.7** | Run ledger hardening; multi-machine verification; key wrapping via keyring | Owner decision |

Each phase is a separate approved change. P1.6B must not start before
this document is approved; P1.6C must not change P1.5.

---

## 14. Design review questions — explicit answers

**Q1. What exactly makes provenance VERIFIED?**
`provenance_verification: "verified"` is set only by the P1.6C verifier,
and only when ALL of the following hold: (a) a `terramind.provenance/1`
attestation exists and parses; (b) its ed25519 signature verifies against
the pinned public key identified by `key_id`; (c) the pinned
fingerprint matches the trust file; (d) every artifact listed in the
attestation re-hashes to the attested SHA-256 and size, and every path
is contained in the job directory; (e) run identity in the attestation
matches the manifest (run_id/job_id/mode/timestamps, sane and not from a
different job dir); (f) the signing key is present in the trust file and
not revoked. Anything else ⇒ `unverified` with a specific reason code.
Nothing short of all six is verified.

**Q2. Who or what is trusted to sign a production run?**
The release signing key held by the owner on the production laptop —
a key explicitly authorized for this repository via the pinned trust
file. Nothing else signs; the pipeline itself does not hold a key it
uses implicitly (signing happens through an explicit signer at run
completion).

**Q3. Where is the signing key stored?**
Private key: `~/.config/terramind/keys/<key_id>.key`, mode 0600, outside
the repo, on the laptop only. Public key + fingerprint: committed to the
repo (`config/provenance_trust.json`) and copied into the owner's
password manager. Never in artifacts, logs, or environment variables.

**Q4. How does the verifier establish trust in the public key?**
By pinning: the trust file is reviewed like source code and lists
`key_id → {ed25519 public key, sha256 fingerprint}`. The verifier reads
the pinned fingerprint, recomputes the fingerprint of the key being used
to verify, and requires exact equality. It never trusts a fingerprint
that arrives inside the attestation. Missing/unparseable trust file ⇒
all verification fails closed.

**Q5. How do we prevent a producer from signing arbitrary stale artifacts?**
Three independent bindings: (a) `run_id` generated at run start and
embedded in the attestation; (b) attestation lists the exact artifact
set with hashes — signing stale artifacts would sign the wrong list,
which then fails run-identity or re-hash checks against the manifest;
(c) timestamps (`started_at_utc`/`finished_at_utc`) sanity-checked, and
optionally a local append-only ledger records `run_id` uniqueness, so a
reused/never-started `run_id` is rejected. Signing is only possible for
runs that actually reached completion (signer refuses otherwise).

**Q6. How do we detect artifact substitution after signing?**
The verifier re-hashes every attested artifact with its recorded
relative_path after containment resolution. Any byte-level change yields
a hash mismatch ⇒ `unverified` (reason `hash_mismatch`). Adding,
removing, renaming or relocating attested files is detected the same way;
unexpected files in the directory are reported but do not by themselves
fail verification (they are outside the attested set; P1.2's inventory
already reports them separately).

**Q7. How do we handle interrupted runs?**
Interrupted runs never produce a complete attestation: the signer runs
only after the run reaches `terminal_state: complete` (i.e. after
`package_index.json` exists). A crash, OOM, or power loss therefore
leaves no attestation (or an attestation with `terminal_state !=
complete`, which the verifier rejects). Missing attestation ⇒
`unverified` ⇒ P1.5 INCOMPLETE. Interrupted runs can never PASS, and QC
BLOCKED applies unchanged if present.

**Q8. How do we migrate old manifests?**
They are not migrated. Old manifests keep `provenance_verification:
unverified` permanently. Re-running QA never verifies history. Only new
runs that were signed at completion time can be verified. The additive
schema strategy in §9 guarantees readers/writers are unaffected; no old
document is rewritten, and `verified` is never inferred from the past.

**Q9. What happens if the key is lost or compromised?**
Lost: future runs cannot sign; past runs stay unverified; recovery =
generate a new keypair, pin it, re-run. Compromised: owner removes the
fingerprint from the trust file (reviewed commit); every attestation
signed by that key becomes unverifiable; any PASS released under it must
be re-reviewed; future runs sign with the new key. Neither case ever
yields retroactive `verified` for old evidence.

**Q10. Can the entire mechanism operate offline on the TerraMind laptop?**
Yes. Keygen, signing, attestation, verification, ledger and trust file
are all local. No network, CI, or cloud service is required or assumed.
The only external fact ever consulted is the repo-pinned trust file
(via git review) and the owner's password manager.

---

## 15. Explicit unresolved decisions (owner approval required)

1. **Canonicalization** for the signed payload: RFC 8785 (JCS) vs
   Python `json.dumps(sort_keys=True, separators=(",", ":"),
   ensure_ascii=False)`. Must be pinned byte-exactly before P1.6B.
2. **Signing hook location**: (a) inside `StudioDirector.run()` at job
   completion (production-code change, explicitly out of scope now), or
   (b) a wrapper around the run entry point (`studio.py run`), or
   (c) a standalone `terramind-attest` command run by the operator
   post-run. Strong recommendation: (a) for trust, (b) as fallback;
   owner decision. Any choice here touches the production entry point and
   is a separate reviewed change.
3. **`cryptography` dependency** (ed25519 implementation): add the
   pinned dependency, or shell out to `openssl` (already present), or
   implement pure-Python ed25519 (rejected: too risky for crypto).
   Recommendation: `cryptography`, pinned, declared in the P1.6B change.
4. **Config fingerprint scope**: exact settings subset to include
   (provider, model ids, tts, renderer, auto-publish) and canonicalization;
   plus B("strict: config mismatch ⇒ not verified") vs
   B'("verified with config_mismatch note"). Recommendation: strict, to
   fail closed.
5. **Demo-mode signing**: never sign (recommended) vs sign-with-demo-flag.
   Recommendation: never sign; demo provenance stays unverified.
6. **Ledger**: build the optional replay ledger in P1.6B/C or defer to
   P1.7. Recommendation: include minimal ledger in P1.6C (it is ~50 lines
   and closes replay for free on a single laptop).
7. **Trust file path**: `config/provenance_trust.json` (proposed) vs
   `docs/qa/provenance_trust.md` (data in a doc is awkward for tooling).
8. **Commit-vs-release-tag policy**: what the owner means by "expected
   commit" for a release (tag vs recorded-at-commissioning vs any
   reviewed branch) — needed only for the `COMMIT_MISMATCH` reason code
   semantics in P1.6C; does not block P1.6B.
9. **Attestation file name**: `07_provenance.json` vs
   `provenance_attestation.json` and where in the artifact contract it
   lands (P1.1 amendment in a separate change).
10. **P1.2 `--attestation` flag vs separate verifier CLI** — flag is
    more ergonomic; separate CLI is cleaner separation; recommendation:
    separate CLI first, wire into P1.2 later only if desired.

---

## 16. Mermaid overview

```mermaid
sequenceDiagram
    participant Prod as Production run (StudioDirector)
    participant Signer as P1.6B Signer (ed25519)
    participant Job as Job directory
    participant Coll as P1.2 Collector (run_manifest)
    participant Ver as P1.6C Verifier (pinned trust file)
    participant PQA as P1.3 Pipeline QA
    participant SQA as P1.4 Studio QA
    participant FQA as P1.5 Final QA
    participant Owner as Owner / release reviewer

    Prod->>Job: writes artifacts
    Prod->>Signer: completion hook (terminal_state=complete)
    Signer->>Job: 07_provenance.json (signed attestation)
    Coll->>Job: post-hoc inspection (SHA-256, CC1–CC16); provenance defaults to unverified
    Ver->>Job: re-hash artifacts; verify signature vs pinned key
    Ver-->>Coll: provenance_verification := verified | unverified (+reason)
    Coll->>PQA: terramind.runmanifest/1
    PQA->>SQA: terramind.pipeline_qa/1
    SQA->>FQA: terramind.studio_qa/1
    FQA-->>Owner: terramind.final_qa/1 — PASS only if verified + all preconditions
```

## 17. Relationship to P1.5 — what does NOT change

P1.5 remains authoritative and unmodified:

* Missing/invalid provenance ⇒ INCOMPLETE. Always.
* `verified` requires the independently pinned key — a hash, a file's own
  claim, or a self-consistent manifest is never enough.
* Commit mismatch stays distinguishable from proven tampering
  (INCOMPLETE vs integrity-failure INCOMPLETE; tampering never upgrades
  to PASS or FAIL-by-itself).
* QC BLOCKED stays FAIL regardless of provenance.
* No provenance mechanism can make P1.5 authorize publishing.

## 18. Non-goals of this document

* No code is written; no schema is changed; no QA evaluator behavior
  changes; no production execution; no new dependency is installed;
  no cloud service is introduced. Approval of this document is the only
  step that unlocks P1.6B.

---
*Document status: READY FOR OWNER REVIEW. Awaiting explicit approval
before P1.6B. Do not merge, do not release, do not start implementation.*

## 19. Appendix — side-by-side: why P1.5 stays honest

| Scenario | Before P1.6 | After (if approved) |
|---|---|---|
| Real production run, unverified provenance | P1.5 INCOMPLETE | P1.5 INCOMPLETE (unchanged) |
| Signed run, verified, QC clean | impossible to reach PASS | PASS reachable (all preconditions) |
| Signed run, QC BLOCKED | impossible | **FAIL** (unchanged precedence) |
| Attestation tampered | impossible | INCOMPLETE with reason |
| Artifact rewritten post-run | INCOMPLETE via CC mismatch (sometimes) | INCOMPLETE via re-hash mismatch (always) |
| Old manifests | unverified forever | unchanged — never re-trusted |

## 20. Appendix — glossary

* **Attestation** — the signed `terramind.provenance/1` document binding
  run identity + artifact hashes + environment to a signing key.
* **Canonical payload** — the deterministic byte serialization of the
  attestation over which the signature is computed.
* **Key id** — stable identifier of one key generation, e.g.
  `terramind-release-ed25519-2026-01`.
* **Pinned fingerprint** — SHA-256 of the public key, committed to the
  repo; the only root of trust the verifier consults.
* **Ledger** — optional append-only local log of signed runs used for
  replay detection.
* **Trust file** — `config/provenance_trust.json` (proposed) listing
  authorized `key_id`s and their pinned fingerprints.

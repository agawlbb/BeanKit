# BeanKit branding deployment — December 1, 2026

The owner explicitly requested deployment and app release. HA integration **0.14.1**,
source `52b05b7cf631dba337dd02b2c14aa3d526a038a9`, is installed and loaded as
**BeanKit** in the existing `fan_control` entry. All 25 source/brand files matched
the pinned release hashes before and after the configuration-checked Core restart.
One paired watch remains; owner/credential, companion, approved devices, panel
roles, active selection, preferences and push-settings fingerprints are unchanged.
The APNs signing key is unchanged. No integration errors were reported in the
post-restart system log. No physical command or notification test was sent.

Installation used the existing File editor API through the HA plugin. A source-only
rollback copy at `/homeassistant/.beankit-release-52b05b7` was bounded below 8 MiB
on verified ext4 storage and removed after live source/pairing/load verification.
No private HA state or key was copied. Routine source rollback uses Git; preserve
current runtime/pairing/operation state when restoring an earlier source version.

The technical domain, services, storage, API paths, device IDs, APNs topics and
existing installed-client compatibility remain unchanged. Local integration brand
icons use HA's supported brand directory. Update the Apple apps separately to
receive BeanKit names/icons; paired-device rendering and delivery remain manual
checks. Integration regression evidence: 332 tests and real HA runtime checks in
https://github.com/agawlbb/BeanKit/actions/runs/46703501289 .

---

# Direct APNs deployment — November 6, 2026

HA integration **0.13.1**, source
`09b54d59b6acc3eb7649ee52061cee95ce6b20d2`, is installed and loaded.
All 23 installed source files matched their pinned GitHub hashes. HA configuration
validation passed before the authorized restarts. Pairing owners, secrets,
companion grants, approved devices, panel roles and selections matched the
pre-migration fingerprint afterward. Existing phone/watch apps remain compatible.

HA now sends directly to Apple's production/sandbox APNs endpoints. Its native
push settings contain only enabled, team_id and key_id; the old relay installation
ID/shared secret were removed through the native options flow. The P-256 key was
transferred encrypted to HA and installed at `/config/fancontrol-apns.p8`, mode
0600. It was not printed or committed. Temporary private copies and migration
libraries were removed. A dedicated HTTP/2 connection pool is reused and closed
on key changes/unload. HTTPX request logging redacts APNs device tokens.

Apple accepted direct production checks for both the Fan Control iPhone and watch
topics. Checks were background-only: no visible alert or physical command was sent.
After final startup, HA's own persisted push evidence reported accepted_by_apns;
the watch subsequently reported received_by_watch. APNs acceptance and passive
receipt do not prove visible alert rendering, user attention or physical outcomes.

The former `https://coffeybean.com/FanControl/` endpoint now returns HTTP 410 with
status retired. It performs no APNs requests or SQLite work. Private relay config,
key, database and source rollback evidence remain protected on the old host;
no other website was changed. There is no relay fallback in the HA integration.

Private HA source/state rollback:
`/homeassistant/fancontrol-deploy-backups/direct-apns-20261106-135521/`.
Its deployment.json records source hashes, verification and the two authorized
Core restarts. Preserve current pairing/operation state when restoring source;
do not overwrite newer state with the saved snapshot as routine rollback.
The original relay PHP source is protected at
`/home/negaau5/fancontrol-private/index-before-direct-apns-20261106T140045Z.php`.
Restoring a historical relay-based version also requires deliberately restoring
that endpoint and its previous native push settings. The retained key must not
be revoked while HA uses it.

Validation: all 329 integration/historical relay regressions passed before the
logging-only correction; all 25 focused APNs tests passed afterward. Python
compilation and diff checks passed. Coverage includes real ES256 signature
verification, fixed hosts/topics, HTTP/2 routing, provider-token reuse/rotation,
connection lifecycle, payload limits, deadline/cancellation, invalid-token expiry,
stale recipient/owner/settings checks and persisted ambiguous-dispatch suppression.
On-device visible alert/permission/Focus behavior remains a user/device check.

# Unified BeanKit repository

## Measured work charging — December 27, 2026

Work charging uses durable one-shot timers, never schedule polling. Test 48 hours
before trip end for trips >=60 hours, 24 hours before end for trips >=36 hours,
otherwise six hours after trip start. Use the nearest valid Work forecast to trip
end minus 5°F to select the test limit; missing forecasts use the highest limit.
Save the original limit before dispatch, confirm charging, wait five minutes, read
a fresh matching remaining-time estimate and add 20%. Restore the original limit,
preserving intervening manual changes. Failure notifies once and uses an editable
12-hour offset. At a 60% limit and <=58% battery, skip testing and immediately set
the return limit. Actual return-limit selection retains the existing policy,
without the test temperature adjustment. Never explicitly start charging.

Before an outcome show the scheduled test time; afterward show the charge-change
time and editable trip-only offset. Use device-local weekday/time/time-zone labels.
No previous-trip offset or pre-test offset display. Show only current charge and
set limit as vehicle status. Disable for this trip cancels tests, restoration,
limit/current adjustments and return climate; leave the current limit untouched.
Keep Sentry-on automation. Persist the trip disable across restart/end revisions,
including return-event suppression; the next trip runs normally. FlightSync owns
stable active trip identity/start/end. This supersedes older work timing rules.
Implementation is authorized; deployment and app builds/releases need new requests.

## Messages and watch navigation — December 15, 2026

The owner approved marking the phone inbox read whenever Messages is visible,
including arrivals while visible. Preserve first-read retention and receipts.
Phone Watch Tiles manages swipe inclusion through Available Tiles. Outside Edit,
tapping a tile saves the opening default; later watch selection becomes the new
default. Hidden tiles remain eligible for opening, SetPanel and Stop navigation.
Show every navigation ID in Edit, including bedroom_fan and podcast; both work
with SetPanel without changing command targets or authorizing wakes. Watch Alarms
opens only through its complication, never swipes or an ordinary saved default.
This supersedes the older phone-default prohibition and Alarms swipe/default rules.
Car Automations uses separate plan/status summaries and labelled settings editors;
preserve charging policy, revision protection and scoped foreground events.
Implementation, server deployment and app release are authorized for this change.

## Simple scheduled charging — December 10, 2026

At the computed time, set the charge limit from the lowest available current/
forecast temperature across the charging window. Missing, partial or ambiguous
weather or amps selects the highest configured limit and longest configured time
(defaults 100%/11 hours). Home has no location/plug/fresh-telemetry gate. Work
requires last known Work Parking location, without an age cutoff; otherwise keep
the job pending for location updates until current trip end. Repeated desired
limit settings are allowed; failed/cancelled earlier jobs never bar a later
attempt. Unrelated charging-settings revisions cannot cancel a valid limit job.
Use existing bounded provider wake/retry handling; report failures and allow
another attempt. Do not add an explicit start-charging command. The phone's
Charging starts row uses weekday, device-local time and a labelled time zone.
This supersedes older charging eligibility, duplicate suppression and mandatory
ten-minute limit-verification requirements below. Keep unrelated alarms, commands,
work-current monitoring and return climate behavior separate. Deployment/app
release are explicitly authorized for this change, not future changes.

## SetPanel webhook — December 8, 2026 (deployed/released 0.20.0 (61))

The owner approved `POST /v1/webhooks/SetPanel?<panel_id>` for any approved panel
on the existing `rules.watch_id`. It has no authentication or body. Forward one
silent APNs payload to the phone; never persist the requested panel on the server
or add retries, queues, polling or recurring background work. The phone remembers
and forwards the received selection. The watch also reads that saved phone value
once on opening, with a 500 ms maximum initial wait and immediate failure fallback.
Late/new selections may change a screen chosen automatically at opening until
manual navigation occurs; afterward they affect only a future default. Manual
navigation later wins, and duplicate deliveries never reapply a selection.
Preserve local Stop/Alarms navigation and initial podcast priority. Selection
receipt and opening-panel lookups never authorize vehicle wakes or commands.
Show exact panel IDs on the phone Watch Tiles page only in Edit mode. This is the
narrow exception to the December 2 navigation prohibition below. Deployment and
app release remain separately authorized; see server/README.md and apple-watch/RELEASE.md.

## Event-driven scheduling — December 8, 2026

Use events and one-shot deadlines instead of idle rule/queue/provider scans.
Home/work charge-limit preparation requires location, not a plug report; alert
on wrong location or unresolved temporary failures. Verify the limit ten minutes
after dispatch, read-only with no wake/reissue. Work capacity monitoring remains
five-minute within its trip window while at work and plugged in, stopping on
confirmed departure/unplugging. Phone screens load on entry and use scoped
foreground events; APNs background fetches only changed flight/configuration data.
No recurring phone background task or Tessie streaming dependency. See server/README.md
and apple-watch/RELEASE.md for delivery and verification status. This supersedes
older plug prerequisites and recurring phone/provider refresh requirements below.

## Direct Tesla providers and Car Automations — December 4, 2026

Deployed source adds direct Tessie access, NWS weather, private BeanKit zones and
editable phone Car Automations with trip/charging status. See server/README.md.
Server/feed rollout is verified; app delivery is recorded in apple-watch/RELEASE.md.
Future deployments and releases require new explicit requests. House controls
stay on HA. Only a submitted command, a vehicle-control tile visibly open for
1.5 seconds, or an already-due approved rule may authorize one bounded shared wake.
This supersedes immediate primary-entry wake and the blanket ban on due-rule wakes.
Status/settings screens, background snapshots and restarts never authorize wakes.
Charging rules adjust limits/current; never explicitly start charging. Preserve
source freshness, binding/credential scoping and durable dispatch boundaries.


## Phone navigation and message retention — December 4, 2026

The phone uses a shared hamburger menu, with Settings at the bottom, including
nested screens and app-owned sheets. Unread badges reflect the phone inbox.
Opening message details or notification Mark Read sets the first read time;
unread messages stay until read/deleted, and read content expires one hour later.
This replaces the previous 12-hour arrival-based retention. Preserve read/deletion
markers against duplicate/late imports, and durable watch-to-phone read receipts.
These remain separate from physical command, alarm and watch-tile behavior.

## Current architecture — December 1, 2026

The user approved replacing the custom HA integration with the standalone service
in `server/`. Phone and watch use BeanKit's HTTPS API; BeanKit owns durable commands,
configuration, FlightSync data delivery, and direct APNs signing. HA is accessed
through its native WebSocket API. Full panel/device administration belongs in phone
settings. Read `server/README.md` before changing this architecture.

This supersedes HA-owned command, pairing, configuration and signing-key placement
requirements below. Preserve their durable acceptance, permission, timing, fresh
evidence, cancellation, supersession, one-shot ambiguity and notification-isolation
invariants with BeanKit as the owner. Do not restore the retired hosted relay.
The former integration is a test-only fixture under `tests/fixtures/legacy_ha`;
never ship it or reintroduce a deployable custom component. Preserve its regression
tests alongside the standalone worker/API tests. Production cutover and app release
remain pending and require explicit authorization; source removal does not unload
the currently running HA integration. No physical actions are authorized by tests.

## Tile navigation — December 2, 2026

Watch navigation is local: restore its last selected tile, except active podcast
playback takes priority on app opening only. Stop Exercise immediately selects
approved Driving Blue locally on the tap; durable command delivery and failure
alerts continue independently. This supersedes all server/HA automatic tile
selection and Stop-completion selection requirements below. Server configuration,
rules, outcomes and service calls must never select tiles. FlightSync trip-status
handling is unchanged; do not add watch trip-status features as part of this work.

## Paired alarms — December 3, 2026

The user approved merging AlarmBeans into BeanKit: an Alarms phone tab, a local
watch tile, and a separate Alarms complication alongside Active Panel. Both apps
require OS 26. AlarmKit and the scheduled WatchKit smart-alarm runtime own alarms
locally; alarms never depend on BeanKit/HA commands, server pairing or APNs.
Preserve AlarmCore's durable two-device acceptance, cancellation tombstones,
recovery, native phone fallback and truthful pending outcomes. Do not restore the
optional AlarmBeans HA preset bridge. See apple-watch/ALARMS.md.

On December 3 the owner accepted BeanKit's parity with AlarmBeans, confirmed both
old alarms stopped, and explicitly waived the remaining device checks for
retirement. Do not report those checks as passed. The Samba source/history archive
is verified and retirement is complete: local checkout removed, Apple app absent
from active inventory, and GitHub repository returns authenticated404 after owner
removal. Dismissal delivery fixes are released in0.16.1(56); paired-device dismissal acceptance
is recorded in apple-watch/ALARMS.md. Build55 predates those fixes.
Preserve the permanent archive; see apple-watch/ALARMS.md for its exact identity.

## Development location

All development and image builds use VM-laptop. Follow the canonical VM/build,
checkout and deployment procedure in `/home/dev/projects/AGENTS.md`; older VPS
build commands and former laptop/VPS workspace paths in this repository are
superseded. The VPS only receives prepared artifacts for requested deployments.
Apple builds retain the existing macOS runner exception under that procedure.

Home Assistant lives at the root. Apple apps live under `apple-watch/`; apply
that directory's AGENTS.md for Apple work. Never reintroduce Wear OS source.
Run tools from each component's directory. Root `.github/workflows/` owns all
workflows; builds and releases require explicit user authorization. The canonical
checkout is `/home/dev/projects/BeanKit` after migration acceptance.

# Home Assistant integration development

## Repository workflow

Canonical repository: `agawlbb/BeanKit`; default branch: `main`.
Follow the VM-wide working procedure in `/home/dev/projects/AGENTS.md`.
Use the existing checkout on `main`, one task at a time; no routine task
branches, extra worktrees or ownership claims. Commit and push completed source changes to `main`.
Use only relevant checks; do not repeat passing checks without a concrete reason.
Questions and status checks are read-only. Preserve unrelated work and credentials.
Deploy only when the user explicitly requests deployment. In every answer state
whether deployment and an app build are needed; do not automatically do either.

Inspect push workflows first. Do not trigger releases, deployment, device installation
or distributable builds without authorization. Never change branch protections
without specific approval. Back up before deletion/history rewrite, exclude ignored
credentials/runtime/signing material, preserve release tags, and use exact-SHA
force-with-lease for authorized rewrites. Never purge recovery archives.

## Required design for future commands

Every new or changed Apple watch HA action must use the shared durable operation
pipeline, including generic devices and new panel types. First-tap completion is
the design goal for valid, authorized targets; ordinary wake and transient delivery
delays must recover without another watch tap. Follow
[COMMAND-OPERATIONS.md](COMMAND-OPERATIONS.md) and the watch repository's
`COMMAND-DELIVERY.md`; do not add a synchronous watch-dependent command path.

- Validate the captured watch/owner/credential, target roles and absolute intent.
  Persist the operation before acknowledging acceptance or starting physical work.
  The same ID and payload return the same operation; reject changed payloads and
  stale/conflicting intents. Selection and unrelated configuration edits must not
  redirect or block a still-valid approved target.
- After durable acceptance, HA owns readiness, bounded wake, delivery, retry and
  confirmation independently of watch connectivity, navigation and polling. Save
  enough state to recover after HA restart within the original deadline. Preserve
  explicit cancellation (including cancellation arriving before submission),
  supersession and credential/role revocation across recovery.
- Classify every command as a retryable desired state or an at-most-once action.
  Persist the dispatch boundary before calling one-shot services. Never replay an
  ambiguous cover, horn, script, scene or equivalent action after a lost response
  or restart. Preserve shared wake ownership and fan-speed debounce across both
  cancellation and restart. Service/provider waits must not hold the global lock
  and prevent other commands from being accepted.
- Keep durable queue acceptance, dispatch acknowledgment and observed completion
  distinct in API results. ALL watch command controls turn their requested state
  teal on authenticated durable HA ownership; this is not physical confirmation.
  HA must still confirm desired states from fresh matching observations and send
  final failures to the dedicated watch outcome route. Scripts/scenes acknowledge dispatch unless
  separately configured completion evidence exists. Vehicle state cannot confirm
  independent music playback. Report ambiguous outcomes as unconfirmed.
- Use the shared 180-second delivery deadline plus 15-second read-only grace;
  retries and duplicate requests must not extend it. Expected wake, retry, rate-
  limit and temporary provider delays stay silent. Reconcile final evidence before
  failure notifications; avoid duplicate/stale alerts and never promote timeout,
  cancellation or unknown state into success. Do not add passive/background wakes.

For each new action, add meaningful regression coverage for durable acceptance,
lost responses and duplicate IDs, retryable delays, observed confirmation,
unavailable/mismatched evidence, expiry, explicit cancellation, supersession,
target/revocation changes, restart recovery and one-shot ambiguity. Exercise its
watch surfaces too, including immediate navigation/wrist-down and stale callbacks.
Document required API capabilities, compatible app/integration versions and
remaining physical checks. Do not claim guaranteed exactly-once physical completion
without target-side support. Deployment requires an explicit user request. Physical vehicle
actions remain subject to explicit user authorization.

## Integration invariants

Keep approval, credentials, entities, panel roles and operations scoped to the
same watch/owner/configuration. Companion keys authorize observations/preferences,
never physical commands. Unlink phone revokes only that companion; watch revocation
revokes both. Revision-check preference writes and keep selection independent of
swipe order. Configuration, snapshots, push and diagnostics never wake vehicles.
Explicit settled visible watch entry and a user-tapped vehicle command may request or join one bounded wake attempt. Passive updates and command retries never initiate additional wakes. Apple command operations expire after 180 seconds plus a 15-second read-only confirmation grace period; expected delays do not trigger one-minute alerts.

All new Apple commands use durable HA-owned operations: persist before acceptance,
continue independently of watch navigation, and restore after restart within the
original deadline. Persist one-shot dispatch boundaries before service calls;
never replay ambiguous horn/cover/script/scene actions. The watch owns durable
handoff until HA accepts; no preflight reads are required for command submission.
Fan speed requests debounce for one second on HA, so wrist-down cannot lose drafts.
Preserve at-most-once one-shot dispatch and bounded Stop continuation. Completed
Stop selects a uniquely matching Driving panel once, without physical commands;
duplicate polls cannot overwrite later manual selection. Local music Stop confirms
available unlocked/climate-on evidence and treats temperature as best effort.
Do not change legacy client semantics incidentally. An HA observation is not
independent physical vehicle proof; APNs acceptance is not device receipt.

Keep private HA storage, relay config/database/APNs keys, diagnostics and music
out of Git and backups of tracked source. Use synthetic test credentials. Preserve
all integration and relay regression tests. Run pytest and Python compilation for
code changes; PHP checks require a supported runtime. Deploy to HA/hosting only when explicitly requested; do not send physical
commands as validation without explicit authorization.

## Required entry, notification and timing contract

Visible settled vehicle entry submits a single role-scoped wake and performs a
bounded readiness/state refresh. Passive snapshots and cosmetic panel changes must
not cancel it, and passive/offscreen updates must never initiate a wake. Treat
stale online/climate observations as unknown; use HA last_reported/last_updated
freshness, not cached values, for wake suppression and outcome confirmation. This
is HA evidence, not independent proof of physical state.

All user commands, including Work Morning climate, require terminal outcome alert
handling independent of watch screen lifetime. The command APNs destination is
watch-only and separate from phone snapshot registration. Keep normal delays
silent; deduplicate retries by operation/outcome and suppress stale/superseded
failures. Entry-only wake trouble is diagnostic, not an extra command alert.
Preserve bounded retry/recovery and record whether APNs accepted a notification;
never equate APNs acceptance with watch receipt. Notification permission and direct APNs signing credentials remain prerequisites.
HA 0.13.0 sends pushes directly to Apple; no hosted relay fallback is permitted.
The signing key stays in /config/fancontrol-apns.p8, outside source and diagnostics.
Preserve fixed phone/watch topics, token isolation and bounded outcome handling.

Keep server timing/events bounded and correlated by operation ID: request arrival,
authenticated registration, durable acceptance, wake dispatch/online observation,
command dispatch/return, terminal result and notification result. Do not accept
client-supplied server timestamps. Duplicate requests preserve the original times;
no credentials, tokens, URLs or full request bodies belong in these diagnostics.

## GitHub Actions runners

Use only standard GitHub-hosted runners. Never select larger or paid runners,
including `-large`, `-xlarge`, GPU runners, or custom paid runner pools, even
for public repositories. Public repository status does not make larger runners
free. Apply this rule to `runs-on`, matrices, reusable workflows, workflow inputs,
and manual dispatches; do not provide a paid-runner option or fallback. Current
standard examples include `ubuntu-latest`, `windows-latest`, `macos-15`, and
`xcode-27` (without `-xlarge`). Verify unfamiliar labels against GitHub's official
runner and billing documentation before use. If a job cannot complete on a
standard runner, report the limitation instead of switching to a paid runner.
Build and release authorization requirements still apply.

Build56 dismissal retest accepted: watch-to-phone Stop works; phone-to-watch Stop
from the watch system alarm screen completes when BeanKit is opened on watch,
as required by watchOS scheduled-session invalidation rules. Owner reports no
further issues. The unshipped pending-status UI change was withdrawn; no new build.

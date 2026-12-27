## Product scope

## Work charging timers and minimal status — December 27, 2026

Car Automations shows the scheduled Charging test time before the trip's test
outcome, then Charging starts and an editable departure offset afterward. Use
device-local weekday/time/time-zone labels. Never display an offset before an
outcome or carry a prior trip's offset into a new trip. Current charge and Set
limit are the only vehicle-status rows; remove the expanded Car status section.
Disable for this trip stops all remaining trip automations except Sentry-on,
leaves any temporary limit untouched and persists through trip revisions/restarts.
The next trip runs normally. Use server revision checks and scoped foreground
events; screen reads never authorize wakes. Root AGENTS.md owns timer/test policy.
Source implementation is authorized; deployment/app build/release is not.

## Phone UI and watch navigation — December 15, 2026

Messages becoming visible reads the entire inbox, including subsequent visible
arrivals; retain earliest read times and one-hour expiry. Watch Tiles provides
swipe inclusion/Available Tiles in Edit and opening-default selection outside
Edit. Later watch selection becomes the new default. Visibility affects swipes
only. All IDs appear in Edit; bedroom_fan and podcast also resolve through
SetPanel. Watch Alarms is complication-only, with no swipe or saved opening
default. Preserve local alarms and ordinary command/navigation protections.
This supersedes prior restrictions on phone opening-default selection and prior
Alarms swipe/default behavior. Car Automations separates plan/status/settings
and edits labelled rows, preserving server policy and revision checks.
The owner authorized server deployment and app release for these changes.

## Charging starts — December 10, 2026

Show Charging starts with weekday and time in the mobile device's time zone,
including the time-zone label and daylight saving at the scheduled time; use the
device locale and 12/24-hour preference. No calendar date or location/past-time
gate on this row. Display the server's actual scheduled limit/time, including
its conservative highest-limit/longest-time fallback. Server policy is recorded
in the root AGENTS.md. App build/release is authorized for this change only.

## SetPanel webhook — December 8, 2026 (deployed/released 0.20.0 (61))

The owner approved HA selecting an opening panel via the standalone server's
unauthenticated `POST /v1/webhooks/SetPanel?<panel_id>`. The phone stores the panel
from the silent APNs payload directly and forwards it with its existing update ID;
the watch applies a received selection once. No server selection storage, queues,
retries, polling or recurring background tasks. On opening, perform one local
phone lookup, wait at most 500 ms, and fall back immediately on known failure.
A late/new selection may replace an automatically opened screen until manual
navigation, after which it affects only a future default. Swipes, Settings,
explicit Alarms and Stop Exercise's local navigation protect the current screen.
Preserve command/audio continuity, initial podcast priority and ordinary visible
entry rules; receipt never authorizes a vehicle wake. Show exact panel IDs beneath
phone Watch Tiles names only in Edit mode. This is the narrow exception to the
December 2 navigation prohibition below. Delivery is verified in RELEASE.md;
future builds/releases require a new explicit request.

## Event-driven refresh — December 8, 2026

Screens load current values on opening; bounded failed-read recovery and real
connectivity restoration may retry while relevant. Foreground updates use scoped
server events. No 15-second foreground loop, 30-second Car Automations loop or
recurring BGAppRefresh task. APNs messages store their payload directly; background
flight/configuration hints fetch only their changed families and acknowledge
applied generations. Watch entry reads, command outcomes and local alarms remain
separate. This supersedes older phone polling/background-refresh requirements.
Delivery status is recorded in RELEASE.md.

## Car Automations and delayed entry — December 4, 2026

Car Automations is an owner phone menu destination above Settings, with read-only
trip/charging status and tappable charging rule values. Preserve draft/revision
protection. Its status reads never wake. Scheduled preparation uses device time;
completion estimates use the car time zone and source observation timestamp.
Vehicle-control entry waits 1.5 seconds on launch, swipe and Settings return;
leaving/wrist-down cancels the unsubmitted entry work. This replaces immediate
primary-entry wake below. User command taps bypass the delay. Server-approved due
rules may join the same bounded wake; configuration, snapshots and restarts cannot.
Server/feed deployment is verified. See server/README.md and RELEASE.md for
coordinated app delivery; future releases still require an explicit request.

## Phone navigation and messages — December 4, 2026

Use the shared hamburger menu on all app-owned phone screens and sheets, with
Settings pinned at the bottom. Preserve unsaved-edit confirmation and system-owned
dialogs. Read status is independent of navigation presentation history: opening
message details or tapping notification Mark Read sets the earliest read time.
Unread messages remain until read/deleted; read content expires one hour later.
Duplicates and late watch receipts never restart retention or resurrect content.
App-icon/menu badges use the phone shared inbox, never APNs attempt counts.
Keep the message extension/store/read receipts separate from AlarmCore and durable
physical commands. PhoneModel/WatchCompanion remain the only WCSession delegates.
Release/device verification is recorded in RELEASE.md; do not infer physical or
APNs receipt acceptance from automated checks.

## Device-local alarms — December 3, 2026

The approved AlarmBeans merge adds Alarms on phone and watch plus a distinct
Alarms complication; iOS/watchOS 26 is the minimum. Keep scheduling local:
AlarmKit on phone and scheduled WatchKit smart-alarm runtime on watch. AlarmCore's
persisted prepare/confirm/cancel protocol is separate from the server command
pipeline. Never replace the native fallback with notifications or couple it to
server pairing, tile lifetime, connectivity, playback or polling.

PhoneModel and WatchCompanion are the sole WCSession delegates. AlarmConnectivity
is an adapter, not a delegate. Preserve application-context namespaces on every
write/reset, durable alarm transfers on server unlink, background delivery draining
and synchronous runtime delegate restoration. No optional HA bridge is installed.
The owner explicitly accepted current parity and waived remaining retirement
device checks on December 3, with both old alarms stopped. Those checks are not
claimed passed. Retirement is complete: the verified Samba archive is retained,
local source is removed, and owner-side Apple/GitHub removals are independently
verified. Preserve the archive. Dismissal delivery fixes are released in0.16.1(56);
paired-device dismissal acceptance is recorded in ALARMS.md. Build55 predates those fixes.

## Current backend — December 1, 2026

The user approved the standalone BeanKit server migration. Apps use `/v1` endpoints
on the paired BeanKit server exclusively, including FlightSync data. Phone settings
own pairing approval, HA entity/panel configuration and revocation. Phone-led
provisioning transfers the configured server to the OS-connected watch, using
watch-owned RSA pairing and owner-phone approval. Preserve existing panels,
preferences and downloaded music; do not require manual watch URL entry or
forgetting its connection for server migration. This supersedes references below to HA as the app endpoint,
operation owner, settings host, or holder of Apple signing credentials. BeanKit now
owns those responsibilities; preserve all existing command deadlines, durable
handoff, gray/teal receipt semantics, stale-callback protection and independent
watch failure notification behavior. Read `../server/README.md`. App builds,
releases, deployment and physical command checks still need explicit authorization.

Do not add user-facing features, controls, screens or workflows unless the user
requested them or they are necessary to complete the requested behavior. Ask before
adding optional UI. Keep changes limited to the requested scope.

## Tile navigation — December 2, 2026

Restore the watch's locally saved last tile across configuration revisions and
order edits. Active podcast playback overrides opening only; manual navigation
remains available. Stop Exercise selects approved Driving Blue immediately on
tap, locally, while the existing durable command and alerts continue. Missing
Driving Blue leaves the current tile. Server selection and the phone Opening
tile setting are removed. This supersedes older selection/revision and
Stop-completion navigation requirements below. Keep FlightSync status unchanged.

## Foreground command handoff — November 1, 2026

User-authorized task `fix/foreground-command-handoff`, based on canonical main
`56dddf61681811c65d239aab3f426e9384d3bd69`, replaces the background-upload-only rule.
Persist the absolute intent first, then submit immediately through reusable foreground
HTTPS. App inactivity or a foreground transport failure starts at most one background
continuation with the same operation ID, intent and original ten-second deadline,
but a fresh authentication nonce. HA serializes and deduplicates same-ID submissions;
this is not permission to repeat physical actions. Navigation alone does not cancel
handoff. No preflight, local endpoint fallback, polling or reopening replay is added.
Authenticated receipts remain authoritative; a failed continuation cannot reject a
foreground request still in flight. Diagnostics retain numeric transport error codes.

# Apple Watch and iPhone development

## Current command contract — October 30, 2026

This user-approved contract supersedes older watch retry, monitoring and receipt
duration rules below. Use the per-watch configured remote HTTPS URL exclusively;
never hardcode an HA host or fall back to a local address. The watch saves one
absolute intent and schedules one upload, with a ten-second handoff deadline from
the tap. No foreground duplicate submission, delivery retry, reopening replay or
execution polling. Navigation does not cancel the scheduled handoff. On authenticated
ownership HA alone continues execution, wake, retries and failure notification.
HA's 180-second execution window remains independent of the watch's ten seconds.
Action buttons show gray Activated during handoff, restore their command name on
handoff failure, and show teal Activated for five seconds after acknowledgment
before restoring their normal name/appearance. Stale callbacks/timers must not
affect newer taps or other targets. State controls still project absolute intent.
The long-press settings screen keeps the saved remote URL under Connection details
and offers a bounded authenticated read-only connection test. It never wakes a vehicle.
Entry wake submits once; there is no watch-side readiness/status polling afterward.

## Repository workflow

Canonical repository: `agawlbb/BeanKit`; default branch: `main`.
Follow the VM-wide working procedure in `/home/dev/projects/AGENTS.md`.
Use the existing checkout on `main`, one task at a time; no routine task
branches, extra worktrees or ownership claims. Commit and push completed source changes to `main`.
Use only relevant checks; do not repeat passing checks without a concrete reason.
Questions and status checks are read-only. Preserve unrelated work and credentials.
Deploy only when the user explicitly requests deployment. In every answer state
whether deployment and an app build are needed; do not automatically do either.

## Release authorization clarification — November 15, 2026

A completed release request is not standing authorization for later releases.
The user authorized finishing the already-started 0.12.3 (31) release only.
Future releases require a new explicit user request; do not infer permission
from earlier completed release requests or ordinary bug reports.

Inspect push workflows first. Do not trigger releases, deployment, device installation
or distributable builds without authorization. Never change branch protections
without specific approval. Back up before deletion/history rewrite, exclude ignored
credentials/runtime/signing material, preserve release tags, and use exact-SHA
force-with-lease for authorized rewrites. Never purge recovery archives.

## Required design for future controls

Apply these rules to every new or changed HA-controlled action on every watch
surface, including panels, shortcuts and complications. First-tap completion is
the design goal for a valid, authorized target: recover ordinary wake, transport
and provider delays without requiring another tap. Do not add a separate delivery
path for a new control. Use the shared command outbox and HA operation API described
in [COMMAND-DELIVERY.md](COMMAND-DELIVERY.md), with the corresponding server contract
in the HA repository's `COMMAND-OPERATIONS.md`.

- Capture one absolute intent, approved target, unique operation ID and original
  deadline at the tap. Save it securely and schedule background submission before
  monitoring. Retries, endpoint fallback and reopening must use that same intent
  and ID; never recompute a toggle from a later read. No preflight read may gate
  submission. HA remains authoritative for authorization and role validation.
- The watch owns delivery until HA durably acknowledges acceptance; HA then owns
  readiness, bounded wake, execution, retry and confirmation. Screen navigation,
  wrist-down and UI task cancellation must not cancel handoff or accepted work.
  Reopening reconciles the saved operation. Only explicit cancellation, a newer
  conflicting intent, revocation/target invalidation or expiry may stop it.
- Keep queue acceptance, dispatch acknowledgment and confirmed outcome distinct.
  Project the requested outcome immediately in gray. For EVERY command control, teal requested ON/OFF, speed, cover state or Activated means authenticated HA ownership of this exact operation and target, not physical completion. Never put projected state
  in the observed cache. Scripts/scenes/horn/music receipts do not prove physical
  completion or playback. Stale callbacks must not change a newer request.
- Declare whether each new command is a retryable desired state or an at-most-once
  action. Persist one-shot dispatch boundaries on HA; never blindly replay an
  ambiguous action for better feedback. Keep conflicting controls disabled while
  preserving supported opposite-intent supersession and fan-speed adjustment.
- Keep expected wake/retry delays silent through the shared 180-second delivery
  and 15-second read-only grace policy. Treat transient network errors, rate limits
  and temporary server errors as retryable within that deadline. Final failures
  stay gray; never claim an unproven success.
- Local-only actions such as audio and volume remain watch-owned; their feedback
  and evidence must remain independent of HA or vehicle completion. Keep background
  command transfer separate from passive reads; do not add background polling or
  passive vehicle wakes. Clear saved command credentials when forgetting pairing.

Before delivering a new command, cover immediate feedback, early navigation and
wrist-down, lost acceptance responses, same-ID retry/fallback, delayed/unavailable
or mismatched evidence, terminal failure, explicit cancellation, supersession,
stale callbacks, target/revocation changes and restart recovery. Verify the HA
worker and any one-shot recovery behavior as well as the watch path. Add meaningful
regression coverage and record paired-device checks that automation cannot prove.
Do not promise guaranteed OS scheduling or exactly-once physical effects when the
target supplies no deduplication/definitive acknowledgment. Coordinate required HA
capabilities and version compatibility before introducing a dependent app action.

## Current behavior

The iPhone owns routine APNs/background refresh and visible-phone polling. The
watch renders persisted snapshots and asks the phone once on visible entry; do
not add routine watch background polling or an unbounded foreground refresh loop.
Every displayed nonvehicle control also performs one bounded authenticated HA state
read on entry, without requiring a phone or command tap. Available ON/OFF and speed
observations may turn teal; unknown/unavailable data and saved snapshots stay gray.
Keep this separate from command acknowledgment and vehicle report-age checks.
Vehicle changes must preserve this opening-screen behavior for fans, lights,
switches, booleans and nonvehicle panels. Cover opening without issuing a command
when validating refresh changes. Bounded visible-entry wake/readiness confirmation is required. Phone/background
reads never wake vehicles. Direct watch commands remain independent of the phone. Save every absolute intent
in the keychain outbox and schedule its background upload before monitoring.
HA owns durable execution after acceptance, across watch navigation/inactivity and
HA restart. Leaving cancels observation/entry work only, never accepted delivery.
Resume the same operation on return; unrelated selection/config changes must not
block a valid captured target. No command preflight reads or watch background polling.

A swiped tile persists as the local opening tile until another swipe or an HA selection/configuration revision. Saved phone preferences define a fixed swipe order;
swiping never changes HA selection. Settings is reached by holding a watch page,
not by swiping. Keep the phone UI minimal. Only Driving has an identification stripe.
Visible primary vehicle entry wakes after target validation without artificial
delay; swipe entry waits 1.5 seconds continuously visible. Leaving cancels entry
work. Explicit vehicle taps may start or join one bounded wake attempt. Prefetch/configuration/background reads and command retries never initiate additional wake requests. Apple commands allow 180 seconds plus 15 seconds of read-only confirmation; expected wake/retry delays remain silent.

## Command evidence

Immediately project the requested absolute outcome in gray on the originating
control. Never store projection as observed state. Gray toggles remain tappable:
an opposite absolute intent supersedes earlier UI work. Preserve the one-second
fan-speed quiet window on HA; the watch hands off each revised draft immediately. Stale responses cannot recolor another request or target.
Authenticated HA ownership turns every requested command control teal immediately, including Climate. Execution/conflicting-control protection remains pending independently of color. Terminal failed/unconfirmed/cancelled results turn it gray. Observed state and its freshness are tracked separately; unknown observations are never confirmed.
Garage/trunk initial CLOSED is only a gray assumption; its first tap is absolute
OPEN. Dispatch cover/script/scene/music requests at most once per tap.

Command feedback uses color on the existing control, without separate status
messages such as Requested, Waiting for Home Assistant, Request accepted or Not
confirmed. Action buttons intentionally change to Activated after a tap; retain that behavior. Do not use REQUESTED as a generic replacement. State controls immediately show the requested ON/OFF, OPEN/CLOSED
or speed in gray; authenticated ownership promotes their color to teal before physical completion. Failures stay gray.
Setup, pairing and audio-route guidance are separate from command feedback.

Leave for Work, Horn, Start/Stop Exercise and Podcast show gray Activated after a tap. Teal Activated means an authenticated response matching this operation confirms HA has received the command and owns ensuring completion. Active operation statuses acknowledge that handoff before dispatch/completion. It does not prove physical completion or playback. Keep monitoring and conflict protection independent of the receipt color; terminal failures remain gray. Resetting session presentation on
leaving/configuration change must not delete saved operations or prevent
reconciliation on return. Generic script/scene controls preserve their existing
receipt semantics. Pending conflicting actions remain disabled.
Stop continuation must survive accepted dispatch; Driving selection requires HA
operation completion. Local Exercise Stop confirms unlock and climate on; the
63 F temperature request is best effort. Preserve existing legacy-client semantics.

Keep imported audio private and offline on the watch. Verify a whole replacement
before installing it; preserve the playing library until the next session. Phone
snapshots contain no command credential and cannot confirm a watch command.

## Validation

Preserve regression tests and build/release configuration. For command changes,
cover immediate intent, delayed/mismatched/unavailable evidence, confirmation,
failure/cancellation and stale callbacks across exposed surfaces. Run appropriate
core tests; simulator/signing builds require their own authorization. Report exact
source and remaining paired-device checks. Automated checks do not establish real
watch rendering, APNs delivery, playback or vehicle behavior.

## Entry, outcome notifications and timing

Vehicle panels perform one scoped, bounded wake/readiness refresh on visible settled
entry. Passive snapshots cannot cancel that coordinator or initiate an offscreen
wake. Cold/unconfirmed climate presentation assumes OFF in gray, making its first
tap an absolute ON intent; never toggle from stale cached ON. Once tapped, preserve
the captured absolute intent through leaving, retries and configuration refreshes.
Foreground and background authenticated receipts update the same visible control;
reopening reconciles the latest keychain receipt before another network read.

User-command terminal failures use HA-owned APNs to a dedicated watch destination;
phone snapshot registration cannot replace it. No failure alert for ordinary wake
or pending delays. A bounded local not-confirmed fallback covers missing HA
acknowledgment; cancel it when HA ownership is received. Entry-only wake failures
are diagnostic, not extra user-command alerts. HA 0.13.1 sends directly to Apple;
no hosted relay is used. Notification permission, HA-owned APNs signing credentials
and OS delivery remain prerequisites; APNs acceptance is not receipt. Keep signing
keys on HA, never in the phone/watch app or source.
On recovery, reconcile pending/delivered local alerts against the current outbox,
pairing, target roles, acknowledgment and original issue time. Never replay an
overdue timer or notify from an orphaned/obsolete callback. Local alert relevance
is bounded to five minutes from the original tap; native timers still target
195 seconds plus 30 seconds of transport grace. Deduplicate local fallback and
terminal alerts, recheck relevance after asynchronous permission/notification work,
and remove obsolete legacy Exercise timers. Entry reads/wakes never create alerts.
Keep all timing diagnostics bounded and correlated by operation ID. Record tap,
submission, acknowledgment received/displayed and entry wake/state-display timing;
never log credentials, tokens, URL contents or full request bodies. Preserve these
rules and meaningful lifecycle/notification regression coverage for future controls.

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

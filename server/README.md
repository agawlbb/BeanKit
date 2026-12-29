## Trip-end return and charge-limit disable correction — deployed December 29, 2026

At the FlightSync on-trip to
off-trip transition, BeanKit persists one return job before acquiring vehicle
readiness. It checks the last known Work Parking location and plugged-in state
without an age cutoff on either report. The bounded worker turns on climate and
Sentry, then sends one BeanKit phone notification after both are confirmed; an
unconfirmed outcome uses the existing failure notification. Layover off-duty
changes do not trigger it. Duplicate events/restarts retain the job and original
deadline; unrelated charging-settings changes do not cancel it.

The existing “Disable for this trip” button affects automatic charge-limit
adjustments only: the test, restoration and planned limit changes stop for that
trip, leaving the current limit untouched. Charging-current monitoring, return
climate, Sentry and the return notification continue. Trip-specific charge-limit
disabling persists across restart/end revisions; a new trip runs normally.
The corrected behavior is documented here, and references to the control have
been removed from both AGENTS.md files at the owner's request.

This correction uses the existing app/API; no app code or build is required for
it. The owner requested removal of the unshipped meal-cache special case;
that patch is removed and no app release remains pending for it.
The owner explicitly requested server deployment after removing that patch.
Source `e37dac6` is deployed as `beankit:vm-e37dac6`, started
`2026-12-29T04:33:29.62683002Z`. Only BeanKit was recreated with
`--no-build --no-deps --wait`; effective Compose differs only in its image pin.
All 32 shipped source files match the committed inventory (requirements are
build-only pins). Python 3.13.18/all 33 package versions, image runtime settings,
resource/security/mount/network policy and private-file fingerprints match
preflight. All 15 unrelated containers retain identity/start/restart/OOM state.
Healthy, zero restarts/OOM/log errors; public HTTPS health 200 and HA connected.
No app build/release, live vehicle command or synthetic notification was sent.

Verification: all 592 Python regressions pass; all 27 server modules compile.
Synthetic coverage includes seven-day-old location/plug reports, wrong location,
unplugging, unavailable telemetry/feed recovery, restart and duplicate suppression,
lost command responses, both confirmed settings and the single notification,
and charge-limit-only disabling with current monitoring/return actions preserved.

The exact deployment image passed 579 Python checks offline at production
192 MiB/no swap/PIDs64 limits (one CPU). The eight unchanged historical PHP
fixtures passed separately in the supported development runtime; PHP is absent
from the server image. Cache-patch removal matches the three released Swift
files; standard `xcode-27` Core validation `52448946205` passed 214 core tests
and all SDK typechecks. No app archive/release was dispatched.

Image manifest `sha256:5745dcb3ef70f556f4ce6c5028f6c17e58239f294e10b26d5984ac03a8af06f6`;
config `sha256:68f01d2d1dc24f3842004f55af62a991b89dcf81008ca5e2a36de69b715a8f52`;
archive SHA256 `322c6d6f126c53d02260624cad27b39513f88107d34cf8550fdcf9ce3908f021`.
Loaded/running image identity matches the verified export.

Cleanup verified: VPS atomic `.compose.return.next` absent; superseded
unreferenced `beankit:vm-35a8665` removed, no VPS archive/source tree was staged.
VM `build/return-deploy`, `.return-deploy.ext4`, `.return-deploy.control.json`,
both namespace mounts, loop binding and `/dev/.beankit-return/loop1` removed.
Contexts/exports/tests/dependencies/raw checks/task builder state are gone;
shared builder cache restored, worker stopped, local test image removed.
VM 130 GiB/VPS 32 GiB free. No disposable artifact or pending deployment/app build.

## Calendar meals — server deployment December 27, 2026

The owner requested server deployment and an app release. FlightSync source
`e18b0c4` and BeanKit `35a8665` are deployed as `flightsync:vm-e18b0c4` and
`beankit:vm-35a8665`; infrastructure `fae3b05` changes only their image pins.
Calendar details show a full meal after departure gate; BeanKit receives the same
canonical calendar meal and validates its optional string field. The updated
flight tile abbreviates breakfast/lunch/dinner/midnight as B/L/D/M on the gate
line, hiding missing and completed meals.

Both healthy, zero restarts/OOM, unchanged runtime policy fingerprints, all 14
unrelated container identities/start/restart/OOM states unchanged. Live
authenticated FlightSync and fresh BeanKit stored flight digests agree and
contain meal fields. Public HTTPS health/sync-health 200; calendar fresh and HA
connected. All 88/32 shipped source files match their respective source commits
(excluding BeanKit build-only pinned requirements). Python 3.13.18 and 51/33
package versions match preflight. Normal repository Dockerfiles built on the
bounded VM worker; BeanKit requirements pinned to deployed public versions.
Exact-image offline tests at production limits: FlightSync 143 checks (142 pass,
optional MariaDB skip), BeanKit API 25 pass. Existing development MariaDB test
tables were preserved when its guard prevented a destructive fixture reset.
No provider test, physical command or synthetic notification was submitted.

VPS staging `/home/debian/.deploy-meals`, `.deploy-meals.ext4` and both
`.compose.meals.next` candidates removed; superseded unreferenced
`vm-0ea6734`/`vm-ae84b56` images removed. See
[FlightSync deployment record](../../FlightSync/docs/DEPLOYMENT.md) and
[BeanKit app release](../apple-watch/RELEASE.md) for delivery status.

BeanKit phone/watch 0.24.1 (68), source `35a8665`, tag `v0.24.1-build68`,
is released and independently verified VALID/IN_BETA_TESTING in the existing
Internal group. Standard-runner Core validation `52136282957` passed 214/65
BeanKitCore/AlarmCore tests and all SDK checks; release `52136452586` passed
signing/upload/processing/group checks. Its processing artifact was deleted;
both runs retain zero artifacts. No deployment or app build remains pending.

VM FlightSync `build/meal-release`, `.meal-release.ext4`, `.meal-loop`, both
namespace mounts and task builder state are absent. Shared builder restored/
stopped, local verification images removed; VM 131 GiB/VPS 32 GiB free.

# Charge-test wake correction — December 27, 2026

The owner authorized the correction, server deployment and one corrective physical
test to measure the current trip's offset. Due tests now persist a preparing phase,
request the existing bounded wake, then wait up to the existing three-minute
readiness deadline for fresh charge/plug data. Stale cached data no longer prevents
waking. Confirmed unplugging or being outside Work fails; unavailable data fails
only after the bounded attempt. No explicit start-charging command is added.
The five-minute stabilization deadline is followed by bounded fresh-estimate
acquisition, rather than rejecting the first cached sample immediately. Limit
confirmation retains the first dispatch timestamp across retries. Current-trip
failure state records only phase/reason/time; no continuous history is introduced.
An explicitly rearmed corrective attempt can notify independently of the earlier
failed test. Restart, manual-limit preservation and trip disable still apply.
FlightSync preserves its private charging identity across matching source alias/
time revisions, without changing public schedule IDs.

BeanKit `ae84b56` is deployed as `beankit:vm-ae84b56`, preceded by FlightSync
`0ea6734` as `flightsync:vm-0ea6734`; infrastructure pin `8c43643`. Both healthy
with zero restarts/OOM. Effective Compose differs only in image references;
public image runtime environment, user, command, working directory and health
configuration are unchanged. All 33/87 shipped files match source. Python 3.13.18
and all 33/51 installed packages match the original public runtime exports.
Public BeanKit health and FlightSync health/sync-health return 200. Fourteen
unrelated containers retain identity/start/restart/OOM states.

BeanKit's full source suite passed 582 checks before the attempt-notification
addition; all 37 final focused charging checks pass in development and the exact
192 MiB/no-swap/PIDs64 image. FlightSync's exact 256 MiB/no-swap/PIDs128 image
completed 50 publisher/schedule checks (49 passed, one optional MariaDB skip). The
broader development selection has 73 passes, one optional skip and one existing
UTC Z/+00:00 formatting assertion failure in the diversion consumer test; the
same failure was reproduced against unchanged deployed source. No database
tables were deleted to run tests. All 27/61 application Python modules compile.

The explicitly authorized live attempt
`corrective-49136c49f0a44fcdb4393e47d7342bb6` completed successfully on the active
trip. It woke the car, saved 60%, set/confirmed 100% and waited five minutes from
charging confirmation (14:10:55Z through 14:15:55Z). Fresh estimate timestamp
14:16:24Z reported 3,885 minutes (64h45m); both provider minute/hour fields agree.
The specified 20% margin gives 4,662 minutes (77h42m), saved with source=measured
and no failure, editable for this trip. Restore to 60% was dispatched at 14:16:30Z
and the restoration phase completed. The calculated normal return-change time,
December 26 00:01 EST, was already past, so its ordinary one-shot job immediately
set 100% at December 27 09:16:45 EST and completed. Subsequent cached vehicle
telemetry reports Charging, 100% limit and 12 A. The long estimate is the provider's
reported value; it was not replaced with an invented shorter duration. No explicit
start-charging command was used. This verifies one real test cycle, not every
future condition or APNs receipt. No app change/build/release was needed.

Cleanup verified: VPS `/home/debian/.deploy-work-test-correction` and both
`.compose.work-test-correction.next` candidates are absent; unreferenced superseded
`beankit:vm-8614564`/`flightsync:vm-3786b3f` images removed. VM
`BeanKit/build/work-test-correction`, `.work-test-correction.ext4`, both namespace
mounts, loop binding and `/dev/.work-test-correction/loop1` node/directory are
absent. Contexts, exports, synthetic tests/dependencies, three pytest temporary
directories, task builder state, local verification images and control/metadata
files removed. Shared builder restored/stopped; VM 131 GiB/VPS 32 GiB free. No
disposable task artifact retained; no deployment or app build remains pending.

Image manifest `sha256:fbcb07f5d6bf68f72986adc0ad07b212c3653a0a2f9f13fe54dfdf9c88023f91`;
config `sha256:691ce67ec46ed105cd145e8f18d178cd4f03cc3de41a45debde833e5377db491`;
archive SHA-256 `6754b02f6f435e70cb1fffe09bee652d136707c294fd67fbb06b0dd0672858f3`.

# Measured work charging — deployed December 27, 2026

Work preparation now uses persisted trip-scoped one-shot test and limit-change
timers. Trip durations >=60 hours test 48 hours before end; >=36 hours test 24
hours before end; shorter trips test six hours after start. Input events rearm
changed deadlines; no recurring work schedule or weather scan is added. Overdue
tests run once while active. Recovery preserves test phases and original limits.

The test uses the valid KCLT forecast nearest trip end minus 5°F (colder on ties;
highest configured limit if unavailable), confirms charging, waits five minutes,
and adds 20% to a fresh remaining-time estimate. The original limit is restored
unless manually changed or the trip disabled. Failure notifies once and selects
an editable 12-hour offset. A 60% limit with <=58% battery skips the test and sets
the return limit immediately. Actual charging retains the existing temperature/
capacity fallback policy; no explicit start-charging command is added.

`car_automations_status` adds nullable `work_trip` with `trip_id`, `revision`,
`disabled`, `phase`, `source`, `test_at`, `planned_at`, and `offset_minutes`.
`POST /v1/owner/car_automations_trip_update` takes `trip_id`, `revision`, and
either `disable: true` or `offset_minutes` (>0 through 10080). Before an outcome
there is no offset/start time. The originally deployed disable behavior also
suppressed current changes and return climate; that scope is corrected by the
December 29 source change above. Disabling is limited to automatic charge-limit
adjustments for the current trip. Reads expose current charge/limit even without a trip.
Retired work timing fields are ignored on migration/legacy writes.

Delivery requires the FlightSync feed additions `current_trip_id` and
`current_trip_start`, alongside `current_trip_end`. Deploy FlightSync first, then
BeanKit, and release the updated phone UI together. Until the feed supplies trip
identity/start, retired work limit rules remain disabled. Existing home charging,
work-current monitoring and manual command handling remain separate. The updated
app is required to edit charging settings and the new offset/disable controls.
The owner requested coordinated server deployment and app release. BeanKit source
`8614564` is deployed as `beankit:vm-8614564`, started
`2026-12-27T04:33:43.277856282Z`. FlightSync `3786b3f` was deployed first.
BeanKit manifest `sha256:cc16139cd07c8deaedc92206768a56355292dff7accc3496b8203e0650b2bac0`;
config `sha256:eac164e12bd2e2660e250292b67899234426f4faa4e5775013f5eb35ede41c1b`;
archive SHA-256 `9949f2dcb6362d4ee9fc4e85cd25aa579d220fa2a88bdfa787cf34e9d72b3d62`.

The exact network-isolated image passed 563 Python checks at production 192 MiB/
no-swap/PIDs64 limits. Eight unchanged PHP fixtures passed separately in the
supported development runtime. All 33 shipped files match the reviewed source;
27 Python modules compile. Python 3.13.18 and all 33 installed package versions
are unchanged (fingerprint
`0dff14fe6e70aaf598df2fdc3539e02c9655dd09ed29df49ff54806e07c507e5`).

Public HTTPS health and authenticated encrypted companion reads pass. Owner trip
writes require authentication; the live active-trip feed supplies stable identity
and start, and one durable work timer record exists. HA is connected; Tessie
remains disconnected as before. Effective Compose changed only each image;
resource/security settings, environment, mounts, networks and private-file hashes
match preflight. All 13 unrelated container identities/start/restart counts match.
Both services are healthy with zero restarts/OOM. No physical command, wake or
synthetic notification was submitted for validation. App 0.24.0 (67) is released
and independently verified in Internal TestFlight;
see [RELEASE.md](../apple-watch/RELEASE.md).

Cleanup verified: VPS `/home/debian/.deploy-work-charge-release` and both
`.compose.work-charge-release.next` candidates are absent. Superseded unreferenced
`beankit:vm-e73819e` and `flightsync:vm-ec4bf51` images were removed. VM
`BeanKit/build/work-charge-release`, `.work-charge-release.ext4`, both namespace
mounts, loop binding and `/dev/.work-charge-release/loop1` are absent. Contexts,
exports, task builder state and local verification images were removed; shared
builder restored/stopped. VM has 131 GiB free. No disposable task artifact retained.

# Fan direction — December 24, 2026, deployed

The owner requested server deployment and app release. Source `e73819e` is
deployed as `beankit:vm-e73819e`, infrastructure `bd85ea8`, started
`2026-12-24T15:29:07.830907515Z`. Manifest
`37d48a5bb2d3db82a4a79ab4ebcd0ef629bdd3b2ecbba642fd08e8b1a8f5b54d`,
config `224aaa21751ea810fb5da4b6387f3005ba7adbcd665d7684affa40dc605afe00`,
archive SHA-256 `f7df4a1d3df466c43a02efdb50fefb11751803c5300ca77b6dec0e5af121bf52`.

Raw fan devices and fan panels accept absolute `direction_forward` and
`direction_reverse` through the shared durable worker, calling HA
`fan.set_direction`. Fresh matching HA direction evidence confirms completion;
unknown, stale or unavailable evidence cannot. Direction remains retryable,
with the existing deadline, cancellation, supersession, restart and scoped
credential checks. Companion and watch observations include direction.

The exact network-isolated image passed 534 Python checks at production
192 MiB/no-swap/PIDs64 limits; the eight unchanged PHP fixtures passed in the
earlier development suite. All 26 server modules compile. The image preserves
Python 3.13.18 and all 33 installed package versions from the previous image;
package fingerprint `0dff14fe6e70aaf598df2fdc3539e02c9655dd09ed29df49ff54806e07c507e5`.
All 32 deployed source files match. HTTPS health, authenticated companion reads,
HA connection and configured fan direction capability pass. Pairing, credentials,
mounts, networks, environment, resource/security settings and all 15 unrelated
container identities are preserved. Zero restarts/OOM. Tessie was disconnected
before and after; this deployment does not change provider configuration.
No physical command, wake or synthetic notification was sent.

Superseded VPS image `vm-f4a9acf` and atomic Compose candidate are absent.
VM `build/fan-release`, `build/.fan-release.ext4`, `build/.fan-release.loop`, both
namespace mounts, loop device, copied runtime/context, test dependencies/scratch,
exports and local validation image are removed. Shared builder cache is restored
and its worker stopped; VM 137 GiB free. No disposable server artifact remains.
App 0.23.0 (66) is released and independently verified in Internal TestFlight;
see [RELEASE.md](../apple-watch/RELEASE.md). No deployment or app build remains pending.

# Navigation IDs — December 15, 2026, deployed

The owner authorized implementation, server deployment and app release.
Configuration adds navigation-only tile_id to approved raw devices. Existing
panel IDs remain unchanged; Bedroom fan receives bedroom_fan, and the local
Podcast screen uses podcast. SetPanel resolves these IDs alongside approved
panels while retaining its one silent phone push and no selection persistence,
queue, retry or physical command/wake. Colliding device aliases use deterministic
entity-derived IDs; existing panel IDs win. Device command bindings are unchanged.
All 522 source Python regressions pass; 514 exact-image Python checks pass under
192 MiB/no-swap/PIDs64, with the eight PHP fixtures passing separately under the
supported development runtime. All 26 server modules compile. Source f4a9acf
runs as beankit:vm-f4a9acf, started 2026-12-15T16:31:47.971349271Z;
infrastructure pin 99d9007. Manifest
de3186d162808b427b3de30238e9c6fe88fc0961a066e1e429804e1281c7095d,
config 22543b127f71c941070c30323c2b9dcee998ecee5324996871d809629a34a819,
export SHA256 ae8d762134c3f646b7fa5ee419dec8e157420ec01075622ccd85464b9783bc84.
Python 3.13.18 and all 33 package versions are unchanged. All 32 source files
match; HTTPS healthy, HA connected, zero restarts/OOM. Resources/mounts/networks
and all 14 unrelated container identities are preserved. Invalid SetPanel POST
400/GET405 checks sent no notification or physical command.

Superseded VPS image vm-93836fb and atomic Compose candidate are absent. VM
build/ui-release, its 6 GiB backing, both namespace mounts, loop/block node,
context/export/test dependencies/checks/builder state, source test scratch and
local validation image are removed. Shared builder restored/stopped; VM138 GiB/
VPS33 GiB free. No disposable deployment artifact remains. Follow-up health/restart/OOM checks
pass. Coordinated phone/watch 0.22.0 (64), signed source937b854/tagv0.22.0-build64,
is released in existing Internal TestFlight; Apple independently reports VALID
and IN_BETA_TESTING with unchanged one-tester audience. Release49627397222
attempt2 and Core49624624292 succeed. Native203/65 and all five UI flows across
equivalent product sources are verified; see apple-watch/RELEASE.md for exact
test scope. Final GitHub processing/UI artifacts and local scratch are removed.
No deployment or app build remains pending; installed-device rendering/receipt
is unverified.

# Simple scheduled charging — deployed and released 0.21.0 (63)

Finished and verified December 10, 2026. Server source `93836fb` runs as
`beankit:vm-93836fb`, manifest
`85f9d2551af119b0eb2151cd575142821dd95e91abe1048b265661e49c006302`,
config `e30bcde6b42cf71659a283ffebad676deb19323990056e40e76b7012af307751`.
Started at 22:13:08 UTC; infrastructure pin `8b4241e`. Export SHA256
`d45696622b0cd6170a34ced4261f50d0c075699e9506f9ace448853f5bddf88b`.
All 519 source tests and 510 offline exact-image tests pass; 26 modules compile.
Python 3.13.18 and all 33 installed packages are preserved, under the existing
192 MiB/no-swap/PIDs64 limits. All 32 installed server files match source.
Healthy, zero restarts/OOM; public HTTPS, authenticated visible snapshot/events,
HA/Tessie reads pass. All 15 unrelated container IDs, resources, mounts, networks
and private configuration are unchanged. No synthetic vehicle command, wake or
notification was used for validation. Read-only charging projection: 48 A,
39°F forecast minimum, 100% limit, scheduled 2026-12-11T00:35:00Z.

Provider responses accumulate complete network chunks with the existing 1 MiB
size cap. Both charge limits and work charging-current settings may retry after
earlier failed/cancelled jobs; no permanent duplicate-setting suppression.

Superseded VPS images and atomic Compose staging are removed. VM private 6 GiB
build filesystem, both namespace mounts, loop/block node, contexts, image exports,
test dependencies/scratch and local verification images are removed. Shared
builder restored/stopped. All twelve task test roots are absent; VM has 136 GiB
free and 3362 MiB available RAM. No disposable task artifacts retained.

Phone/watch 0.21.0 (63), signed source `c10084c`, is released in Internal TestFlight.
Release [48655694713](https://github.com/agawlbb/BeanKit/actions/runs/48655694713)
and native validation 48655695998 passed on standard xcode-27: 196 BeanKit tests,
65 AlarmCore tests, all SDK typechecks, archive/export, signatures, APNs/App
Groups and upload. Apple independently reports VALID and IN_BETA_TESTING;
existing Internal group and its one-tester audience are unchanged.
Tag `v0.21.0-build63` points to the signed source. Processing artifact removed;
release artifacts are zero. No local IPA/archive downloaded; permanent signing
credentials preserved. Installed-device rendering/physical receipt is unverified.
The final server-only follow-ups require no additional app build.

The owner authorized implementation, server deployment and app release. At the
computed time the rule sends the charge limit directly through the provider.
Home requires neither location nor plug data; work requires last known Work
Parking location without an age cutoff and waits for arrival until current trip
end. Missing/partial/ambiguous current weather, forecast coverage or available amps
chooses the highest configured limit and longest configured time (100%/11 hours
by default). Complete data uses the configured thresholds and timing normally.

Existing failed/cancelled/skipped jobs do not bar another limit-setting attempt.
The persisted one-shot schedule prevents an idle command loop; a failed delivery
releases that schedule for another bounded attempt. Unrelated settings revisions,
fresh vehicle observations and charge/cable reports are not dispatch prerequisites.
The due job can use one bounded shared wake. Provider retries are desired-state
settings; command failure alerts are separate from physical charging completion.
No explicit start-charging command is added. Once a conservative plan has started,
recovering data cannot reduce its limit or delay its start. Relevant user settings
edits can replace it. Prior read-only verification records can still drain; new
limit jobs do not create mandatory ten-minute verification jobs.

The phone displays the actual scheduled limit/time, and Charging starts uses the
weekday, mobile-device time zone, locale/hour-cycle preference and zone label at
that date, including daylight saving. Completion estimates retain car time-zone
behavior. Tests cover fallback, repeated settings, missing/stale telemetry, work
arrival, current-trip timing, provider recovery, restart/feed outage, revocation
and scheduling beyond the separate 24-hour work-current monitoring window.

Server deployment and phone/watch 0.21.0 (63) release are finished and verified.

# Forecast and charging-start correction — included in 0.21.0

NWS hourly forecasts use `generatedAt` before the older forecast `updateTime` for
their existing two-hour freshness check. The cache and temperature calculation
share period validation; empty, invalid, stale or failed refreshes preserve the
previous usable forecast without renewing its source age. Partial refreshes keep
each retained period's own age. The lowest current/forecast temperature across
the whole charging window drives both the displayed temperature and rule limit.

The phone always shows `Charging starts` with the saved scheduled date/time when
available, including past times and away/unknown locations; actual charging status
is independent of that row. Charging settings use `Start charging` wording.
These forecast/start-time corrections are included in the server/app delivery
above. Existing API fields, weather intervals and last-known vehicle reads remain.

Source `7aa0d27` passes 73 targeted Python charging/provider, scheduling and rule
checks and compilation of all 26 server modules. Native validation `48645495802`
passes 193 BeanKit/65 AlarmCore Swift tests and all phone/watch/extension/
complication SDK typechecks on standard `xcode-27`. No simulator/app build or
release was run. Task test scratch is removed; no workflow artifact is retained.
Installed-device rendering remains unverified.

# Charging status corrections — deployed December 10, 2026

Source `2bcd7c7` is deployed as `beankit:vm-2bcd7c7`, manifest
`9b7676ee5ad0a3767b8e1f2e3805f34cd699eb83f0f0c87aee294dcbb6fb8902`,
started at 19:57:43 UTC. All 33 package versions and Python 3.13.18 are preserved.
487 full source checks and 478 offline exact-image server/legacy checks passed;
all 26 server modules compile under the existing 192 MiB/no-swap/PIDs64 limits.
All 32 installed server files match the release source. Only BeanKit changed;
15 unrelated container IDs, resource limits, pairing and private config are intact.
Public HTTPS, authenticated visible snapshot and scoped WebSocket subscription
passed; HA/Tessie connected, healthy, zero restarts/OOM. A separate read-only
deployed charging projection found plug/location data, 48 A capacity and a 100%
planned limit. No vehicle command, wake or synthetic notification was sent for
validation.
Infrastructure image pin: `4e645f6`. The superseded VPS image and atomic Compose
staging are removed. The VM 6 GiB task filesystem, both mounts, loop/block node,
context/export/test scratch/dependencies/builder cache and local verification
image are removed; shared builder restored and stopped. VM disk has 137 GiB free.

Available current uses positive reported pilot/request maxima, keeping the lower
when both are positive. A stopped charger's zero pilot no longer overrides a
positive available maximum; missing/zero capacity stays unknown. Live status and
sleeping rule preparation share this calculation. The charging-preparation status
uses last known location, plug, capacity and charging observations without an age
cutoff, including when the car sleeps. Its existing updated-age label uses the
oldest displayed observation (including GPS age); completion estimates retain the
original charge observation time. Missing/invalid observations remain unavailable.
Command and rule evidence keeps its existing two-minute freshness requirement;
status reads never authorize wakes or commands. Weather freshness is unchanged.

NWS observations refresh every ten minutes and hourly forecasts every thirty
minutes throughout the charging-status window, including the 24 hours before
departure and one hour after actual trip completion. One-shot deadlines open/close
the window; there is no idle weather scan or phone polling. Existing active
preparation weather checks continue. The phone displays the projected charge limit.
Server deployment and the authorized 0.20.1 (62) app release are finished and
verified. TestFlight workflow `48633399043` passed from the same source; Apple
build `32cd7498-7a26-4d93-9d8f-f217b608ca6c` is VALID, unexpired and
IN_BETA_TESTING in the existing Internal group. See apple-watch/RELEASE.md.
No deployment/app build or disposable task artifact remains pending.

Last-known display correction: 66 targeted charging/provider, event-driven and
rule regressions pass, plus compilation of all 26 server modules. Tests cover
day-old telemetry, week-old GPS, unplugged/missing/future observations, HA source
ages, unchanged stale-command rejection and observation-anchored completion.
This follow-up changes server source only; the earlier planned-limit phone update
is included in the authorized app release above. These source checks used no
physical commands; deployment evidence is recorded above.

# SetPanel webhook — deployed, phone/watch 0.20.0 (61) released

Server source `66cf5a8` is deployed as `beankit:vm-66cf5a8`, manifest
`b8d4b6224aaa524d2a988c5eb5eb07a1977a88ee51227d80ed9961801c1ea67f`,
started December 8 at 15:56:16 UTC. All 33 installed Python package versions,
Python 3.13.18, the existing resource policy, private configuration and pairing
are preserved. The exact offline image passed 469 Python server/legacy checks
and compilation of all 26 modules under 192 MiB/no swap/PIDs64/shares1024.
Eight PHP relay fixtures passed separately with development PHP 8.4.27; PHP is
intentionally absent from the production image.

Live public HTTPS, authenticated snapshot/visible reads and WebSocket subscription
passed. The webhook returns 400 for an invalid panel and 405 for GET. HA and Tessie
are connected; healthy, zero restarts/OOM. All 15 other container IDs (including
stopped containers) are unchanged. All 32 server files match the prepared source.
No valid selection, synthetic alert or physical command was sent for verification.
Infrastructure `c449740` changes only the image pin. Superseded image `vm-fa5d878`
and atomic Compose staging are removed. Phone/watch 0.20.0 (61) is verified
available in the existing Internal TestFlight group. Release48103371908 attempt2
passed on standard `xcode-27`; Apple build `2fc82da1-c6b8-4c48-8f07-870b9e266247`
is VALID, unexpired and IN_BETA_TESTING, with the one-tester audience unchanged.
This app-only retry did not redeploy the server. See
[the release record](../apple-watch/RELEASE.md).

The exact VM task workspace/backing/block node, both mounts, loop device,
image export/context/test dependencies/builder scratch and local verification
image are removed. Shared builder state is restored and the worker is stopped;
no VPS archive or private-state export was created. VM disk has 91 GiB free.

`POST /v1/webhooks/SetPanel?<panel_id>` forwards any panel approved for the
existing `rules.watch_id`, even when scheduled rules are disabled. Use the exact
ID shown beneath a panel name in the phone's Watch Tiles **Edit** mode, without
`panel.`. The URL is public and requires no body or credentials.

```yaml
rest_command:
  beankit_set_panel:
    url: "https://YOUR_BEANKIT_HOST/v1/webhooks/SetPanel?{{ panel_id }}"
    method: POST
```

An automation calls `rest_command.beankit_set_panel` with `panel_id` as its action
data. Missing/malformed/unapproved IDs return 400. A successful single APNs send
returns 204; missing routing/phone registration or failed/unknown APNs delivery
returns 503, with no retry. APNs acceptance is not phone/watch receipt.

The notification contains the panel itself, its existing update ID and send time.
The phone stores it locally and forwards it through WatchConnectivity; the server
does not store desired selection or create a delivery/rule job. If the phone misses
the notification entirely, that selection is lost. There is no new polling,
scheduled refresh, queue, expiry mechanism or settings screen. The transport's
existing APNs expiration/collapse behavior remains.

On visible opening the watch asks the reachable phone once for its saved panel,
without a server fetch in that request. It waits at most 500 ms (immediate fallback
on known failure). A late/new selection changes an automatically opened screen
until manual navigation; afterward it changes only the future default. Later manual
navigation wins and repeat transfers of the same notification do not reapply it.
Initial podcast priority, explicit Alarms, Stop Exercise and command/audio delivery
remain. Receipt and the local phone lookup never authorize vehicle commands/wakes;
normal visible-entry rules remain separate. Existing configuration synchronization
and the retired `/v1/services/selection` endpoint are unchanged.

Source verification and pending paired-device checks are recorded in
[the app release record](../apple-watch/RELEASE.md). No production webhook, HA
automation or app build was installed by the earlier implementation task. The
subsequently requested server deployment is recorded above.

# Event-driven scheduling and charging preparation — 0.19.0 (60)

WebSocket security correction (December 8): require websockets 17.4 or newer
within the tested 17.x series. Its receive path limits excessive fragmentation.
The launcher explicitly selects Uvicorn's `websockets` transport: Uvicorn 0.55's
automatic Sans-I/O path assembles its own frames and bypasses this receive limit.
The selected transport currently uses the library's patched legacy receiver;
the real-socket security regression must pass before any future backend change.
Normal fragmented messages remain supported; messages exceeding 4,096 fragments
are rejected without disrupting later legitimate connections. The transport's
existing byte, queue and keepalive bounds remain in place. See the
[17.4 security fix](https://websockets.readthedocs.io/en/stable/project/changelog.html).

Correction deployed and verified from source `fa5d878` as `beankit:vm-fa5d878`,
manifest `614f6682bd2e0b278293bf4fc1f4ade63a8699051c486ae9c78f0ef1fda43d3c`.
The image uses Python 3.13.18, websockets 17.4 and Uvicorn 0.55.0; every other
installed package version is preserved. 457 full source tests, Python compilation
and 448 exact-image server/legacy tests passed under the production memory/PID
limits. The regression reproduces excessive-fragment acceptance with the previous
transport and verifies rejection plus subsequent legitimate connections with the
fix. Live authenticated public WebSocket, HTTPS snapshot and bounded visible
reads passed; HA connected and Tessie observations verified. Healthy, zero restarts,
unchanged resource limits and fourteen unrelated container IDs. No physical command
or synthetic alert was sent. App 0.19.0 (60) remains the released version; this
server correction requires no app build. Task build/export/test/cache files,
bounded backing filesystem, local verification image and superseded VPS image
were removed; the shared builder is restored and stopped. No VPS archive or
private-state export was created; atomic Compose staging is absent.

The original event-driven deployment was verified from source `b4cdb3b` as
`beankit:vm-b4cdb3b`, manifest
`c28ff4648c4e7ae33af0059fe04fbcf12d8787f57638fa8821d543cd7776872b`.
454 full source regressions, targeted limit/current supersession cases, 446 final
exact-image server/legacy tests and Python compilation passed. The image
preserves the 31 installed runtime versions and adds websockets 16.1.1. Live
authenticated HTTPS/WebSocket and bounded visible-state reads passed; HA connected,
Tessie observations verified, healthy/zero restarts, unchanged 192 MiB/no swap/
PIDs64/shares1024. All fourteen unrelated container IDs are unchanged. No physical
command or synthetic alert was sent for verification. VM scratch/backing/export/
test dependencies, local image and superseded VPS image were removed; shared
builder state was restored/stopped. App 0.19.0 (60) is verified available in the
existing Internal TestFlight group; see [the release record](../apple-watch/RELEASE.md).
Final concurrency coverage prevents old limit/current targets dispatching after
a newer target while waiting for the dispatch lock, rechecks fresh minimums and
deadlines at dispatch, and suppresses superseded ten-minute verification alerts.

Rules wait for relevant HA/FlightSync/configuration events or the
next actual deadline. Notification delivery waits for durable enqueue,
registration changes, retry, expiry or retention deadlines. There is no general
30-second provider loop or passive minute-by-minute Tessie polling.

At home and Work Parking, due preparation sets the configured charge limit when
the car is in the required location, regardless of cable/power reporting. A wrong
location sends one BeanKit alert and stops preparation for that trip. Temporary
eligibility/setting failures retry within the original three-minute deadline and
alert if unresolved. A durable, read-only check ten minutes after limit dispatch
verifies the configured limit, with up to three minutes for temporary read failures.
Incorrect/unverifiable limits alert; verification never wakes or resends commands.
Home preserves an already-higher limit. Neither rule explicitly starts charging.
Missing work capacity uses the earlier configured preparation boundary and does
not prevent setting the limit; current is adjusted only with known positive capacity.

Work-capacity monitoring checks every five minutes during the final 24 hours
before trip end while at work and plugged in. Confirmed departure/disconnection
stops monitoring for that window; later arrival/reconnection is not scanned.
Weather reads retain their existing 10/30-minute observation/forecast intervals
only while an eligible preparation window needs them. Command, due-rule and
visible reads retain target scoping, source freshness and bounded wake ownership.

The phone loads values on screen entry and uses authenticated `/v1/events`
WebSocket invalidations while foregrounded. Owner credentials use the Authorization
header; companions send an encrypted `events_subscribe` first packet with the
existing nonce rules. Subscriptions are bounded, scoped and revoked immediately
on credential replacement/unlink. Events contain topic names, not private state.
Visible reads use `visible: true` on the existing read APIs and never authorize wakes.
Events received during refresh remain pending; reconnect always reconciles.

The 15-second phone loop, 30-second Car Automations loop and recurring iOS
background task are removed. Limited failed-read recovery and real connectivity
restoration may retry; leaving cancels screen work. Background messages store their
payload directly. Flight/configuration APNs hints fetch only their changed family;
durable accumulated `versions` are cleared by scoped encrypted `refresh_ack` only
after successful application. Ordinary status changes do not wake the background
phone to fetch data. Older clients retain legacy hint/read compatibility. Alarms,
command outcomes and local watch navigation remain separate.

---

# BeanKit server

## Direct providers and editable car automations — deployed December 4, 2026

BeanKit `e23b3d6` and FlightSync `1dd97d7` are deployed. Car Automations is an
owner-authenticated phone page with revisioned
charging settings and read-only trip/charging status. `POST /v1/owner/car_automations`
reads settings, `car_automations_update` accepts `revision` and `settings`, and
`car_automations_status` reads the saved-rule projection. Settings edits and status
reads never wake or command a vehicle. Charging still adjusts limits/current;
it does not explicitly start charging. Forecast minima span preparation through
trip start/end; exactly the low-amp threshold uses the longer window.

Merge the optional blocks in `providers.example.json` into private runtime config
only during an authorized deployment. Its VIN and coordinates are synthetic.
Copy exact existing approved entity IDs into each vehicle's role bindings, add
both cars, and import the actual Home/Work Parking coordinates/radii once through
HA's supported API. Bind every vehicle role (including rule location, cable,
limit/current and Sentry) to its correct VIN; Garage and house scripts stay on HA.
Mixed-provider vehicle panels are rejected. No HA entity is renamed or removed.
The owner supplied the Tessie key in the VPS exchange folder; leave that original
untouched and install a private service-readable token file only at deployment.
Never print the key, embed it in source/images, or put it in URL query parameters.

HA connectivity no longer gates Tessie controls, snapshots or the owner catalog.
Existing app IDs/wire formats remain. Source timestamps determine freshness;
cached downloads cannot renew old evidence. Tessie REST reads use `use_cache=true`.
Desired-state retries remain BeanKit-owned; Tessie command attempts are one.
Trunk direction is guarded by fresh state and ambiguous one-shots never replay.
Wake dispatch boundaries are durable and shared per VIN across rule/entry/command
callers. A rule can request one wake only after its durable action becomes due;
cached parked/plugged state may authorize that wake, but setting dispatch requires
fresh location/cable/target evidence. No-op rules do not wake. Entry delay is
1.5 seconds on launch, swipes and returning from Settings. User commands bypass it.

Deploy only after prior accepted operations/rule jobs settle; older accepted HA
work must not move to Tessie. The updated FlightSync feed adds duty, current trip
end and actual completed-trip context without changing existing watch fields.
Completion status lasts one hour from source actual IN, not delivery/restart time.
NWS observations/forecasts and zone time zones are private server configuration.
Phone scheduled times use device time; estimated completion uses the car time zone
and its observation timestamp plus reported remaining duration. Unknown evidence
is neutral rather than green/red. No HA cleanup is part of this migration.

The owner authorized deployment and release. Server/feed rollout passed live
checks; the coordinated phone/watch release is recorded in
[RELEASE.md](../apple-watch/RELEASE.md). Automated checks do not establish
installed-device rendering, APNs receipt or physical vehicle effects.

Local source verification: 432 full-suite Python regressions pass, including direct-provider
HA-outage delivery, duplicate acceptance, ambiguous horn recovery, wake persistence,
status boundaries/ETA and settings revision/validation checks. Python compilation
passes without generated caches. FlightSync publisher/shared progress: 66 pass.
Its optional MariaDB check stopped at the existing-table preservation guard; the
occupied test table was left untouched. Exact source `5aff34f` passed Apple core,
AlarmCore and phone/watch/both-complication SDK verification in
[run 47441883353](https://github.com/agawlbb/BeanKit/actions/runs/47441883353)
on standard `xcode-27` (182 BeanKit tests and 65 AlarmCore tests). A backend-only
cancellation follow-up also passes all 36 affected provider/rule regressions and
compilation: an undispatched wake can recover after either durable-save boundary,
while ambiguous dispatched wakes remain unreplayed. Apple source is unchanged.
The exact deployed images passed 425 BeanKit/legacy regressions and 66 FlightSync
regressions (one optional database check skipped), offline at production limits.
BeanKit started at 23:18:35 UTC, FlightSync at 23:19:14 UTC. HTTPS health, HA/Tessie
connections, both NWS observations/hourly forecasts, authenticated passive car reads
and fresh additive FlightSync data passed. Thirteen other container IDs are unchanged.
Existing configuration, pairing and state are preserved; 24 verified vehicle bindings,
two private zones and a read-only Tessie token mount were added. Original exchange
key remains untouched. Memory/no-swap/PIDs remain 192 MiB/64 and 256 MiB/128,
with no restarts or OOM. No entry/physical command or synthetic notification was
submitted for validation. Task image exports, builder/test scratch, VPS staging
and unreferenced superseded images were removed; no task artifact retained.

BeanKit manifest `sha256:649fe181db086ec8cc34540ec72b358580b8e45813da5ecdf569946744d6b0c5`;
FlightSync manifest `sha256:2c30ad93ecadc2a174adf1d00beca14c9250bb4bb1ce49a199c50a1f9b0d53fd`.
Production Compose is pinned in `vps_admin` infrastructure commit `1a18748`.

## Message notification actions — December 4, 2026

Deployed server source `ba56e3c` adds the `BEANKIT_MESSAGE` notification category
to message alerts and `mutable-content: 1` only for phone destinations. The phone's
notification service extension owns unread badge calculation; the server never
guesses a badge count from APNs attempts. Command outcomes and snapshot pushes
retain their existing destinations and payloads. Older apps remain compatible;
the phone/watch update is required for Mark Read and the new navigation/badges.

Image `beankit:vm-ba56e3c`, manifest
`87bb6eb7c07831be0292940d0826f27719f9949538faee463d99b101623de756`,
was deployed at `2026-12-04T01:29:17Z` with unchanged192MiB/no swap/PIDs64.
Only BeanKit changed; HTTPS health and HA connectivity passed with zero restarts
or OOM. No active watch commands/pending notifications existed before deployment.
405 Python regressions passed in the exact network-isolated image at production
limits; the separate PHP relay tests passed in development. No physical commands
or synthetic notifications were sent to production. See the app release record
for the coordinated delivery and remaining device checks.

## Watch-owned tile navigation — December 2, 2026

The watch restores its own last selected tile across server configuration edits.
Playing podcasts take priority only on visible app opening; swipes remain local.
Stop Exercise immediately selects approved Driving Blue on the watch while its
existing durable command continues independently. No server rule, command outcome,
owner setting or service API can choose the opening tile. Charging, trip-end
climate/Sentry and notifications retain their existing rules and limits.

Owner configuration omits `active`; legacy `active` input is ignored. The watch
wire configuration retains neutral `entity: ""` for decoding compatibility and
never uses stored selection fields. Update both apps to 0.15.1 (54) for local
navigation; no new pairing or media reset is required. Historical records below
describe earlier selection behavior. FlightSync trip-status handling is unchanged.

Finished and verified: sourcebd099b3 deployed as beankit:vm-bd099b3, healthy/HA
connected, unchanged192MiB/no swap/PIDs64.399 local and390 prepared-runtime server/
legacy regressions passed, plus compilation/diff checks. Live HTTPS health,
neutral configuration and selection API410 verified without physical commands or
synthetic notifications. Apps0.15.1(54) are VALID and in existing Internal TestFlight;
170 Swift tests/both SDK typechecks and signed release verification passed. Exact
source, Apple identity and workflow evidence are in [the release record](../apple-watch/RELEASE.md).
VM staging/exports/test cache and superseded VPS image removed; no server archive
was retained on the VPS. No deployment or app build remains pending.


The phone and watch connect to BeanKit over HTTPS. BeanKit maintains a native HA
WebSocket connection, owns accepted commands, and sends notifications directly to
Apple. FlightSync publishes data to BeanKit; neither app connects to FlightSync.
There is no custom HA integration in the deployable source tree.

## Fixed rules and direct FlightSync — deployed December 2, 2026

Current server image is `beankit:vm-1feaeda`, with FlightSync `d098f2c` publishing
flight data, trip status and messages directly to BeanKit. The simple additive
flight payload fields are `trip_status` (`on_trip`, `next_trip_start`,
`next_trip_end`) and `trip_status_event` (a durable status-change event). Unknown
or stale data does not authorize new trip actions. Accepted jobs pause through
temporary observation gaps within their original deadline; changed context or
revocation cancels them. Home charging minimum dispatch is independent of optional
forecast waits. Existing phone/watch command and
flight endpoints remain compatible with released app 0.14.2 (51).

Owner-approved rules live in `server/beankit/rules.py`. Enable only after the old
HA automations are stopped, using private configuration `rules.enabled` and
`rules.watch_id`. The recipient must already be enrolled with approved tiles.
Rules use HA's existing WebSocket observations, local New York time, and the
FlightSync feed. There are no passive wake calls. Selection changes persist and
notify through the existing configuration path; unchanged observations do not
continually override a manual selection. Initial HA synchronization/reconnect is
not treated as a new gear/arrival event. Exercise priority is 06:00–09:00 at the
two existing venues; Drive selection needs Drive plus 50 GPS feet. Work slow
charging is now 11 hours before trip end; fast charging remains five hours.

Physical settings are absolute desired states, persisted before dispatch with a
180-second deadline and 15-second read-only evidence grace. Confirmation after
dispatch requires fresh HA evidence; unknown outcomes are not success. Recipient
revocation, changed trip context, location/cable guards and expiry prevent stale
work. Current/limit increases at home never lower a higher setting; work limits
retain the explicit temperature target. Optional Gainesville forecast failure
cannot prevent the 95% minimum. The rules SQLite store bounds retained jobs and
survives restart; internal phone notifications use BeanKit's existing durable
APNs path and remain distinct from user-command watch outcomes.

All 11 replaced HA automations and the FlightSync config entry were removed via
supported APIs, after HA backup `bc74207a` completed locally and in Cloud. The
Home dashboard Joe's Status card was removed. Reference checks found zero remaining
FlightSync entities/config consumers/dashboard references. HA reported no restart
required, and no HA restart was performed. Private installed source/history,
permanent credentials and unrelated automations remain intact.

The new phone Settings → Rules screen reads authenticated `/v1/owner/rules` and
explains every fixed rule in simple language, including conditions and timings.
It has no editing or manual-run controls. The flight-information panel is labeled
On a Trip; internal `on_duty` IDs remain for installed-app compatibility. App
0.15.0 (52) is verified VALID and IN_BETA_TESTING in the existing Internal group,
with automatic notification enabled and unchanged audience. Signed source 40ebd7c,
tag v0.15.0-build 52; release run 46784741114 and core run 46784739024 succeeded.
The current watch can keep using fan control without installing that update.

Validation: 397 source Python tests passed, then the expanded 18 rule cases;
392 tests passed in the exact server image under 192 MiB/no swap/PIDs 64/tmp 16 MiB,
and66 FlightSync tests passed in its exact image with isolated VM MariaDB.
FlightSync's 52 progress scenarios also verify trip-feed agreement with canonical
progress and existing timing projections. No physical command or synthetic push
was sent as a validation action. Real notification receipt/physical outcomes
remain device checks. Existing Tier4 limits and other service budgets are unchanged.

## VPS rollout — December 1, 2026

The server is deployed at `https://beankit.coffeybean.com` as container `BeanKit`,
using application source `c5739dd` and image `beankit:vm-c5739dd` (manifest
`sha256:e7de350d52e7a468eae2d35389a24403a4b83464ff1f0acdcd296c2d5559f073`).
This initial image was superseded by the phone-led provisioning deployment below.
HTTPS/process health and unauthenticated API rejection are verified. The APNs key
is held privately on the server and validates, but no notification was sent.

Tier 4 uses 1024 CPU shares in `system.slice`, without quota/affinity restrictions.
The provisional 192 MiB/no-swap limit comes from a 113.6 MiB observed VM maximum,
with at least 50% headroom rounded up to 64 MiB. The same synthetic workload passed
again under 192 MiB: 32 watches, 1,024 HA entities, 128 concurrent commands, flight/
message data, encrypted reads, events and reconnects. PIDs are bounded to 64 and
temporary storage to 16 MiB. This is not a finalized Tier 4 allowance.

Canonical production Compose, routing, monitoring and measured evidence live in
`agawlbb/vps_admin`: `infrastructure/apps/beankit/compose.yaml` and `RUNBOOK.md`.
The source Compose example is resource-aligned; production uses the existing proxy
network and does not publish an application port. The collector identifies BeanKit
as Tier 4, and all 35 prior study segments were preserved with a new arrival phase.

**HA activated at 22:10:09 UTC:** the owner supplied the dedicated token through
the private exchange after the connected tool refused credential creation. It is
installed in `/etc/beankit/ha-token` (root:10001, mode 0640), expires November 28,
2036, and authenticated native WebSocket/state synchronization succeeded. Only
BeanKit restarted; health reports `ha_connected: true`. A new HA-activation study
boundary preserves all earlier measurements. APNs signing is enabled; no live
notification or physical command was sent. Existing HA/FlightSync senders and
other workload budgets remain unchanged. Version 0.14.2 (51) is released to the
existing Internal TestFlight group, with all 167 Swift tests and signing checks passing.
The owner phone setup is complete. The phone-led watch provisioning update is
deployed from `5dc8521` as `beankit:vm-5dc8521`, with HA connected and the same
Tier 4 limits. The signed 0.14.2 (51) app release is verified. Updating/opening
both apps transfers the existing phone server setup to its OS-connected watch;
watch URL entry, code comparison and forgetting downloaded music are unnecessary.
Enrollment was subsequently fixed in server image `beankit:vm-8ab2bd2`: imported
typed legacy references no longer require every HA entity to exist at pairing
time. Missing targets remain unavailable; new configuration edits and command
permission/readiness/evidence checks are unchanged. All 383 Python tests passed,
plus the expanded phone-snapshot regression. The owner confirmed the error cleared;
authenticated reads and both phone/watch notification registrations are verified.
FlightSync and HA cutover completed after the approved HA restart. FlightSync
`244ef4a` now publishes through BeanKit with a durable MariaDB outbox; live
acknowledgment and fresh available data were verified. Three existing HA
notification/selection automations use native REST commands with a private scoped
credential; triggers and conditions are preserved. The former integration is
disabled and not loaded, with no pending old operations. Its private recovery
data and signing-key copy are preserved. App 0.14.2 (51) remains current; no
additional app build is needed. No physical action or synthetic notification
was used for validation. Temporary deployment artifacts were removed.

## Runtime

Run one Python 3.13 process with `server/requirements.txt`, or use the supplied
Dockerfile and resource-limited Compose definition. Image building, deployment,
and app releases require separate authorization. The Dockerfile copies only
`server/`; historical integration fixtures are never shipped.

The service entrypoint is
`uvicorn server.beankit.app:configured_app --factory --port 3000 --no-access-log`.
Set `BEANKIT_CONFIG_FILE` to a private JSON configuration. Terminate public HTTPS
at the existing reverse proxy; forward only the BeanKit API. HA can remain on a
private network. Configure a HA access token authorized for the required entities
and service calls. The applications never receive this token.

Use `python -m server.beankit.provision --private-dir /private init
--public-url https://beankit.example.com --ha-url http://homeassistant:8123`
to prepare configuration offline. It writes a single-use phone setup credential
to `/private/owner-setup` without printing it. Put the HA token in the configured
private `ha-token` file. Match paths to the runtime/container mount; the Compose
example mounts `/etc/beankit` as `/private`. Files must be readable/writable by
UID 10001 and inaccessible to unrelated users. Use `config.example.json` as the
configuration reference, not as a populated credential file.

The Apple key is `/private/fancontrol-apns.p8`. Set APNs `enabled`, `team_id`, and
`key_id` in private configuration. The existing phone/watch topics are unchanged.
Keep the key, SQLite database/WAL files, HA token, and service tokens outside Git,
images, source archives, and diagnostics. The process locks its database to prevent
multiple workers from dispatching the same operation. Do not run multiple replicas.

The owner phone enters the BeanKit HTTPS URL and setup credential, then uses
Keychain-held owner credentials. For recovery after a lost setup response or phone
replacement, stop BeanKit and use an explicitly authorized owner credential reset;
do not erase the device/operation database or reuse old device credentials.

## App and owner API

All endpoints are under `/v1`; all POST requests use JSON and bounded bodies.
Responses are never cached. `GET /health` reports process/HA connectivity only.

| Endpoint | Authentication / purpose |
| --- | --- |
| `/owner/setup` | Single-use setup credential; issues the owner phone credential |
| `/pair/create`, `/pair/poll`, `/pair/acknowledge` | Existing RSA pairing envelope and temporary polling token; Apple watches only |
| `/owner/pair_lookup`, `/owner/pair_approve` | Owner Bearer credential; compare the fingerprint shown on the watch |
| `/owner/pair_phone` | Owner phone approves its OS-paired watch's code/fingerprint; validates/imports existing configuration and returns only its watch ID |
| `/owner/watches`, `/owner/catalog`, `/owner/configuration`, `/owner/configure` | Owner administration, entity discovery, and revision-checked panel configuration |
| `/owner/link`, `/owner/revoke` | Link the observation-only phone credential, or revoke the watch and companion |
| `/owner/operation_submit`, `/owner/operation_status`, `/owner/operation_cancel` | Owner-authenticated phone command access using the shared operation engine |
| `/watch/request` | Existing authenticated encrypted packets; configuration, observations, operations, push registration/receipts, flight snapshots |

Watch command requests retain their existing absolute command, UUID, original issue
time, and captured entity/panel roles. The background continuation uses the same
operation and a fresh nonce. BeanKit persists ownership before replying or
dispatching. Gray means handoff pending; teal means authenticated BeanKit ownership,
not physical completion. No extra watch command status UI is added.

BeanKit keeps the 180-second execution deadline and 15-second read-only grace.
Cancellation, supersession, approved roles, one-second fan debounce, and bounded
shared wakes survive recovery. One-shot dispatch boundaries are stored before HA
calls; ambiguous actions are never replayed. HA service acknowledgment is distinct
from a fresh matching observation. Scripts/scenes acknowledge dispatch only.
Terminal failures/unconfirmed outcomes use the dedicated watch APNs registration.
BeanKit never creates or dismisses Home Assistant persistent notifications;
Exercise outcomes use the same dedicated watch route as other commands.
Normal delays are silent, and failures are suppressed after cancellation/revocation
or a newer conflicting intent. Existing local watch handoff fallback remains.

HA reconnects resubscribe and refresh the state cache. During accepted work only,
coalesced read-only snapshots refresh HA report timestamps at most every five
seconds. Passive synchronization does not wake vehicles. The protocol uses HA's
[native WebSocket API](https://contributors.home-assistant.io/core/internals/websocket-api/)
and preserves [state report freshness](https://contributors.home-assistant.io/blog/2024/03/20/state_reported_timestamp/).

## Service API

### Trusted Docker messages

Other trusted containers on BeanKit's Docker network can send a message without
tokens, provisioning, or a device ID:

```sh
curl http://beankit:3001/message \
  -H 'Content-Type: application/json' \
  -d '{"message":"Backup finished successfully."}'
```

The default destination is the enrolled phone. Optional fields are `title`,
`destination` (`phone` or `watch`), `event_id` (reuse it when retrying the same
message), and `ttl_seconds` (default 300, maximum 43200). All enrolled recipients
receive the message, with shared phone companions deduplicated. No enrolled
recipient or a full queue returns 503; successful durable acceptance returns 202
with notification IDs. Delivery uses the existing APNs retry, expiry, restart
recovery, revocation and ambiguous-response handling described below.

Set `BEANKIT_INTERNAL_PORT=3001` once on BeanKit to enable this separate listener;
the example Compose already does. Keep that port Docker-only, on the network
shared by trusted services. Do not publish it to the host or proxy it publicly.
The public listener on port 3000 has no `/message` route. Existing authenticated
service endpoints remain compatible. Production needs the prepared server image
and this environment setting; no app update or per-sender credentials are needed.

### Authenticated publishing

Use `provision ... service NAME --watch-id ID --capability notifications` (repeat
flags as needed) to issue a private service token. Supported capabilities are
`notifications` and `data:flights`. Transfer the token only to the
corresponding service; restart BeanKit after private configuration changes.
Service keys never authorize physical commands or owner administration.

Publish with a Bearer service credential, `watch_id`, a producer-unique `event_id`,
and optional `ttl_seconds` (default 300, maximum 43200). The same event ID and exact
payload return its existing result; changed payloads return 409. Dedupe records
are bounded to 4096 and retained until 24 hours after expiry. A full queue returns
503 so producers retain their pending deliveries.

- `POST /v1/services/notifications`: `title`, `message`, and `destination` (`phone`
  by default, or `watch`). Durable queue acceptance returns 202 with an ID/status.
  Definitive transient APNs rejections retry before expiry; a lost APNs response
  remains unconfirmed and is not blindly replayed. APNs acceptance is not receipt.
- `POST /v1/services/data`: `type: "flights"`, `version: 1`, positive increasing
  `revision`, and `payload` using the existing FlightSync snapshot format. Data
  and its acceptance record commit together. Superseded revisions return 409.
  Stored snapshots are readable by both apps; expired data is marked unavailable.
  FlightSync push snapshots may include an absolute source_valid_until timestamp.
  The producer bounds the delivery TTL to the remaining source lease (at most
  twelve hours); compatible phone/watch clients honor this deadline while older
  snapshots retain their three-minute source-age check. This replaces a producer
  polling heartbeat; notifications and existing physical-command guards remain
  unchanged. The coordinated server/app rollout completed December7,2026 with
  phone/watch0.18.1(59); the backend independently bounds availability by the
  absolute source deadline, so delayed receipt cannot extend stale evidence.
- `POST /v1/services/selection` is retired and returns 410. Existing selection
  capabilities no longer authorize any action. Tile navigation belongs to the watch.

Notifications are hints; apps fetch current authenticated data on receipt/opening.
Existing flight/crew/gate views and phone messages remain; there is no generic data
viewer. Phone messages still expire locally after 12 hours and remain dismissible
offline. Delivery queues are operational state, not a new message-history API.

## Coordinated migration

The coordinated migration is deployed and verified as described above.
The following steps document the installation sequence for recovery.
The new service API and updated iPhone/watch apps must be installed together.
Existing Apple identifiers/topics remain. The phone supplies its configured HTTPS
address over WatchConnectivity and approves only its OS-paired watch's enrollment
request. The watch keeps the RSA private key and installs the encrypted credential;
no owner credential is sent to the watch or command key to the phone.

Existing watch ID, panels/roles, opening selection and phone preferences are
imported with server validation. Duplicate replies/new temporary pairing sessions
reuse durable enrollment and retain newer server edits. Revoked watches cannot
silently reenroll. Recent command execution/alert windows finish before changing
credentials; old intents are never replayed against the new server. Existing
verified music storage is retained through a scoped local alias, without erasing
downloads or resetting playback. Enrollment itself never wakes a vehicle. If a
device sleeps or connectivity fails, saved server context retries on activation
or the next phone/watch exchange. No extra URL entry or manual forget is needed.

1. Prepare BeanKit's private config, storage, TLS route, HA access, and APNs key.
   Do not change the running HA sender yet.
2. Deploy the prepared service and coordinated app release when authorized. Set
   up the owner phone and open the updated connected watch app. Enrollment and
   phone linking happen automatically, retaining its existing configuration.
   New installations configure panels in phone settings. On Duty uses BeanKit
   flight data and needs no HA flight sensors.
3. Configure FlightSync's `FLIGHTSYNC_BEANKIT_CONFIG_FILE` with BeanKit URL,
   private service `token_file`, and approved `watch_ids`. Its startup publisher
   seeds the current canonical snapshot and retries its durable MariaDB outbox. The old
   authenticated snapshot endpoint remains available for server-side inspection;
   direct phone registrations return 410 in BeanKit mode. Direct FlightSync APNs
   delivery is disabled in that mode.
4. Inventory existing `fan_control.send_notification`, `set_active_device`, and
   `set_active_panel` automation references. Replace them with authenticated HA
   REST commands to the corresponding BeanKit service endpoints. Keep service
   tokens in HA's private secrets configuration, never automation source examples.
5. Drain old accepted HA operations, disable old notification senders, switch the
   existing signing-key ownership to BeanKit, then unload/remove the HA integration.
   Keep unrelated integrations, pairings, private user data, and permanent key
   copies intact. Never send a physical command as a migration check without
   explicit authorization.

Historical integration and relay tests are preserved. The retired integration
exists only under `tests/fixtures/legacy_ha` for regression comparisons; it is not
an installable component of the new product. Prior released tags retain the old
deployable source.

Required installed-device checks: setup/pairing, panel editing, gray/teal behavior,
wrist-down/navigation, direct watch cellular commands, HA/server recovery, phone
and watch notification permissions/routing, flight refresh/offline restoration,
and user-authorized physical outcomes. Automated tests do not establish device
receipt or physical completion.

## Initial source verification — December 1, 2026

BeanKit source `4bda9de` is committed and pushed. The complete Python suite passed
376 tests before the final expiry/capacity corrections; the affected API/APNs
checks then passed 37 tests, followed by all 11 API tests after the capacity fix.
Python compilation and Git diff checks passed. All 163 Swift core tests and both
watch/iPhone SDK typechecks passed on standard `xcode-27` in
[the exact-source validation run](https://github.com/agawlbb/BeanKit/actions/runs/46723974816).
FlightSync source `b97ba2e` is committed and pushed; all 63 publisher, push and
progress tests passed, including three subtests, with Python compilation and diff
checks. Only synthetic targets/credentials and a local test WebSocket were used.

That source-only task produced no image, app archive, deployment, live notification,
or physical command. Test scratch and newly generated compiler caches were removed;
installed dependencies and permanent credentials were preserved. Deployment and
the coordinated app build/release remain pending explicit authorization.

### EmailWatch messaging release

EmailWatch / BeanKit notification deployment — December 2, 2026

Finished and verified: EmailWatch source 3a39018 deployed as emailwatch:vm-3a39018,
manifest sha256:bccb7a497bef7da98e9fc8f3f3eee8e94099f496bed782131794ad37b26a4ea3.
BeanKit source 42be797 deployed as beankit:vm-42be797, manifest
sha256:fa394bbc05158ddeb02e304b935a27169ce308b4f88fb8679b3af3b2fc9c1bae.
Infrastructure 3aae8e7/4239415 enables the Docker-only message listener and shared
internal beankit-messages network (only EmailWatch and BeanKit attached). UI env
file and all private state/settings preserved. Only these two services recreated;
BeanKit remains 192MiB/no swap/PIDs64. No HA restart or app build.
EmailWatch healthy, connected/fresh/zero failures; BeanKit healthy/HA connected;
GET on private message route returns 405 without sending a notification. HTTPS
EmailWatch page retains TLS/sign-in protection (302). Receipt UID107 is absent
from inbox and its $59.06 charge for December 2 remains saved/linked.
74 EmailWatch tests previously passed; 21 BeanKit server tests passed for this
release. Image stream SHA-256 and loaded manifest identities matched.
VM build/deploy-3a39018 and build/.deploy-3a39018.ext4 removed with image exports,
metadata and task-only builder cache; worker stopped, shared cache preserved.
VPS staging YAML files absent; no VPS image archive was created. Exact superseded
EmailWatch 3172673 and BeanKit b362207 image IDs removed after no-container checks.
VM 112GiB and VPS 29GiB free. No task artifact, deployment or app build pending.
Notification queue acceptance is not proof of phone receipt; no synthetic message
was sent during deployment. The earlier requested manual receipt alert is separate.

BeanKit notification deployment — December 2, 2026: finished and verified. Source a603979 deployed as beankit:vm-a603979, manifest deec17299f5427e3fc58c5da22b1f210a29e95cf60e95a7b13cf8c7f29f42339; infrastructure b15b96f. Only BeanKit restarted, healthy/HA connected/zero restarts; 192MiB/no swap/PIDs64 unchanged. No active commands before restart. HTTPS health and deployed absence of persistent_notification verified; watch alerts retained. All 409 source tests/compilation passed. No physical commands or synthetic notifications sent. VM build/deploy-a603979 and build/.deploy-a603979.ext4 removed with image export/context/task builder cache; worker stopped/shared cache preserved. No VPS archive or staging created; superseded 42be797 image removed after no-container check. VM112GiB/VPS29GiB free. No deployment/app build pending or task artifacts retained.


## FlightSync source freshness lease — deployed December 7, 2026

Owner-requested coordinated rollout finished and verified: backendc065b05 as
beankit:vm-c065b05, manifest001ff4cfeaec72322ca21ab6e4912db64deb128258d7c7999f6c47c73481792f,
config577a44a218bedaa17ada06c8f710d590d1cdb439e3988d1381ea7eda02d2743f,
archiveSHA256567e4813f8de909ffd70d791b56758a404652e1c871bd822d5c646a08bc5e532.
Started17:24:25.236506711UTC, healthy/zero restarts/OOM; existing192MiB/no swap/
PIDs64, shares1024, mounts/networks/pairing and all31 runtime dependency versions
preserved. Exact-image101 API/delivery/rule/operation regressions passed offline.
Source deadlines are validated and enforced independently of receipt TTL.
No schema migration, physical command or synthetic notification was submitted.

FlightSyncf2fc635 and app0.18.1(59) are deployed/released; live projections agree.
The existing HA outage preceded the rollout (ha_connected=false); Tessie remains
connected. No HA restart or restoration of the retired FlightSync consumer.
Thirteen other container IDs remain unchanged. Exact task staging/exports/cache,
local verification images, superseded VPS images and processing artifact were
removed, shared builder cache restored/stopped. No deployment/app build pending.
See ../apple-watch/RELEASE.md and FlightSync/docs/DEPLOYMENT.md for release/idle proof.

# BeanKit Alarms

BeanKit 0.16.0 requires iOS 26 and watchOS 26. Alarms is a fifth phone tab and a
watch-local tile after the configured tiles and Podcast. It works without BeanKit
server pairing or internet access. Arm remains a Watch action: keep the Watch app
active until Active appears. The phone must grant AlarmKit permission and be
available to acknowledge its native audible fallback before the pair is active.
Defaults remain five-minute phone offset and five-second Notification haptics.
Settings are editable only while the pair is inactive and cancellation is resolved.

The existing Active Panel complication retains its bundle/widget identity and
fancontrol://active URL. A separate Alarms complication supports circular,
rectangular, inline and corner faces. fancontrol://alarms opens the alarm home,
including when alarm settings were open. Only confirmed paired alarms show a wake
time. Cancellation, failures and runtime expiry never leave an armed time visible.
watchOS controls complication refresh timing.

## Ownership and recovery

AlarmCore preserves AlarmBeans' persisted prepare/confirm protocol, immutable
occurrences, settings epochs, cancellation tombstones and retry/reconciliation.
AlarmKit owns the phone fallback; the scheduled WatchKit smart-alarm extended
runtime session owns the repeating watch haptics. Neither depends on a server,
APNs, an on-screen tile, playback, or phone polling after scheduling. A watch
runtime failure preserves the native phone fallback.

PhoneModel and WatchCompanion remain the only WCSession delegates. AlarmConnectivity
adapts the alarm protocol without assigning another delegate. Alarm processing,
including awaited persistence/scheduling, participates in the watch background
drain. Application-context updates preserve the alarmBeans namespace while replacing
BeanKit's own contents; alarm settings preserve all BeanKit contents. Unlinking the
server preserves alarm context, durable transfers and the device-local App Group
state. The Alarms tile never becomes a server entity or HA command target.

The new group.dev.fancontrol.watch.alarms container is shared by the phone, watch
and alarm complication locally on each device. It does not import AlarmBeans'
sandbox or active AlarmKit registrations. Atomic files remain available after
first unlock. Missing entitlements, corrupt state and persistence errors prevent
a false successful arm. The old optional HA preset bridge is not included; there
are no alarm server endpoints or new deployable HA components.

## AlarmBeans retirement — December 3, 2026

The owner reports BeanKit works as well as AlarmBeans and explicitly approved
retirement despite the two dismissal problems below. Both old AlarmBeans alarms
were confirmed stopped on phone and watch. The remaining overnight/device checks
were waived for retirement; their unchecked entries below are not passing results.
Devices, OS versions and measured timings were not supplied.

The requested permanent archive is:
`/mnt/share/fileBeans/Retired projects/AlarmBeans-retirement-20261203T231448Z.tar.gz`

SHA-256: `9c57fdc82d803a8b5216c4061c61470ab4c1e51d6b03bbb0ea4e02f40ebef06e`. Size: 326,863 bytes; 84 archive members.
A matching .sha256 file is alongside it. The archive contains the current tracked
source, all 345 Git objects reachable from all five saved refs (including the
historical PR head), GitHub metadata, checksums and restoration instructions.
There were no release tags or GitHub releases/assets. No accessible wiki repository
was found. Ignored credentials, signing/runtime material and build products were
excluded. A Samba read-back matched every member; restored Git refs matched and
git fsck --full --strict passed before removal.

Retirement status:

- Local /home/dev/projects/alarm-beans removed after checking unchanged source,
  clean/credential-free checkout and the verified archive.
- All eight AlarmBeans TestFlight builds (15,12,8,6,5,3,2,1) expired and read back.
  BeanKit build 55 remains VALID and not expired.
- Apple app 6825210013 remains pending account-side removal. DELETE returned
  HTTP403 with the available API credential. Its sole App Store version is
  version 1.0 PREPARE_FOR_SUBMISSION; no app-availability resource was configured.
  Account Holder/Admin can finish App Information → Additional Information →
  Remove App at https://appstoreconnect.apple.com/apps/6825210013/appinfo .
- GitHub agawlbb/alarm-beans remains pending account-side deletion. The CLI
  credential has admin repository access but lacks delete_repo scope; DELETE
  returned HTTP403. Finish at
  https://github.com/agawlbb/alarm-beans/settings#danger-zone .
- GitHub Actions is disabled on AlarmBeans (read back enabled=false), preventing
  its automatic signed-build workflows from running while deletion is pending.
- Shared Apple certificates, keys, signing directories and registrations are
  preserved. No new build, deployment or physical command was performed.

The only retained task artifact is the owner-requested archive and checksum on
Samba. Bounded task staging at
/home/dev/projects/BeanKit/build/alarmbeans-retirement was removed and verified
absent. Git history origin: main ac975274cad3141e3db66da62a73f1b14ab0d624.
Preserve this archive permanently; do not restore old active alarms automatically.

## BeanKit dismissal follow-up

These are unresolved user reports, accepted for retirement, not fixes in this
documentation change. Investigate them separately after retirement.

1. Watch system-alarm Stop immediately backgrounds the app. Phone cancellation
   does not finish while it is backgrounded; opening BeanKit on Watch immediately
   disarms the phone. Reproduce system Stop versus in-app Stop and trace durable
   tombstone persistence, session activation, queued cancellation, receipt and
   background execution lifetime. Verify continuation without reopening and no
   resurrection or cancellation of a newer occurrence.
2. Phone dismissal did not stop Watch even while the watch app was foreground.
   The phone dismissal surface was not specified: compare native AlarmKit Stop
   and in-app Stop. Trace outbound cancellation, watch receipt/coordinator and
   scheduler invalidation, including cold phone launch and connectivity changes.
   Do not attribute this foreground-watch failure solely to WatchKit's known
   restriction on invalidating scheduled sessions while inactive.

Expected behavior remains durable cross-device cancellation with truthful pending
state when delivery/invalidation cannot complete. Preserve the native phone
fallback, occurrence scoping, tombstones, recovery, and no-server alarm design.
Any eventual fixes need meaningful lifecycle regressions and paired-device checks;
no current claim of immediate cross-device dismissal is made.

## Paired-device acceptance

- [ ] Two successful overnight trials with both apps suspended and wrist down:
      one Watch Stop before fallback, one undismissed watch alarm followed by the
      locked phone's audible native fallback at the configured offset.
- [ ] Foreground Stop on each device and Watch system Stop; disconnect, Stop,
      reconnect, and confirm durable cancellation without resurrecting an old pair.
- [ ] iPhone Lock Screen AlarmKit dismissal; explicitly record/accept the existing
      background watch limitation. Apple requires the watch app to be active to
      invalidate scheduled extended sessions. Pending cancellation must stay
      truthful and opening Watch must finish it.
- [ ] Process termination/relaunch and separate device restarts/first unlock;
      restore the watch session delegate and verify tombstones suppress old haptics.
- [ ] Watch runtime failure/expiry retains phone fallback; denied alarm permission
      and unavailable phone reject arming; interrupted/lost scheduling replies
      never display a confirmed active pair.
- [ ] Sleep Focus, Silent Mode, Always On, low power, locked/charging/unworn watch.
- [ ] Midnight, DST/timezone changes, near-term wake and 12/24-hour formatting.
- [ ] Arm/Stop while navigating away, changing phone tabs, using other BeanKit tiles,
      and running podcasts/music transfers; no duplicate or missing alarm.
- [ ] Both complication routes, every supported family, inactive/pending/failed/
      expired states, Crown field changes, pattern previews, smallest watch layout,
      VoiceOver and larger text.
- [ ] Existing BeanKit vehicle handoff, outcome alerts, music, podcast, FlightSync,
      local opening history and immediate Stop Exercise navigation still work.

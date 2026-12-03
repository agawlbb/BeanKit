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

## Transition and retirement gate

Source origin: agawlbb/alarm-beans at ac97527; preserve that project's complete
history and tags when retiring it. Do not push to its main branch during migration:
its push workflows build a signed distributable even without upload.

1. Install the BeanKit TestFlight update on the paired phone and watch.
2. Stop AlarmBeans and confirm its old pair is stopped on both devices.
3. Recreate settings manually in BeanKit, grant AlarmKit access, and arm on Watch.
   Replace the old AlarmBeans complication with BeanKit's Alarms complication.
4. Complete the acceptance checks below. Record devices, OS, build, actual wake/
   fallback times and cancellation behavior. Simulator tests do not establish
   overnight reliability.
5. After acceptance and explicit assessment of the background-dismissal limitation,
   create and verify the requested retirement archive alongside other projects at
   /mnt/share/fileBeans/Retired projects/AlarmBeans-retirement-<UTC timestamp>.tar.gz.
   Include tracked source, full Git refs/history/tags, release metadata, checksums
   and restore instructions; exclude private/ignored signing/runtime material.
   Verify Samba read-back hash and restoration before deletion.
6. End AlarmBeans TestFlight/store availability and remove Apple app 6825210013.
   Preserve shared certificates and permanent credentials. Apple may retain bundle
   IDs for uploaded apps; do not claim these have been deleted.
7. Recheck for new/unmerged work, delete agawlbb/alarm-beans on GitHub, then remove
   /home/dev/projects/alarm-beans. Preserve the retirement archive permanently as
   requested and register its location. Remove bounded task staging after validation.

Retirement is pending hardware acceptance. No archive, Apple removal or repository
deletion is justified merely by passing CI or uploading BeanKit.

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

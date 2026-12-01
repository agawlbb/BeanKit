# BeanKit

BeanKit combines the Home Assistant integration and the iPhone/Apple Watch apps.
The retired Wear OS app is archived separately and is not part of this repository.

- [Home Assistant integration and setup](HOME-ASSISTANT.md): `custom_components/fan_control/`, with `hacs.json` at the repository root for HACS compatibility.
- [iPhone and Apple Watch apps](apple-watch/README.md): `apple-watch/`, including Swift sources, tests and XcodeGen configuration.
- [Apple signing and TestFlight](apple-watch/GITHUB-TESTFLIGHT.md): the existing Apple identifiers and credentials are retained.

Run HA checks from the repository root; run Swift checks from `apple-watch/`.
GitHub checks test source changes. App builds and TestFlight publication require explicit workflow dispatch and separate user authorization.

Both original Git histories and release tags are retained. See [migration details](REPOSITORY-MIGRATION.md).

## BeanKit rename compatibility

BeanKit is the new name of FanControl. The GitHub repository and canonical VM checkout
are `agawlbb/BeanKit` and `/home/dev/projects/BeanKit`. Apple projects and the
shared Swift package use BeanKit names. The iPhone and watch retain their existing
App Store records and `dev.fancontrol` bundle identifiers so releases upgrade in place.

Home Assistant displays BeanKit but intentionally retains `custom_components/fan_control`,
the `fan_control` services, API routes, storage and device identifiers. Existing
pairings, operation queues, automations, keychain entries, URL schemes, APNs topics,
payload keys and `/config/fancontrol-apns.p8` remain compatible. External FlightSync
and retired relay endpoints are unchanged. Historical release records retain original names.

Install the updated integration and release the updated Apple apps separately; source
renaming alone does not change installed apps. Rename the existing App Store Connect
display metadata during that authorized release, without creating new app records.
Real-device upgrade, icon rendering, pairing retention and APNs receipt require checks
after installation. No physical vehicle commands are needed for this rename.

Rename validation: source `040de25` passed all 332 integration/relay tests, Python
compilation, PHP syntax and real HA load/pairing/options/storage/reload checks in
[run 46703501289](https://github.com/agawlbb/BeanKit/actions/runs/46703501289).
The HA runtime check verifies legacy default-title migration, custom-title retention,
existing panel configuration and durable-operation restoration. Release source `52b05b7` passed all 159 Swift tests and iPhone/watch SDK
typechecks in [run 46704847980](https://github.com/agawlbb/BeanKit/actions/runs/46704847980).
HA 0.14.1 is deployed and verified; see [deployment details](DEPLOYMENT-DIRECT-APNS.md).
Apple 0.14.0 (48) release is tracked in [Apple release notes](apple-watch/RELEASE.md).

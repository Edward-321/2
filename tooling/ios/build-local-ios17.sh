#!/usr/bin/env bash
# Offline-first wrapper. Never invokes build.sh, prepare-engine.sh or native builders.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ACTION=check
WITH_ENGINE=false
PLATFORM=iphoneos
DESTINATION='generic/platform=iOS'
CONFIGURATION=Release
OUT="$ROOT/app/build/local-ios17"
usage() {
  cat <<'HELP'
Usage: bash tooling/ios/build-local-ios17.sh [--check|--build|--test]
       [--simulator] [--destination 'platform=iOS Simulator,id=...'] [--with-engine]
       [--configuration Debug|Release|Profile] [--output ABSOLUTE_PATH]
Default: preflight only. --build explicitly builds; --test requires --simulator
and a concrete --destination (no pinned model/OS; use any installed simulator).
Requires macOS, Xcode 26+ (the source has gated iOS26 APIs), Flutter 3.47.7,
and previously prepared Flutter pub/cache/config and local SPM package inputs.
Prepare those dependencies separately. No dependency preparation or deployment
is performed by default. --with-engine
requires an already prepared rc.5 Engine/.ready and permits Xcode's native/guest
embed phases (their explicit pinned dependency builds may need network).
Without --with-engine, refuse a prepared engine rather than silently omit it.
Device default is iOS17.0+ arm64, unsigned .app + unsigned IPA (NOT installable).
No Bundle ID, App Group, team, entitlement, or security validation is changed.
HELP
}
fail() { printf 'Blocked: %s\n' "$*" >&2; exit 2; }
while (($#)); do
  case "$1" in
    --check|--build|--test) ACTION="${1#--}"; shift ;;
    --with-engine) WITH_ENGINE=true; shift ;;
    --simulator) PLATFORM=iphonesimulator; DESTINATION='generic/platform=iOS Simulator'; CONFIGURATION=Debug; shift ;;
    --destination) [[ $# -ge 2 ]] || fail 'missing destination'; DESTINATION="$2"; shift 2 ;;
    --configuration) [[ $# -ge 2 ]] || fail 'missing configuration'; CONFIGURATION="$2"; shift 2 ;;
    --output) [[ $# -ge 2 ]] || fail 'missing output path'; OUT="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) fail "unknown argument: $1" ;;
  esac
done
case "$CONFIGURATION" in Debug|Release|Profile) ;; *) fail 'invalid configuration' ;; esac
[[ "$OUT" == /* ]] || fail '--output must be absolute'
if [[ "$ACTION" == test ]]; then
  [[ "$PLATFORM" == iphonesimulator && "$DESTINATION" != generic/* ]] || fail '--test requires --simulator and a concrete --destination'
fi
command -v python3 >/dev/null || fail 'Python 3 is required'
python3 "$ROOT/app/ios/tests/test_ios17_config.py"
[[ "$(uname -s)" == Darwin ]] || fail 'macOS + Xcode required; Linux/iSH cannot build this Flutter/UIKit app. No build or IPA produced.'
for tool in xcodebuild xcrun flutter ditto; do
  command -v "$tool" >/dev/null || fail "missing tool: $tool"
done
SDK_VERSION="$(xcrun --sdk "$PLATFORM" --show-sdk-version)"
[[ "${SDK_VERSION%%.*}" -ge 26 ]] || fail 'Xcode 26+ SDK required; deployment target remains 17.0'
if [[ "$WITH_ENGINE" == true ]]; then
  [[ -s "$ROOT/app/ios/Engine/.ready" || -f "$ROOT/app/ios/Engine/.ready" ]] || fail 'run prepare-engine.sh explicitly first; no local engine is prepared'
  python3 - "$ROOT/app/ios/Engine/runtime.zip" <<'PYENGINE'
import json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    names = [n for n in archive.namelist() if n == 'manifest.json' or n.endswith('/manifest.json') and n.count('/') == 1]
    if len(names) != 1:
        raise SystemExit('Expected a unique runtime manifest')
    manifest = json.loads(archive.read(names[0]))
    if manifest.get('dshVersion') != '0.2.2-rc.5' or not manifest.get('runtimeVersion', '').startswith('ios-'):
        raise SystemExit('A prepared iOS DSH 0.2.2-rc.5 runtime is required')
PYENGINE
else
  [[ ! -e "$ROOT/app/ios/Engine/.ready" ]] || fail 'Prepared Engine/.ready detected; use --with-engine explicitly or a separate remote-only checkout.'
fi
[[ -s "$ROOT/app/ios/Flutter/Generated.xcconfig" ]] || fail 'Flutter Generated.xcconfig missing; prepare Flutter config separately on this Mac'
[[ -s "$ROOT/app/.dart_tool/package_config.json" ]] || fail 'Flutter pub package config missing; prepare dependencies separately'
[[ -s "$ROOT/app/ios/Flutter/ephemeral/Packages/FlutterGeneratedPluginSwiftPackage/Package.swift" ]] || fail 'local Flutter SPM package missing; prepare Flutter config separately'
printf 'Preflight OK: SDK=%s, target=17.0, platform=%s, configuration=%s. No downloads/deployment requested.\n' "$SDK_VERSION" "$PLATFORM" "$CONFIGURATION"
[[ "$ACTION" != check ]] || exit 0
mkdir -p "$OUT"
ARGS=(-workspace "$ROOT/app/ios/Runner.xcworkspace" -scheme Runner
  -configuration "$CONFIGURATION" -sdk "$PLATFORM" -destination "$DESTINATION"
  -derivedDataPath "$OUT/DerivedData" -disableAutomaticPackageResolution -skipPackageUpdates
  -xcconfig "$ROOT/app/ios/Flutter/IOS17.xcconfig"
  IPHONEOS_DEPLOYMENT_TARGET=17.0 CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO)
if [[ "$PLATFORM" == iphoneos ]]; then
  ARGS+=(ARCHS=arm64 ONLY_ACTIVE_ARCH=NO)
fi
# Existing Flutter build phases use the pre-installed SDK/cache. Missing inputs
# must fail, not trigger our own dependency preparation. SPM auto-resolution is off.
export CI=true FLUTTER_SUPPRESS_ANALYTICS=true
if [[ "$ACTION" == test ]]; then
  xcodebuild "${ARGS[@]}" test
  exit 0
fi
xcodebuild "${ARGS[@]}" build
APP="$OUT/DerivedData/Build/Products/$CONFIGURATION-$PLATFORM/Runner.app"
[[ -d "$APP" ]] || fail 'xcodebuild did not produce Runner.app'
if [[ "$PLATFORM" == iphonesimulator ]]; then
  printf 'Simulator app (no IPA): %s\n' "$APP"
  exit 0
fi
python3 - "$APP/Info.plist" <<'PY'
import plistlib, sys
with open(sys.argv[1], 'rb') as file:
    assert plistlib.load(file)['MinimumOSVersion'] == '17.0', 'unexpected built deployment target'
PY
xcrun lipo -verify_arch arm64 "$APP/Runner"
# Use a unique staging directory; never delete or overwrite a previous IPA.
STAGE="$(mktemp -d "$OUT/package.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
mkdir "$STAGE/Payload"
ditto "$APP" "$STAGE/Payload/Runner.app"
IPA="$OUT/dsh-go-ios17-arm64-unsigned-$(date +%Y%m%d-%H%M%S)-$$.ipa"
ditto -c -k --keepParent "$STAGE/Payload" "$IPA"
printf 'Unsigned IPA: %s\nNot installed or deployed; requires legitimate signing before installation.\n' "$IPA"

#!/usr/bin/env bash
# Offline build. Keep intermediates and the one-use signing key in a private directory.
set -euo pipefail
umask 077
cd "$(dirname "$0")"

sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:-"$HOME/Library/Android/sdk"}}
tools="$sdk/build-tools/36.0.0"
platform="$sdk/platforms/android-33/android.jar"
if [[ ! -f "$platform" || ! -x "$tools/aapt2" ]]; then
  echo "Set ANDROID_SDK_ROOT to an SDK with platforms;android-33 and build-tools;36.0.0" >&2
  exit 1
fi
if [[ -z ${JAVA_HOME:-} && -x /usr/libexec/java_home ]]; then
  export JAVA_HOME
  JAVA_HOME=$(/usr/libexec/java_home -v 17)
fi
if [[ -n ${JAVA_HOME:-} ]]; then export PATH="$JAVA_HOME/bin:$PATH"; fi
if [[ $(javac -version 2>&1) != "javac 17"* ]]; then
  echo "Set JAVA_HOME to a JDK 17 installation." >&2
  exit 1
fi

mkdir -p build
work=$(mktemp -d "$PWD/build/run.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/classes" "$work/dex"
"$tools/aapt2" link -I "$platform" --manifest AndroidManifest.xml -o "$work/app.apk"
javac -encoding UTF-8 -source 8 -target 8 -bootclasspath "$platform" \
    -d "$work/classes" src/org/opendune/receipts/*.java
"$tools/d8" --min-api 26 --lib "$platform" --output "$work/dex" \
    "$work"/classes/org/opendune/receipts/*.class
jar uf "$work/app.apk" -C "$work/dex" classes.dex
"$tools/zipalign" -f 4 "$work/app.apk" "$work/aligned.apk"

export DUNE_BUILD_PASSWORD
DUNE_BUILD_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_hex(24))')
keytool -genkeypair -storetype PKCS12 -keystore "$work/test.p12" \
    -storepass:env DUNE_BUILD_PASSWORD -alias test -keyalg RSA -keysize 2048 \
    -validity 30 -dname 'CN=Disposable OpenDune Test'
"$tools/apksigner" sign --ks "$work/test.p12" --ks-pass env:DUNE_BUILD_PASSWORD \
    --v4-signing-enabled false --out "$work/receipts.apk" "$work/aligned.apk"
unset DUNE_BUILD_PASSWORD
"$tools/apksigner" verify "$work/receipts.apk"
mv "$work/receipts.apk" build/receipts.apk
python3 -c 'import hashlib, pathlib; p = pathlib.Path("build/receipts.apk"); print(hashlib.sha256(p.read_bytes()).hexdigest(), p)'

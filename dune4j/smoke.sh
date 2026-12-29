#!/bin/sh
# Build only the supplied ledger and the two reviewed support sources.
set -eu
root=$(CDPATH='' cd -P -- "$(dirname -- "$0")" && pwd)
if [ "$#" = 0 ]; then
    candidate="$root/src/main/java/org/opendune/dune4j/OperationLedger.java"
elif [ "$#" = 2 ] && [ "$1" = '--observe' ]; then
    candidate=$2
    set -- --observe
else
    echo 'Usage: ./smoke.sh [--observe /absolute/path/to/ledger]' >&2
    exit 2
fi

JAVA_HOME=${JDK17_HOME:-${JAVA_HOME:-}}
if [ -z "$JAVA_HOME" ] && [ -x /usr/libexec/java_home ]; then
    JAVA_HOME=$(/usr/libexec/java_home -v 17)
fi
if [ -n "${JAVA_HOME:-}" ]; then
    PATH="$JAVA_HOME/bin:$PATH"
    export PATH
fi

out=$(mktemp -d "${TMPDIR:-/tmp}/dune4j.XXXXXXXX")
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' INT HUP TERM
cp "$candidate" "$out/OperationLedger.java"
javac -J-Xmx96m -J-XX:ActiveProcessorCount=1 --release 17 -proc:none \
    -encoding UTF-8 -Xlint:all -classpath "$out" -sourcepath "$out" -d "$out" \
    "$out/OperationLedger.java" \
    "$root/example/org/opendune/example/ReservationService.java" \
    "$root/smoke/org/opendune/smoke/Smoke.java"
java -Xmx64m -XX:ActiveProcessorCount=1 -cp "$out" org.opendune.smoke.Smoke "$@"

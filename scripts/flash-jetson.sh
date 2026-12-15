#!/usr/bin/env bash
# Run on Jetson over SSH. Setup never opens USB. A backup also resets the MCU.
set -euo pipefail
umask 077
base="$HOME/workspace/TUSS4470_verification/jetson-flash"
data="$HOME/workspace/TUSS4470_data/firmware"
here=$(cd -- "$(dirname -- "$0")" && pwd)
image='public.ecr.aws/docker/library/python:3.12-slim@sha256:2c941e860699f878900b0edc2403613c234d4b32eda3cc9fa7036991a2a63c4a'
zip="$base/downloads/ti-311.zip"
lib="$base/build/ti311/libmsp430_64.so"
lib_sha=d2541cab94a3e5da5094c7f78de324f35af60df72518599352f6d03165eaebee
verify_lib() { printf '%s  %s\n' "$lib_sha" "$lib" | sha256sum --check --status; }
fail() { echo "ERROR: $*" >&2; exit 1; }

if [[ $# == 1 && $1 == --setup ]]; then
    # Keep the vendor library out of Git and the production Core/Bridge images.
    mkdir -p "$(dirname "$zip")" "$(dirname "$lib")"
    if [[ ! -f $zip ]]; then
        curl -fsSL --connect-timeout 8 --max-time 90 \
            'https://software-dl.ti.com/msp430/msp430_public_sw/mcu/msp430/MSPDS/3_11_0_001/exports/MSP430_DLL_Developer_Package_Rev_3_11_0_001.zip' \
            -o "$zip.part"
        mv -- "$zip.part" "$zip"
    fi
    echo "2eac429f80971e8a0e4e3b9357786c10504173ad2ef62bc9cd94fec90e61805f  $zip" | sha256sum -c -
    unzip -p "$zip" libmsp430_64.so > "$lib.part"
    echo "$lib_sha  $lib.part" | sha256sum -c -
    mv -- "$lib.part" "$lib"
    grep -qx enabled /proc/sys/fs/binfmt_misc/qemu-x86_64 || fail "QEMU x86_64 is unavailable"
    docker image inspect --platform linux/amd64 "$image" >/dev/null 2>&1 ||
        docker pull --platform linux/amd64 "$image"
    docker run --rm --platform linux/amd64 --pull=never --network none --read-only \
        --cap-drop=ALL --security-opt=no-new-privileges --user "$(id -u):$(id -g)" \
        -v "$lib:/opt/libmsp430.so:ro" "$image" python -B -c \
        'import ctypes; ctypes.CDLL("/opt/libmsp430.so"); print("TI 3.11 library loaded (offline, no USB)")'
    exit 0
fi

if [[ ($# != 2 && $# != 6) || $1 != --confirm-external-vpwr-off ]]; then
    echo "Usage: $0 --setup | --confirm-external-vpwr-off FET_SERIAL [--program MAIN.bin IMAGE_SHA256 CURRENT_SHA256]" >&2
    exit 2
fi
serial=$2
[[ $serial =~ ^[[:alnum:]]{16}$ ]] || fail "invalid eZ-FET serial"
verify_lib || fail "missing or changed TI library; check --setup"
mkdir -p "$data"
exec 9>"$data/flash.lock"
flock -n 9 || fail "another flash session is active"
bridges=$(docker ps -q --filter label=com.docker.compose.service=bridge)
[[ -z $bridges ]] || fail "stop the acquisition Bridge before touching the debugger"
probe=$(readlink -e "/dev/serial/by-id/usb-Texas_Instruments_MSP_Tools_Driver_$serial-if00") ||
    fail "debugger not present"
sys="/sys/class/tty/${probe##*/}/device"
[[ $(<"$sys/interface") == 'MSP Debug Interface' && $(<"$sys/../serial") == "$serial" &&
   $(<"$sys/../idVendor") == 2047 && $(<"$sys/../idProduct") == 0013 ]] || fail "wrong debug interface"
# The old USB library needs its own bus descriptor. Do not expose the USB tree.
usb=$(printf '/dev/bus/usb/%03d/%03d' "$(<"$sys/../busnum")" "$(<"$sys/../devnum")")
args=(--confirm-external-vpwr-off --serial "$serial")
mounts=()
if [[ $# == 6 ]]; then
    [[ $3 == --program && -f $4 && $5 =~ ^[[:xdigit:]]{64}$ && $6 =~ ^[[:xdigit:]]{64}$ ]] ||
        fail "expected --program MAIN.bin IMAGE_SHA256 CURRENT_SHA256"
    mounts=(-v "$(realpath -- "$4"):/opt/main.bin:ro")
    args+=(--program "$5" "$6")
fi
run=$(mktemp -d "$data/$(date +%Y%m%d-%H%M%S)-$serial-XXXXXX")
echo "Evidence: $run"
# No automatic retries or restarts. Never cut power or disconnect while programming.
docker run --rm --init --platform linux/amd64 --pull=never --network none --read-only \
    --cap-drop=ALL --security-opt=no-new-privileges --user "$(id -u):$(id -g)" \
    --group-add "$(stat -c %g "$probe")" --device "$probe:$probe:rw" --device "$usb:$usb:r" \
    -v "$lib:/opt/libmsp430.so:ro" -v "$here/jetson_flash.py:/opt/flash.py:ro" \
    -v "$run:/output:rw" "${mounts[@]}" "$image" python -Bu /opt/flash.py "${args[@]}" \
    2>&1 | tee "$run/log.txt"
echo "SUCCESS; Bridge remains stopped"

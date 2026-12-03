#!/bin/sh
# Repoint the bridge's stable device path into the read-only host /dev view.

set -eu

fail() {
    printf 'ERROR: %s\n' "$1" >&2
    exit 1
}

serial_device=${USAC_SERIAL_DEVICE:-}
[ -n "$serial_device" ] || fail \
    'USAC_SERIAL_DEVICE is required; set it to a verified /dev/serial/by-id path or /dev/tuss4470 alias'

case "$serial_device" in
    /dev/tuss4470)
        host_device=/host-dev/tuss4470
        if [ -L "$host_device" ]; then
            alias_target=$(readlink "$host_device") || fail \
                "could not read configured stable alias: $serial_device"
            case "$alias_target" in
                ''|.|..|*/*)
                    fail 'the /dev/tuss4470 alias must use a relative device-name target to preserve hot-plug recovery'
                    ;;
            esac
        fi
        ;;
    /dev/serial/by-id/*)
        stable_id=${serial_device#/dev/serial/by-id/}
        case "$stable_id" in
            ''|.|..|*/*)
                fail 'USAC_SERIAL_DEVICE must name one exact /dev/serial/by-id entry'
                ;;
        esac
        host_device="/host-dev/serial/by-id/$stable_id"
        ;;
    *)
        fail 'USAC_SERIAL_DEVICE must be a verified /dev/serial/by-id path or /dev/tuss4470 alias'
        ;;
esac

# Do not check whether the USB device currently exists. The bridge CLI owns
# reconnect behavior, and the host path can appear again after hot-plugging.
ln -sfn "$host_device" /dev/tuss4470
exec python -m usac_runtime.bridge_cli "$@"

# USAC protocol and parameter contract

Status: V1 wire contract frozen; host-only grouping released in V1.1.0
Wire protocol version: 1
Parameter schema: `tuss4470-parameters-v1`

## Document overview

This document defines the implemented V1 wire-protocol and parameter contract
shared by the MSP430 firmware, host libraries, simulator, Bridge, and Core. It
solves byte-level interoperability and configuration-traceability problems for
the acquisition module. The machine-readable schemas and fixed vectors are
authoritative when prose and encoded bytes must be compared.

The final section describes additive host REST/SQLite grouping metadata. It does
not add an MCU message, change a configuration hash, or alter wire version 1.

## Scope

This contract connects the deployed MSP430 firmware, Bridge, Core, clients,
and software simulator. It transports raw acquisition data and its exact hardware
configuration. It does not calculate peaks, TOF, energy, SOC, or SOH.

Protocol/vector tests are software-only: they do not open USB/SPI or authorize
a real Burst. Real operation additionally requires the firmware safety state
machine and the platform procedures in the deployment guides.

## Authoritative artifacts

- `protocol/schema/usac-protocol-v1.json`: frame fields, CRC parameters,
  endpoint limits, and implemented V1 message layouts.
- `protocol/schema/tuss4470-parameters-v1.yaml`: every public TUSS4470 user bit
  plus all approved acquisition/run fields. The file uses the JSON-compatible
  subset of YAML 1.2 so the runtime can parse it without another dependency.
- `protocol/vectors/hello-request-v1.hex`: complete HELLO request frame.
- `protocol/vectors/d10x4-profile-canonical-v2.hex`: the 35-byte canonical
  D10x4 profile input shared by CRC-32 and SHA-256.
- `protocol/vectors/capture-data-v1.hex`: complete CAPTURE_DATA frame with four
  samples and one event for serializer interoperability tests.

## Frame

Every multibyte scalar is little-endian. The fixed 16-byte header is `USAC`,
protocol version, message type, flags, sequence, and payload length. A 4-byte
CRC-32/ISO-HDLC follows the payload and covers the bytes from protocol version
through the end of the payload; Magic is excluded.

The host payload limit is 8192 bytes and its receive-buffer hard limit is 16424
bytes. Candidate assembly expires after 2000 ms. A bad version, type, reserved
flag, type-specific length, or CRC discards only the first byte of the candidate
Magic before scanning again. Magic inside a valid payload is never scanned.

The MCU-side limit remains a separate contract: at most 192 command-payload
bytes in a 256-byte receive ring. CAPTURE_DATA is transmitted incrementally
from the single waveform buffer and is not an MCU inbound message. The wire
frame is continuous and has no transport-chunk boundaries: USB endpoint packet
size and firmware send-segment size are implementation details that must not be
encoded into, or inferred from, this protocol.

## Configuration

`AcquisitionConfigV2` explicitly serializes timing ticks, sample geometry,
ADC/VREF, ordered register pairs, profile SHA-256, and configuration CRC. It
never serializes a compiler structure or uses a requested floating-point
frequency as device authority.

For `d10x4_v1`:

- canonical profile length: 35 bytes;
- wire configuration length: 72 bytes;
- `device_config_crc32`: `0x5D4FC286`;
- `profile_sha256`:
  `B8826EAF278D7360189D49ACED322FF9E404D8266A25E76A011065C2FDA5C998`;
- sample count: exactly 2048, without interpolation;
- default timing: 120 sample ticks and 50 Burst-period ticks;
- default register image:
  `10:2E 11:00 12:00 13:00 14:03 16:40 17:07 18:14 1A:01 1B:02`.

The schema distinguishes TI reset values from the project default. Encoding
every field's project default must reproduce that D10x4 register image.

## Official TUSS4470 mapping

The register addresses, masks, reset values, enum codes, and conversions come
from the local TI TUSS4470 data sheet ZHCSKL2A, tables 7-1 through 7-19. SPI
framing comes from the data sheet programming section and TI application report
SLAA941: 16 bits, MSB first, SPI Mode 1, and odd parity in bit 8.

In particular, `BPF_FC_TRIM_FRC` is bit 7 of `BPF_CONFIG_1` at address `0x10`.
It is not part of `BPF_CONFIG_2`; the controlled design table was corrected
during M1 to match the official register map.

## Draft versus APPLIED safety

The schema describes every data-sheet-legal semantic value so future UI, CLI,
and REST clients can display and edit the full parameter surface. Legal syntax
does not imply permission to activate hardware.

The current BOOSTXL direct-drive profile rejects these values at the APPLIED
boundary:

- `BURST_PULSE=0` continuous transmission;
- external pre-driver mode;
- 5 V VOUT on the approved 3.3 V ADC chain;
- internal VDRV other than the approved 5 V / 10 mA setting;
- reserved bits, incomplete register images, unsupported sample timing, or a
  sample count other than 2048;
- stable configurations with CMD trigger, standby, or sleep asserted.

The simulator enforces the configuration boundary without touching hardware.
Real supply, VDRV_READY, SPI readback, fault, and Burst gates are enforced by
the deployed firmware state machine.

The [IO2 timing implementation](adr/0006-adc-dma-timer-trigger.md) also checks the
available window before starting a capture. For `N = BURST_PULSE` and period
`P = burst_period_ticks`, `(2048 - pretrigger_count) * sample_interval_ticks`
must exceed `(N + 1) * P` in modes 0, 1 and 3 to include the closing falling
edge and return to idle. Mode 2 still requires more than `N * P` ticks.
The device rejects a short window without transmitting. This check does not
change the pulse count on the wire or the 2048-sample frame layout.

## Deterministic simulator

The simulator accepts HELLO, SET_CONFIG, GET_CONFIG, and CAPTURE_ONCE. A valid
single-capture request returns ACK followed by CAPTURE_DATA with exactly 2048
uint16 little-endian samples. Its fixed sequence is
`sample[i] = (37*i + 211) & 0x0FFF`.

Repeating the identical type, sequence, and payload returns the cached response
byte-for-byte and does not create a second simulated capture. The simulator is
a protocol test double only; its waveform has no physical or electrochemical
meaning.

## Host REST experiment metadata (V1.1.0)

The `/api/v1` routes below operate on the existing Core SQLite database without
requiring a connected device. Acquisition starts still require the existing
device/configuration gates. The full rules are in the
[grouping design](superpowers/specs/2026-10-09-experiment-data-grouping-design.md).

| Method and path (under `/api/v1`) | Contract |
|---|---|
| `GET/POST /experiments` | List or create experiments; create accepts `name`, `notes` |
| `PATCH /experiments/{id}` | Edit experiment name/notes |
| `GET/POST /experiments/{id}/groups` | List or create groups; create accepts `name`, `cell_id`, `notes` |
| `PATCH /groups/{id}` | Edit group name/cell ID/notes; no parent change |
| `GET /captures` | Existing ascending cursor pagination, plus optional `experiment_id`, `group_id`, or exclusive `ungrouped=true` |
| `POST /captures/group-assignment` | `{capture_ids, group_id}`; 1–500 distinct archived IDs, nullable group, atomic, returns `{assigned_count}` |
| `GET /groups/{id}/export.zip` | Single SQLite snapshot of archived members, streamed through a temporary ZIP |
| `DELETE /experiments/{id}?confirm=true` | Permanently delete the experiment, its groups, and their currently assigned saved captures |
| `DELETE /groups/{id}?confirm=true` | Permanently delete the group and its currently assigned saved captures |
| `DELETE /captures/{id}?confirm=true` | Permanently delete one saved capture |

Generated experiment/group IDs are lowercase UUID4 hex (32 characters). Names
are trimmed, required, and at most 120 characters; optional `cell_id` is at most
120 characters and notes at most 2000. Duplicate names are allowed. A group
keeps its original experiment. Missing IDs return 404, invalid requests 422,
and unavailable storage 503.

Deletion is atomic and requires explicit `confirm=true`. A successful response
is `200` with `deleted: true`, `captures_deleted`, and `groups_deleted`. An
affected active acquisition returns `409`. Cascades follow current assignment
at the time of deletion. Unrelated and ungrouped captures are preserved.
Capture detail, raw samples, history, and new exports no longer expose deleted
records. A repeated deletion of the same ID returns `404`.

`POST /captures`, `POST /periodic/start`, and `POST /sweeps` accept optional
nullable `group_id`, frozen at task start. Omission preserves legacy Ungrouped
behavior. History, frame details, and session responses include the same nested
`grouping_metadata` with `group_id`, `experiment_id`, `group_name`,
`experiment_name`, and `cell_id`; all five are null for ungrouped data. Names
resolve from current metadata. Frame assignment may later be edited, but session
summaries retain their original task binding while the group exists. Run counts
describe acquisition at the time of the run. Replay must not undo manual edits
or recreate a deleted capture.

Group ZIPs contain `manifest.json` plus `.usac`, `.u16le`, and `.json` per
archived capture. The binary bytes are identical to stored frames/samples;
JSON includes configuration, events, and current grouping metadata. Transient
and unfinished rolling frames are excluded. The existing offline `show` and
`download` commands also include `grouping_metadata` in their metadata output.

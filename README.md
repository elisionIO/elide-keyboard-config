# elide-keyboard-config

## Product registration

The stable model ID lives in `zephyr,user` as `elide-product-id`. EVO reads
the existing `hw-rev` from its Init target. The receiver declares
`elide-hw-rev` next to its ID. Keep IDs unique, lowercase and namespaced
(up to 31 ASCII bytes). Each hardware revision must be in 1–65535.
Register each target explicitly in `scripts/products.py`. This does not
authorize the product for Link or grant firmware update eligibility.

Run `python3 scripts/test_products.py` and check the effective DTS and
Kconfig with `python3 scripts/products.py --build path/to/build --zephyr path/to/zephyr`.
Run `python3 scripts/test_hardware.py` for the projection checks. From the west
workspace, pass one freshly built directory per registered target. The order
of the builds does not affect the output.

```sh
python3 elide-keyboard-config/scripts/products.py --zephyr zephyr \
  --build build-evo --build build-receiver --output candidate.json
python3 elide-keyboard-config/scripts/products.py --zephyr zephyr \
  --build build-evo --build build-receiver --check elide-link/products.lock.json
```

Schema 2 records the board repository HEAD and a content digest covering the
board inputs, build matrix and projection scripts. For a source archive without
Git metadata, supply the original full SHA with `--base-commit`. A draft can
include uncommitted inputs. Rebuild and regenerate from the reviewed commit
before release. A changed source revision requires review even if the geometry
did not change. The check command never updates Link.

Public keyboard data comes from the compiled DTS and Kconfig. Only matrix
coordinates, geometry, strip indices, Caps Lock position and default bindings
in physical key order are exported. Missing LEDs use index −1. The first static
profile accepts unit 100, explicit rows, no strip or one LED per mapped key.
Conditional declarations and complex LED links require a separate projection
review. Never export pins, raw DTS files or unregistered test targets.
Receiver registrations have no layout. Firmware and Link each check the
candidate independently.

## Hardware

The controller is `eio_core_v1` (formerly PH Lite). The `ph60_sc2_evo`
shield describes the elisionIO PH60 SC2 EVO ANSI keyboard.
Its [Init settings](boards/shields/ph60_sc2_evo/bootloader.dtsi) select
physical Esc for USB recovery.

Use the firmware source reviewed in [elide.lock.json](elide.lock.json). The
EVO shield sets a 100 µs LED reset interval and defaults to the source-limited
profile. The configured USB strip budget is 60 mA and the battery strip budget
is 80 mA. Verify actual supply limits on hardware.

The optional `source-limited.conf`, `usb-led-lab.conf` and `pwm-only-lab.conf`
overlays are in `boards/shields/ph60_sc2_evo/`. Pass an absolute path through
`-DEXTRA_CONF_FILE` in a separate build directory. The two lab profiles require
independently verified LED power. See the matching firmware's
`docs/LED-ENDURANCE.md` for the test conditions.

```dts
boot-key = <0 0>;              /* Esc (row, column) */
recovery-leds = <&led_strip>;  /* Light the boot key in REC */
```

Use zero-based matrix coordinates. Changing the key also moves the indicator
to the corresponding LED in the layout. Init reads the matrix, GPIOs, power
and SPI parameters from the shield overlay at build time. Keep those values
in the overlay only. Omit `recovery-leds` for a key without RGB, or both
properties for a keyboard without this shortcut.

The matrix, key positions, LED order and default bindings were adapted from the original
[PH Design configuration](https://github.com/ph-design/ph_lite-zmk-config/tree/a58199c1388a508c5c06ceef11fa22a545e7f745/boards/shields/PH60-SC_V2_EVO).
The USB IDs come from the
[Evo board source](https://github.com/elisionIO/evo-firmware/tree/5fb2c42ee27982f1029cdd7469280cab1f5e13a5/config/boards/phdesign/ph_lite_evo).

| File | Purpose |
| --- | --- |
| [Board DTS](boards/elisionio/eio_core_v1/eio_core_v1.dts) | Controller, MCU, power and USB endpoints |
| [Init fragment](boards/elisionio/eio_core_v1/eio_core_v1_bootloader.dtsi) | Controller ID, USB recovery IDs, flash layout, selector, slots and journal |
| [Keyboard shield](boards/shields/ph60_sc2_evo/ph60_sc2_evo.overlay) | Matrix, wake positions, RGB strip, IMU, power and peripherals |
| [Keyboard profile](boards/shields/ph60_sc2_evo/ph60_sc2_evo.conf) | Product name, PID, battery, lighting and radio settings |
| [Keyboard recovery](boards/shields/ph60_sc2_evo/bootloader.dtsi) | Controller include, keyboard ID, revision, product and RGB power |
| [Default keymap](boards/shields/ph60_sc2_evo/ph60_sc2_evo.keymap) | Five Devicetree layers indexed by matrix position |
| [Physical layout](boards/shields/ph60_sc2_evo/ph60_sc2_evo_layout.dtsi) | 62 physical keys written one row at a time, LED strip order as one `<row column>` cell array per LED, and per-layer colors per matrix position. Dimensions are in hundredths of one key unit. A row whose keys are not all one unit tall, such as an ISO Enter, lists them in a `keys` table, one comma-separated `<width height x y rotation origin_x origin_y>` cell array per key, instead. |

The matrix has five rows and fourteen columns. EVO layout `0x00020002` keeps only the
4 KiB MBR at address zero. The application occupies
`[0x1000, 0xD4000)` (844 KiB). Init reserves `[0xD4000, 0xEC000)` for two metadata
pages and two boot slots. Settings occupy `[0xEC000, 0xF4000)`. The selector, reserved
space, MBR parameters and application journal occupy `[0xF4000, 0x100000)`.
Older EVO units with S140 and vectors at `0x26000` need a backed-up SWD
migration of the boot chain and application before using this layout.
The receiver below keeps its separate bootloader and addresses.
Elide uses its own Settings keys and the PH60 SC2 EVO NVS record format.

The keyboard provides USB NKRO and Raw HID configuration. EVO requires USB,
BLE and ESB together, including on SCI builds. Fn is at matrix row 4, column 11. The arrow toggle is at row 3,
column 13.
The RGB strip uses the layout's LED order and starts off with fresh Settings. The native LIS2DH
driver uses a GPIO power domain. Tap and carry guard can enable sampling. Enter at row 2,
column 12 and USB VBUS can wake the board from System OFF.

The `elide_receiver` target exposes the ESB receiver over USB HID. Its status LED
uses PWM on P0.15. Its application occupies `[0x26000, 0xEC000)` (792 KiB).
The receiver has its own boot layout. Both boards use the same Settings boundaries.

## PH60 SC2 EVO shortcuts

| Hold | Key | Action |
| --- | --- | --- |
| Fn | Z / R | Toggle RGB / restart |
| Fn + B | Tab | Toggle USB and the last explicitly selected wireless target |
| Fn + B | 1 through 6 | Select a numbered target directly. Default 1 is the receiver, 2 through 6 are ordinary BLE hosts |
| Fn + B | Backspace twice, 350–3000 ms apart | Forget only the active BLE typing host |
| Fn + B | R / Enter | Enter the board UF2 bootloader / soft off when Enter is released, on battery or USB |
| Fn + X | U / I, O / P, [ / ] | Adjust hue, saturation and effect |
| Fn + X | J / K, L / ; | Adjust brightness and speed |

Q, W and E are blocked on the wireless layer. RGB shortcuts apply changes in RAM.

## Build with Elide

Place `elide` and `elide-keyboard-config` next to each other in the west workspace. Initialize Zephyr
and its dependencies using the [Elide build instructions](https://github.com/elisionIO/elide).
Run the following from the west workspace root in PowerShell.

```powershell
$boardRoot = (Resolve-Path ./elide-keyboard-config).Path
west build -b eio_core_v1 -s elide -d build-evo -- -DSHIELD=ph60_sc2_evo "-DBOARD_ROOT=$boardRoot" -DEXTRA_DTC_FLAGS=-Eno-name_properties
west build -b elide_receiver -s elide -d build-receiver -- "-DBOARD_ROOT=$boardRoot"
python -B elide/tests/check_native.py build-evo build-receiver
python -B elide-keyboard-config/scripts/products.py --build build-evo --build build-receiver --zephyr zephyr
```

Use matching Elide and Init revisions. Elide builds one `zephyr/zephyr.uf2` per
target. For an open Init device, open `INDEX.HTM` on the read-only recovery
volume, select the UF2 and confirm the source, even when the keyboard matches.

### Isolated S140 hardware

The [S140 inputs](lab/s140/) are restricted to the dedicated EVO and Pro Micro
test hardware. From the matching Elide checkout, follow `docs/RF-LAB.md` to
fetch the optional `sci` dependencies and build both roles. The firmware selects
the appropriate overlay and configuration with `-DELIDE_S140=ON`, an explicit
`ELIDE_SCI_SLOT`, this repository as `BOARD_ROOT` and a preview version.
Both S140 images start at `0x26000`. Scratch settings begin at `0xd4000` for
EVO or `0x88000` for Pro Micro. Never mix these images with the Init layout.
The Pro Micro reports `lab.promicro@1`. Neither lab build belongs in
`build.yaml`, the product snapshot or the release registry.

## Updating the PH60 SC2 EVO over USB

1. Connect the keyboard directly by USB. Open Link in a browser with WebHID,
   unlock the keyboard if prompted and save pending changes.
2. Open the firmware panel. Choose a release or the EVO UF2 file, review the
   notes and confirm the update. Open builds do not verify publisher signatures.
   Only install firmware from a source you trust.
3. Keep Link open and leave USB power connected. Typing pauses while Init writes
   the application. Link checks the result, restarts the keyboard and attempts
   to reconnect. Wait for the original keyboard and the expected version.

With a compatible Link, Elide application and Init bootloader, one confirmation
starts the entire update. Init keeps the keyboard's USB identity during the
handoff, so Link can reuse existing browser permission without mounting a
recovery drive. Older installations or expired permissions may require you to
select the bootloader in the browser. Choose the same keyboard if prompted.

**Install a compatible Init separately to enable the same USB identity.**
An application UF2 leaves Init unchanged. The application already running
determines how the update starts. New support takes effect on your next update.

**Do not disconnect power during a write.** There is one application slot.
An interrupted write can leave no working application and there is no automatic
rollback. To recover manually, hold Esc while plugging in USB and release it
when the `ELIDE REC` drive appears. Open Link's recovery flow, authorize the
bootloader and send the complete EVO UF2 again. If Link confirms the image
was already committed, restart the keyboard instead.

## Adding a keyboard

Reuse the controller directory and add a shield. Give each keyboard a unique
16-bit ID on that controller. The high 16 bits of the manifest target identify
the controller, the low 16 bits identify the keyboard. EVO uses `0x45490001`.
Declare the actual pins and peripherals in the overlay, the product options in
the shield configuration, and its recovery parameters in `bootloader.dtsi`.
Include the controller fragment exactly once. The flash layout ID is independent
of the physical key layout. Add dev and release entries to `build.yaml`.
Select the same pair in Init with `-DEIO_BOARD=eio_core_v1 -DEIO_KEYBOARD=ph60_sc2_evo`.

## Continuous integration

The workflow copies each target's single UF2 to `<artifact-name>.uf2`.
Elide emits the Init manifest for keyboards. The receiver uses standard Zephyr UF2.

| Trigger | Profile | Release |
| --- | --- | --- |
| Pull request | dev | none |
| Push to Config `main` | release | prerelease `pre-<run>.<attempt>` |
| Manual `workflow_dispatch` on `main` | release | stable `v<version>` |

The release column applies only with `publish: true` in `elide.lock.json`. Keep it
false during coordinated integration. A pinned main push then builds and verifies
artifacts only, and manual release is disabled. Enable publication in a reviewed
change once the complete combination has passed acceptance.

Review `elide.lock.json` with each firmware change. A PR may test only the
reviewed Git tree of the `refactor/connection-management` candidate or a
fully pinned commit. During local review, run
`python -B scripts/firmware_source.py --candidate-tree ../elide` from this
repository and compare its output with `tree`. This previews tracked changes
and new, nonignored files using a temporary index and temporary object store.
It leaves the actual index and the lock unchanged. Review the complete diff
before replacing the tree. CI requires that same tree to be reachable on the
firmware candidate branch. An uncommitted local tree cannot run in remote CI.
The EVO matrix entry also runs the firmware host suite, controller and USB
fault drivers and local wire checks against that same checkout. The full
Link replay remains a separate cross-repository check using Link's vectors.

Before merging Config, run
`python scripts/firmware_source.py --pin ../elide` against that clean, committed tree,
review the resulting full commit and tree IDs and rerun the PR. If merging Elide
changes the commit, pin the final source and recheck the tree. The matrix resolves
one commit, then each job verifies its own checkout, selected modules,
device tree and UF2 before upload. An unapproved branch,
changed tree or candidate on main stops the workflow before publication. For future
upgrades pin the reviewed clean checkout again. Elide pushes alone do not publish.
Previous tags are never moved or overwritten.

Keep one entry per permanent ID in `product-ids.json`. A supported model can gain
hardware revisions. When the last revision is withdrawn, retain its ID with role
`reserved`. CI rejects removals, role changes and reuse against the base ledger.

For a stable release, select **Actions → Build firmware → Run workflow** on `main`.
Enter `MAJOR.MINOR.PATCH` and verify the Config commit matches the tested preview.
Use an Elide revision supporting `ELIDE_RELEASE_VERSION`. DeviceInfo
reports the preview tag or the stable version without the leading `v` (up to 15 bytes).

Each GitHub Release has two UF2 assets. Its raw body contains a JSON index between
`<!-- elide-ota-v1` and `-->` with the version, both commit IDs, target roles, asset names,
sizes and SHA-256 hashes. For EVO it also records the ELIM identity, application base,
padded length and image hash. The receiver uses a different bootloader.

The [target registry](scripts/targets.py) has an explicit distribution list
separate from hardware registration. Run `python3 scripts/targets.py` to
inspect the Link update snapshot. Compare the selected entries in `build.yaml`
with `python3 scripts/targets.py --matrix dev` or `--matrix release` by passing
the corresponding JSON array on stdin. The matrix job rejects missing, duplicate,
unknown and incorrectly named artifacts before a build starts.

Release notes require the exact set of approved files and a matching
`ELIDE_PRODUCT_1` record in each linked image. Use the matching Elide revision.
Every block, application range, vector, chip, product, role, board, profile and
reported version is checked. The Init keyboard also requires the linked partition
record and a consistent ELIM tag and image digest. The receiver keeps its standard
UF2 header. The older `scripts/catalog.py` feed remains scoped to EVO and
performs the same byte checks before accepting a sidecar. Run
`python3 -B -m unittest discover -s scripts -p 'test_*.py'` locally.

Use the GitHub Releases API to read the stable channel from `releases/latest`. For
previews, list non-draft prereleases and compare the numeric run and attempt in
`pre-<run>.<attempt>`. These open builds do not authenticate the firmware author.

The `build` job checks out `elisionIO/elide` with a read-only GitHub App installation token, so the
repository secrets `EIO_APP_CLIENT_ID` and `EIO_APP_PRIVATE_KEY` must exist. The `publish` job uses
only the workflow's own `GITHUB_TOKEN`.

The board data adapted from PH Design is covered by the [MIT license](LICENSE).

## User-facing release notes

For changes that affect keyboard owners, add one isolated three-line block to
the public Config commit body. Leave a blank line above it and below it if
more text follows. Describe the visible result and any action the user needs.

```text
[elide:changelog:v1]
{"zh-CN":["示例：键盘在 USB 设备列表中显示型号。","示例：重新连接键盘后生效。"]}
[/elide:changelog]
```

The JSON line accepts only `zh-CN`, with 1–8 printable strings of 1–160 characters
each. Keep the JSON on one line of at most 4,096 characters. Duplicate blocks,
duplicate JSON keys, extra fields and invalid entries discard the entire block.
Unmarked commits contribute no text. Commit titles, authors and private Elide
messages are never collected for new notes. Older public Releases may already
contain Config titles.

The top-level `changes` list covers the interval since the previous publication
on this channel, newest commits first. The first release uses its own commit.
Multiple lines on one commit share its SHA. Deduplicate by SHA and text together.
The optional `history` list holds up to 12 preceding releases on the same channel,
newest first. Each carries its own `version`, `configCommit`, `elideCommit` and
`changes`. Stop before the installed release when aggregating the notes. If the
installed version is absent or its known revisions disagree, display only the
selected release's notes. A truncated comparison or more than 50 current notes
omits history to avoid presenting a partial interval as complete.

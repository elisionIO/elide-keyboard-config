# PH EIO config

The target `ph_eio_config/nrf52840` describes the PH60-SC V2 Evo ANSI keyboard. The matrix,
per-key coordinates, LED strip order and default bindings come from the adjacent PH Design Evo
configuration. The partition boundaries and USB IDs were checked against the Evo firmware
archive. [PH Design source](https://github.com/ph-design/ph_lite-zmk-config/tree/a58199c1388a508c5c06ceef11fa22a545e7f745/boards/shields/PH60-SC_V2_EVO)
[Evo board source](https://github.com/elisionIO/evo-firmware/tree/5fb2c42ee27982f1029cdd7469280cab1f5e13a5/config/boards/phdesign/ph_lite_evo)

| File | Purpose |
| --- | --- |
| [Board DTS](boards/phdesign/ph_eio_config/ph_eio_config_nrf52840.dts) | Board wiring, matrix debounce, USB endpoints and Flash partitions |
| [Default keymap](boards/phdesign/ph_eio_config/ph_eio_config.keymap) | Five Devicetree layers indexed by matrix position |
| [Physical layout](boards/phdesign/ph_eio_config/layout.json) | 62 physical keys in Evo order, with coordinates and LED indices. Dimensions are in hundredths of one key unit. |

The matrix has five rows and fourteen columns. The bootloader expects application data at
`0x26000`. Settings occupy `0xEC000–0xF3FFF` and the bootloader occupies `0xF4000–0xFFFFF`.
Elide uses its own Settings keys, with the PH Evo NVS record format on this shared partition.

The keyboard provides USB NKRO and Raw HID configuration. Elide's BLE, ESB and combined
profiles use this same board description. Fn is at matrix row 4, column 11. The arrow toggle is at row 3,
column 13.
The RGB strip uses the layout's LED indices and starts off with fresh Settings. The native LIS2DH
driver uses a GPIO power domain. Tap and carry guard can enable sampling. Enter at row 2,
column 12 and USB VBUS can wake the board from System OFF.

The `ph_lite_receiver/nrf52840` target exposes the ESB receiver over USB HID. Its status LED
uses PWM on P0.15, and it uses the same application and Settings partition boundaries.

## PH Evo shortcuts

| Hold | Key | Action |
| --- | --- | --- |
| Fn | Z / R | Toggle RGB / restart |
| Fn + B | Tab / Q / W / E | Toggle output / BLE / 2.4G / USB |
| Fn + B | 1 through 5 / Backspace | Select BLE profile / clear its bond |
| Fn + B | R / Enter | Enter the board UF2 bootloader / soft off when Enter is released, on battery or USB |
| Fn + X | U / I, O / P, [ / ] | Adjust hue, saturation and effect |
| Fn + X | J / K, L / ; | Adjust brightness and speed |

The combined profile supports all three output selections. RGB shortcuts apply changes in RAM.

## Build with Elide

Place `elide` and `ph_eio_config` next to each other in the west workspace. Initialize Zephyr
and its dependencies using the [Elide build instructions](https://github.com/elisionIO/elide).
Run the following from the west workspace root in PowerShell.

```powershell
$boardRoot = (Resolve-Path ./ph_eio_config).Path
west build -b ph_eio_config/nrf52840 -s elide -d build-ph-eio -- "-DBOARD_ROOT=$boardRoot"
west build -b ph_lite_receiver/nrf52840 -s elide -d build-ph-lite-receiver -- "-DBOARD_ROOT=$boardRoot"
```

The build uses the PH Evo USB IDs and generates `build-ph-eio/zephyr/zephyr.uf2`.

## Firmware artifacts and OTA catalog

`.github/workflows/build.yml` builds Elide for both boards and publishes the OTA catalog.

| Trigger | Channel | Version | Tag |
| --- | --- | --- | --- |
| Pull request from this repository | dev | `dev.<PR>.<run>` | `dev-pr<PR>-run<run>` (prerelease) |
| Push to `main` | dev | `dev.main.<run>` | `dev-main-run<run>` (prerelease) |
| Manual `workflow_dispatch` | release | `MAJOR.MINOR.PATCH` | `v<version>` |

Run a release from the Actions tab: open the workflow, choose **Run workflow**, fill in `version`
(`MAJOR.MINOR.PATCH`), optionally `elide-ref` (default `main`; pin a SHA or tag for a release) and
`allow-overwrite` to replace an existing version. Pull requests from forks are skipped entirely.

Packages use the `open` policy, so no signing key is involved. The catalog and the packages live on
the `releases` branch, which only the workflow writes:

- Catalog: `https://raw.githubusercontent.com/elisionIO/eio-keyboard-config/releases/releases.json`
- Package: `https://raw.githubusercontent.com/elisionIO/eio-keyboard-config/releases/firmware/<name>.app.uf2`
- Downloads: `https://github.com/elisionIO/eio-keyboard-config/releases`

The catalog is schema 1 and stays readable by the current Elide updater. It adds `channel`,
`imageSha256`, `elideCommit`, `elideInitCommit`, `configCommit`, `profile` and `createdAt`; the
updater ignores unknown keys. Dev entries keep only the latest run per source (a pull request number
or `main`) with at most eight in total, while releases are kept forever.

The repository must be public for the catalog URLs to resolve, and the `EIO_READ_TOKEN` secret must
exist so the workflow can check out `elisionIO/elide` and `elisionIO/elide-init`.

The board data adapted from PH Design is covered by the [MIT license](LICENSE).

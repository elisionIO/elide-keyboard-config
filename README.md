# PH EIO config

The target `eio_core_v1` describes the PH60-SC V2 Evo ANSI keyboard. The matrix,
per-key coordinates, LED strip order and default bindings come from the adjacent PH Design Evo
configuration. The partition boundaries and USB IDs were checked against the Evo firmware
archive. [PH Design source](https://github.com/ph-design/ph_lite-zmk-config/tree/a58199c1388a508c5c06ceef11fa22a545e7f745/boards/shields/PH60-SC_V2_EVO)
[Evo board source](https://github.com/elisionIO/evo-firmware/tree/5fb2c42ee27982f1029cdd7469280cab1f5e13a5/config/boards/phdesign/ph_lite_evo)

| File | Purpose |
| --- | --- |
| [Board DTS](boards/elisionio/eio_core_v1/eio_core_v1.dts) | Board wiring, matrix debounce, USB endpoints and Flash partitions |
| [Default keymap](boards/elisionio/eio_core_v1/eio_core_v1.keymap) | Five Devicetree layers indexed by matrix position |
| [Physical layout](boards/elisionio/eio_core_v1/eio_core_v1_layout.dtsi) | 62 physical keys written one row at a time, LED strip order as one `<row column>` cell array per LED, and per-layer colors per matrix position. Dimensions are in hundredths of one key unit. A row whose keys are not all one unit tall, such as an ISO Enter, lists them in a `keys` table, one comma-separated `<width height x y rotation origin_x origin_y>` cell array per key, instead. |

The matrix has five rows and fourteen columns. The bootloader expects application data at
`0x26000`. Settings occupy `0xEC000–0xF3FFF` and the bootloader occupies `0xF4000–0xFFFFF`.
Elide uses its own Settings keys, with the PH Evo NVS record format on this shared partition.

The keyboard provides USB NKRO and Raw HID configuration. Elide's BLE, ESB and combined
profiles use this same board description. Fn is at matrix row 4, column 11. The arrow toggle is at row 3,
column 13.
The RGB strip uses the layout's LED order and starts off with fresh Settings. The native LIS2DH
driver uses a GPIO power domain. Tap and carry guard can enable sampling. Enter at row 2,
column 12 and USB VBUS can wake the board from System OFF.

The `ph_lite_receiver` target exposes the ESB receiver over USB HID. Its status LED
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
west build -b eio_core_v1 -s elide -d build-ph-eio -- "-DBOARD_ROOT=$boardRoot"
west build -b ph_lite_receiver -s elide -d build-ph-lite-receiver -- "-DBOARD_ROOT=$boardRoot"
```

The build uses the PH Evo USB IDs and generates `build-ph-eio/zephyr/zephyr.uf2`.

## Continuous integration

`.github/workflows/build.yml` compiles Elide for both boards and uploads each board's `.uf2` as a
workflow artifact named after the `artifact-name` in `build.yaml`.

| Trigger | Profile | Release |
| --- | --- | --- |
| Pull request | dev | none |
| Push to `main` | dev | none |
| Manual `workflow_dispatch` | release | prerelease `v<version>` |

Run a build from the Actions tab: open the workflow, choose **Run workflow**, fill in `version`
(`MAJOR.MINOR.PATCH`) and optionally `elide-ref` (default `main`; pin a SHA or tag to build a fixed
Elide revision). A manual run publishes a prerelease tagged `v<version>` with both `.uf2` files
attached. Set `allow-overwrite` to replace an existing release with the same version; otherwise the
run fails when the release or tag already exists.

The `build` job checks out `elisionIO/elide` with a read-only GitHub App installation token, so the
repository secrets `EIO_APP_CLIENT_ID` and `EIO_APP_PRIVATE_KEY` must exist. The `publish` job uses
only the workflow's own `GITHUB_TOKEN`.

The board data adapted from PH Design is covered by the [MIT license](LICENSE).

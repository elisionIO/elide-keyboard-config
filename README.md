# PH EIO config

The target `ph_eio_config/nrf52840` describes the PH60-SC V2 Evo ANSI keyboard. The matrix,
per-key coordinates, LED strip order and default bindings come from the adjacent PH Design Evo
configuration. The partition boundaries and USB IDs were checked against the Evo firmware
archive. [PH Design source](https://github.com/ph-design/ph_lite-zmk-config/tree/a58199c1388a508c5c06ceef11fa22a545e7f745/boards/shields/PH60-SC_V2_EVO)
[Evo board source](https://github.com/elisionIO/evo-firmware/tree/5fb2c42ee27982f1029cdd7469280cab1f5e13a5/config/boards/phdesign/ph_lite_evo)

| File | Purpose |
| --- | --- |
| [Board DTS](boards/phdesign/ph_eio_config/ph_eio_config_nrf52840.dts) | Board wiring, matrix debounce, USB endpoints and Flash partitions |
| [Default keymap](boards/phdesign/ph_eio_config/keymap.c) | Base, Fn and Arrows bindings indexed by matrix position |
| [Physical layout](boards/phdesign/ph_eio_config/layout.json) | 62 physical keys in Evo order, with coordinates and LED indices. Dimensions are in hundredths of one key unit. |

The matrix has five rows and fourteen columns. The bootloader expects application data at
`0x26000`. Settings occupy `0xEC000–0xF3FFF` and the bootloader occupies `0xF4000–0xFFFFF`.
Elide uses its own Settings keys, with the PH Evo NVS record format on this shared partition.

This build provides a USB NKRO keyboard and modifiers alongside the
vendor HID configuration interface. Fn is at matrix row 4, column 11. The arrow toggle is at row 3,
column 13. The Fn bindings for reset, Studio unlock, RGB and wireless control are currently inert.
The RGB and LIS2DH wiring is recorded in the board file for later bring-up, with those devices disabled.

## Build with Elide

Place `elide` and `ph_eio_config` next to each other in the west workspace. Initialize Zephyr
and its dependencies using the [Elide build instructions](https://github.com/elisionIO/elide).
Run the following from the west workspace root in PowerShell.

```powershell
$boardRoot = (Resolve-Path ./ph_eio_config).Path
west build -b ph_eio_config/nrf52840 -s elide -d build-ph-eio -- "-DBOARD_ROOT=$boardRoot"
```

The build uses the PH Evo USB IDs and generates `build-ph-eio/zephyr/zephyr.uf2`.

The board data adapted from PH Design is covered by the [MIT license](LICENSE).

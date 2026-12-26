# RADWIN RW-2050-6HC5 Hardware Reference

Sanitized hardware documentation derived from offline firmware analysis and live UART verification of a **RADWIN 2000 Alpha (`RW-2050-6HC5`, `HW_Rev=710H`)** unit.

---

## 1. Platform, PCB & Memory Map

| Front PCB (Shielded) | Under RF Shield (`IPQ4029`, `QCA8072`, NAND) |
| :---: | :---: |
| ![Front PCB shielded](images/02-pcb-front-shielded.jpg) | ![IPQ4029, QCA8072, and Winbond NAND](images/03-soc-ipq4029-qca8072-nand.jpg) |

- **PCB Revision / FCC ID:** `PC02681703 REV:0.00` (FCC ID: `Q3K-5XSUALMOD`, IC: `5100A-5XSUALMOD`)
- **SoC (`U10`):** Qualcomm **IPQ4029** (4× ARM Cortex-A7, `machid=0x8010001` in `ULCBoot`, stock DTB derived from `AP-DK04.1-C1`)
- **RAM (`U28`):** Samsung **`K4B4G1646E-BMMA`** — 512 MiB DDR3L-1866 (`0x80000000` – `0x9fffffff`)
- **PoE Power Stage:** Full-wave bridge (`D12`–`D15`, `MCC 5BGP`), `F100L 60` fuse (`F4`), TVS protection (`D4`/`D6`), **TI `LM5116`** synchronous buck controller (`U9`) + dual **TI `CSD19534`** MOSFETs (`24V passive PoE → 5V` main rail).
- **UART Console & JTAG (Back of PCB):** Clearly labeled gold test pads **`GND`**, **`UART RX`**, **`UART TX`**, **`DVDD33`** adjacent to unpopulated `U29` (16-pin transceiver) and unpopulated `J7` (20-pin JTAG).
- **Reserved Memory (must be preserved in OpenWrt DTS):**
  - `0x87000000` – `0x874fffff` (5 MiB, `no-map`): TrustZone / SMEM (matches `ULCBoot` `fdt_high=0x87000000`)
  - `0x87500000` – `0x87afffff` (6 MiB, `no-map`): `wifi_dump`
  - `0x87b00000` – `0x87ffffff` (5 MiB, `no-map`): `rsvd2`
- **Unpopulated / Unused SoC Peripherals (verified live):**
  - **PCIe (`pcie0`):** Link training fails (`LTSSM_STATE:0x0`) — unpopulated.
  - **SPI-NOR (`ipq_spi`):** Not present (pure parallel QPIC NAND boot).
  - **SPI0 Gyro (`U4`, `st,l3gd20`):** Unpopulated QFN-16 footprint on back of PCB; built-in `st-gyro-spi` driver fails to bind `spi0.0` (matches `HW_Cap` bit 18 = Gyro not supported on `710H`).
  - **SDHCI (`sdhci@7824000`):** Unpopulated; `GPIO 23–33` are repurposed (disable `sdhci` in OpenWrt DTS!).
  - **I2C0 / I2C1:** No devices detected on `i2c-0` (`0x30–0x37`, `0x50–0x5f`); `i2c-1` is floating/unpulled.
- **RF Front-End Filter Bank Verification (`RfFilterBankMode`):** Disassembly of `CQCA9890::CheckMpciAndRegulationForFilters` and `SetFccFiltersDakotaRev2/Rev3` in stock `oduCompIPQLinux` confirmed that Rev2 (`GPIO 52, 36, 37, 38` bandpass filter bank) and Rev3 (`4910–4990 MHz`) are **inactive** on `RW-2050-6HC5` (`device.ini` sets `RfFilterBankMode=1`). Only the baseline antenna switch (`GPIO 52=0, 54=1`) and 0 dB DCA (`GPIO 61=0, 68=0`) are needed, now configured via DTS `gpio-hog`s before `ath10k` probes.
- **Thermal & Spectral Capabilities:** `QCA4019` firmware exposes `WMI_SERVICE_THERM_THROT` (`CONFIG_ATH10K_THERMAL` → `/sys/class/hwmon/`), `WMI_SERVICE_PHYERR` (`CONFIG_PACKAGE_ATH_SPECTRAL` → FFT spectrum analyzer), and raw WCSS baseband temp register `0x10854` (used by stock `CQCA9890::ReadModemTemperature`). No external I2C `0x49` (LM75) sensor is populated on `710H`.
- **Dying Gasp (`GPIO 18`):** Disassembly of `CDakotaPowerFailDyingGasp` (`MaxDyingGaspTimeInMilli=100`) shows `GPIO 18` is wired to a PoE rail-sense comparator that arms **HIGH** on standard **48–56V PoE** and drops **LOW** ~100 ms before brownout. On **24V passive PoE**, `GPIO 18` remains LOW (`0`), which stock firmware treats as `INACTIVE due to PoE` to avoid false triggers.
- **Hardware Watchdog:** IPQ4029 Krait WDT0 (`0x0b017000`, driven directly by stock `WdogEnable`) is handled natively by mainline `qcom-wdt` (`/dev/watchdog0`).
  - **FPGA & AD9361 SDR:** Not populated on `FPGA_ID=0` (`RW-2050-6HC5`) units.

---

## 2. `HW_Cap` Capability Bitmask

Stored as ASCII `HW_Cap=<decimal>` in `0:ART` (`0x32000`) and decoded by `oduCompIPQLinux` (`PrintHWCapabilities`):

| Bits | Mask | Feature | `RW-2050-6HC5` (`0x000604FF`) |
| :---: | :---: | :--- | :--- |
| `7:8` | `0x00180` | HSS Status | `3` (Supported) |
| `10` | `0x00400` | Integrated GPS | `1` (**Supported**) |
| `11` | `0x00800` | BSA Smart Antenna / CPLD | `0` (Not supported) |
| `12` | `0x01000` | SyncE | `0` (Not supported) |
| `13` | `0x02000` | IEEE 1588v2 TC | `0` (Not supported) |
| `15:16` | `0x18000` | `FPGA_ID` (`0`=Generic/None, `1`=Altera TVWS + AD9361, `2`=Lattice) | `0` (**No FPGA / No AD9361**) |
| `17` | `0x20000` | Dying Gasp (PoE power-fail sense) | `1` (**Supported**) |
| `18` | `0x40000` | Gyro disabled flag (`1` = Not supported) | `1` (Not supported) |
| `19` | `0x80000` | `CBW_5_&_10_Mhz` disabled flag (`0` = Supported) | `0` (Supported) |

---

## 3. Native Wi-Fi & `0:ART` Calibration Layout

![5 GHz Qorvo QPF4518 FEMs and coax ports](images/04-5ghz-fem-qpf4518-and-gnss.jpg)

Both native IPQ4029 WCSS cores are populated and factory-calibrated in `mtd8` (`0:ART`):

| Radio | DTS Node | Band / Chains | `0:ART` Offset | Size | `boardId` | Stock Role |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| **`wifi0`** | `wifi@a000000` | 2.4 GHz, 1×1 (`mask=0x11`) | `0x1000` | 12,064 B (`0x2f20`) | `20` (`0x14`) | QCA `umac.ko` management AP (integrated gold PCB trace antenna, `J8` u.FL test port) |
| **`wifi1`** | `wifi@a800000` | 5 GHz, 2×2 MIMO (`mask=0x33`) | `0x5000` | 12,064 B (`0x2f20`) | `21` (`0x15`) | Dual **Qorvo `QPF4518`** 5 GHz FEMs (`CH0`→`J23`, `CH1`→`J24` push-on coax to integrated 22 dBi dual-pol panel). External switch/DCA footprints (`U13`, `J31`/`J50`) are unpopulated on integrated-only `6HC5` units. |

### Complete `0:ART` (`mtd8`, 512 KiB) Sub-Layout
- `0x001000` (12,064 B): `wifi0` 2.4 GHz pre-calibration data (`magic 0x2f20`, contains MAC)
- `0x005000` (12,064 B): `wifi1` 5 GHz pre-calibration data (`magic 0x2f20`, contains MAC)
- `0x032000` (57,344 B max): ASCII `HW_REV` metadata + MD5 (`Product_SN`, `Eth_Mac`, `Ant_PN`, `Product_PN`, `HW_Rev`, `HW_SW`, `HW_Cap`)
- `0x040000` (57,344 B max): Stock primary network/IP config + MD5
- `0x060000` (57,344 B max): Stock backup network/IP config + MD5

> **Warning:** Never erase or overwrite `0:ART` (`mtd8`). Mark it `read-only` in OpenWrt DTS.

---

## 4. Ethernet & Switch Wiring

![RJ45 Gigabit PoE jack with integrated link LEDs](images/08-rj45-poe-port-leds.jpg)

- **ESS Interface:** PSGMII (`ess_tcsr@1953000`: `qcom,ess-interface-select = <0x00>`)
- **MDIO Bus:** `/soc/mdio@90000` on **`GPIO 6` (MDIO)** and **`GPIO 7` (MDC)**, PHY reset on **`GPIO 47`** (active-low, held HIGH by U-Boot)
- **PHY Silicon (`U5`, live-verified):** Qualcomm Atheros **`QCA8072`** (PHY ID `0x004dd0b2`, 2-port Malibu Gigabit PHY sibling of QCA8075) driving `MNC G246204CE` magnetics (`T1`) and shielded RJ45 (`J6`, integrated green/yellow link LEDs)
- **External Physical Port:** **Switch Port 5 (`ethphy4`, MDIO addr `4`)** is the sole external RJ45 Gigabit + 24V passive PoE port (mapped as `lan` in OpenWrt DSA). Ports 1–4 are unpopulated.
- **Ethernet MAC:** Stored as ASCII `Eth_Mac=xx:xx:xx:xx:xx:xx` inside `0:ART` at `0x32000` (`mtd_get_mac_ascii "0:ART" "Eth_Mac"`).

---

## 5. GNSS / GPS & 1PPS Subsystem

![Telit SE868SY-D GNSS module and AMOTECH ceramic patch antenna](images/05-gnss-telit-se868sy-d.jpg)

- **Module (`U43`):** Integrated **Telit `SE868SY-D`** (Altair multi-constellation GNSS, firmware `V50-1.0.0-N115-0104`, tracks **GPS + Galileo + BeiDou + QZSS**), connected via u.FL (`J33`) to an **AMOTECH `AMOTECH-RDW1`** ceramic patch antenna
- **UART:** `/dev/ttyMSM1` (`blsp1_uart2` / `serial@78b0000`, `GPIO 8/9`, `blsp_uart1`)
- **Serial Parameters:** **115200 bps, 8N1**, outputs standard **NMEA 4.10** (`$GPGGA`, `$GNGLL`, `$GNGSA`, `$GQGSV`, `$GBGSV`, `$GAGSV`, `$GNRMC`, `$GNVTG`, `$GNZDA`) automatically upon power-up with no proprietary init commands required
- **Power / Reset GPIO:** **`GPIO 23`** (active-high enable; drive HIGH to power on/release GNSS module)
- **1PPS Input GPIO:** **`GPIO 10`** (wired directly to IPQ4029 TLMM; bind to Linux `pps-gpio` driver for `gpsd` + `chrony` Stratum-1 NTP)

---

## 6. IPQ4029 GPIO Map (TLMM Base `0x01000000`, Stride `0x1000`)

| GPIO | Function / Mux | Direction | Role |
| :---: | :--- | :--- | :--- |
| **6, 7** | `mdio`, `mdc` | Alt | QCA8075 MDIO / MDC bus |
| **8, 9** | `blsp_uart1` | Alt | GNSS UART (`/dev/ttyMSM1`, 115200 8N1) |
| **10** | GPIO | Input | **GNSS 1PPS input** (`pps-gpio`) |
| **16, 17** | `blsp_uart0` | Alt | Console UART (`/dev/ttyMSM0`, 115200 8N1) |
| **18** | GPIO | Input | **PoE Dying Gasp** (`poe-dying-gasp` DTS hog; HIGH on 48–56V PoE, drops ~100 ms before power loss; stays LOW on 24V passive PoE) |
| **23** | GPIO | Output | **GNSS Power / Reset** (active-high enable) |
| **24, 25, 27–33** | GPIO | Output | Internal lab/debug timing pins (no PCB LEDs populated) |
| **44, 45, 46** | GPIO | Output | Bit-banged external PLL SPI (`CLK`/`ENX`/`DATA`, SKU-dependent) |
| **47** | GPIO | Output | QCA8075 PHY reset (active-low; held HIGH by U-Boot) |
| **49** | GPIO | Output | RF / PLL control (`QCA9890PLL` in stock firmware) |
| **50** | GPIO | Output | Held HIGH by U-Boot (`0x200:0x3`) |
| **52, 54** | GPIO | Output | **5 GHz integrated antenna switch** (stock `load-ko`: `52=0`, `54=1`; omitted from 8-bit `nand_pins`) |
| **53, 55–60, 62–67, 69** | `qpic` | Alt | 8-bit parallel QPIC NAND (Winbond W29N01GV) |
| **61, 68** | GPIO | Output | **Digital Step Attenuator (DCA)** (0 dB = `0, 0`; omitted from 8-bit `nand_pins`) |

---

## 7. NAND, MTD, and Dual-Bank UBI Layout

**Flash Chip:** Winbond **W29N01GV** (`ID = 9500f1ef`, 128 MiB, 2048 B page/subpage, 128 KiB PEB, 124 KiB UBI LEB).

### MTD Partitions

| MTD | Label | Offset | Size | Access in OpenWrt |
| :--- | :--- | :--- | :--- | :--- |
| `mtd0` | `0:SBL1` | `0x000000` | 512 KiB | Read-only |
| `mtd1` | `0:MIBIB` | `0x080000` | 384 KiB | Read-only |
| `mtd2` | `0:BOOTCONFIG` | `0x0e0000` | 256 KiB | Read-only |
| `mtd3` | `0:QSEE` | `0x120000` | 640 KiB | Read-only |
| `mtd4` | `0:CDT` | `0x1c0000` | 512 KiB | Read-only |
| `mtd5` | `0:DDRPARAMS` | `0x240000` | 512 KiB | Read-only |
| `mtd6` | `0:APPSBLENV` | `0x2c0000` | 512 KiB | RW (`fw_env.config`: `/dev/mtd6 0x0 0x40000 0x20000 2`) |
| `mtd7` | `0:APPSBL` | `0x340000` | 1 MiB | Read-only (`ULCBoot`) |
| `mtd8` | `0:ART` | `0x440000` | 512 KiB | **Read-only** (Wi-Fi caldata + `HW_REV`) |
| `mtd9` | `rootfs` | `0x4c0000` | 123 MiB | RW (UBI `ubi0`, 984 LEBs) |

### UBI Volumes Inside `mtd9` (`rootfs`)

| Volume | Name | Bank | Size | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `ubi0_0` | `kernel1` | Bank 1 | 38 LEBs (4.6 MiB) | Stock FIT kernel (`config@1`) |
| `ubi0_1` | `ubi_rootfs1` | Bank 1 | 166 LEBs (20.1 MiB) | Stock SquashFS rootfs |
| `ubi0_2` | `app1` | Bank 1 | 75 LEBs (9.1 MiB) | Stock RADWIN app SquashFS |
| `ubi0_3` | `kernel2` | Bank 2 | 38 LEBs (4.6 MiB) | **OpenWrt FIT kernel target** |
| `ubi0_4` | `ubi_rootfs2` | Bank 2 | 166 LEBs (20.1 MiB) | **OpenWrt SquashFS rootfs target** |
| `ubi0_5` | `app2` | Bank 2 | 75 LEBs (9.1 MiB) | Stock Bank 2 app |
| `ubi0_6` | `rdw_common` | Shared | 323 LEBs (39.1 MiB) | Shared UBIFS |
| `ubi0_7` | `rootfs_data` | Bank 1 | 45 LEBs (5.4 MiB) | Bank 1 writable overlay |
| `ubi0_8` | `rootfs2_data` | Bank 2 | 45 LEBs (5.4 MiB) | **Bank 2 writable overlay** |

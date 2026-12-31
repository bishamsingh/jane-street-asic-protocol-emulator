# Setup

Local tooling notes for building and simulating this Tiny Tapeout IHP CMOS5L project.

## Repo

1. Clone this repository.
2. Optional: add the Tiny Tapeout IHP Verilog template as `upstream` for template updates.
3. Clone [`tt-support-tools`](https://github.com/TinyTapeout/tt-support-tools) into `./tt/` on branch **`ihp-sg13cmos5l`** (path is gitignored; needed for `--manual-pdk` / `--ihp`).
4. Fill or review `info.yaml`; generate `src/user_config.json` with the TT tooling when needed (that file is gitignored).

## Tooling

1. Use Python **3.12** (newer Homebrew Pythons may not satisfy Tiny Tapeout deps). A dedicated venv is recommended, for example `~/ttsetup/venv`.
2. Install `tt/requirements.txt`, cocotb test deps, and LibreLane (this project has used **`3.1.0.dev3`**).
3. Export `PDK_ROOT` / `PDK` for `ihp-sg13cmos5l`. An env helper script that also sets library paths for cairo is convenient before running TT tools.

## System packages (example)

On macOS with Homebrew:

```bash
brew install libpng qhull cairo pkg-config icarus-verilog colima docker
```

## Docker

LibreLane runs in Docker. On macOS, Colima is a common runtime:

```bash
colima start
docker context use colima
docker pull ghcr.io/librelane/librelane:3.1.0.dev3
```

If the Docker credential helper from Docker Desktop is missing under Colima, remove or adjust `credsStore` in `~/.docker/config.json`.

## PDK

```bash
# From TinyTapeout/tt-gds-action@ihp-cmos5l
curl -sL https://raw.githubusercontent.com/TinyTapeout/tt-gds-action/ihp-cmos5l/install_sg13cmos5l.sh | bash
# installs into $PDK_ROOT (ihp-sg13cmos5l)
```

## Verified locally

- RTL sim: `cd test && make -B`
- Prefer `python ./tt/tt_tool.py --ihp ...` (not `--pdk`) when cairo dylib paths matter on macOS.
- **Harden (8×4 + 8 KB SRAM):** Antenna / LVS passed in prior runs (Magic DRC skipped for SRAM macros, as in the TT CMOS5L SRAM example; Tiny Tapeout precheck uses KLayout). Shared Memory = `RM_IHPSG13_1P_2048x32_c2_bm_bist`. PDN via `librelane_plugin_sram_pdn.py`. Views under `runs/wokwi/final/` (gitignored); preview `docs/harden/tt_um_bishamsingh_proto_emu.png`.
- Top module `tt_um_bishamsingh_proto_emu`; tiles `8x4` in `info.yaml`.
- KLayout is useful for inspecting GDS; install from the vendor packages for your OS.

## Soft CPU note

PicoRV32 was explored briefly and removed. The tapeout path is the sequencer + host-loaded protocol image in `DESIGN.md` / `memory.md`.

## Tiny Tapeout Explorer (post-harden)

After GDS exists: open https://gds-explorer.tinytapeout.com/ → **Load Local GDS/OAS** → `runs/wokwi/final/gds/tt_um_bishamsingh_proto_emu.gds`. Prefer PDK **`ihp-sg13cmos5l`** if listed. Switch-level sim on this design is very slow — use for layout smoke only; cocotb remains functional truth. **Commander** (demoboard) is post-silicon.

## CI notes (GDS workflow)

- **SRAM GDS:** `src/macros/RM_IHPSG13_1P_2048x32_c2_bm_bist.gds` is the PDK macro with illegal Sky130 `prBoundary` layer `(235,4)` stripped (`tools/strip_gds_layers.py`). Pointed from `src/config.json` so TT precheck layer check passes.
- **Gate-level tests:** LibreLane flattens hierarchy; cocotb peeks of `u_eng*` / `u_mem` are RTL-only. GL runs keep pin-level checks.
- **GitHub Pages (viewer job):** Repo → **Settings** → **Pages** → Build and deployment **Source** = **GitHub Actions** (not “Deploy from a branch”). Then re-run the `gds` / `viewer` workflow.

## Not done yet

- Submission write-up (PR-8).
- Richer JSON→image compiler (PR-8).
- Browser Explorer switch-level smoke (manual: load GDS above).

# Setup so far

## Repo

1. Cloned Tiny Tapeout IHP template (`ttihp-verilog-template`, branch `cmos5l`) into this directory.
2. Retargeted remotes: `origin` → `bishamsingh/jane-street-asic-protocol-emulator`, `upstream` → Tiny Tapeout template; merged `origin/main` design hand-off.
3. Cloned `tt-support-tools` into `./tt/` on branch **`ihp-sg13cmos5l`** (gitignored; needed for `--manual-pdk` / `--ihp`).
4. Filled `info.yaml` (title, author, description); generated `src/user_config.json` (gitignored).

## Tooling

1. Installed `uv` and CPython **3.12** (`~/ttsetup/venv`). Homebrew’s Python 3.15 is too new for TT deps.
2. Installed `tt/requirements.txt`, cocotb test deps, and LibreLane **`3.1.0.dev3`**.
3. Env helper: `source ~/ttsetup/env.sh` (PDK `ihp-sg13cmos5l`, Homebrew lib path for cairo).

## Homebrew (as `local-user`)

```bash
sudo -u local-user /opt/homebrew/bin/brew install \
  libpng qhull cairo pkg-config icarus-verilog colima docker
```

## Docker

- Started **Colima as `local-user`** (`colima start`) so this account owns the Docker socket.
- Context: `colima`. Socket: `~/.colima/default/docker.sock`.
- Removed `credsStore: desktop` from `~/.docker/config.json` (Desktop helper missing under Colima); pulled `ghcr.io/librelane/librelane:3.1.0.dev3`.

## PDK

```bash
# From TinyTapeout/tt-gds-action@ihp-cmos5l
curl -sL https://raw.githubusercontent.com/TinyTapeout/tt-gds-action/ihp-cmos5l/install_sg13cmos5l.sh | bash
# installs into $PDK_ROOT (ihp-sg13cmos5l)
```

## Verified

- RTL sim: `cd test && make -B` → pass (Loader / Timing / pin managers / N=4 engines / E2E demo).
- Prefer `python ./tt/tt_tool.py --ihp ...` (not `--pdk`; keeps cairo dylib path).
- **Harden (8×4 + 8 KB SRAM):** Antenna / LVS **Passed** (Magic DRC skipped for SRAM macros, as in the TT CMOS5L SRAM example; Tiny Tapeout precheck uses KLayout). Shared Memory = `RM_IHPSG13_1P_2048x32_c2_bm_bist`. PDN via `librelane_plugin_sram_pdn.py`. Views under `runs/wokwi/final/` (gitignored); preview `docs/harden/tt_um_bishamsingh_proto_emu.png`.
- Top module `tt_um_bishamsingh_proto_emu`; tiles `8x4` in `info.yaml` / `src/user_config.json`.
- KLayout **0.30.12** installed to `~/Applications/klayout.app`; CLI symlink `~/.local/bin/klayout`.

## Soft CPU note

PicoRV32 was explored briefly and removed. The tapeout path is the sequencer + host-loaded protocol image in `DESIGN.md` / `memory.md`.

## Tiny Tapeout Explorer (post-harden)

After GDS exists: open https://gds-explorer.tinytapeout.com/ → **Load Local GDS/OAS** → `runs/wokwi/final/gds/tt_um_bishamsingh_proto_emu.gds`. Prefer PDK **`ihp-sg13cmos5l`** if listed (featured demos often use `ihp-sg13g2`). Switch-level sim on this ~100k-instance design will be very slow — use for layout smoke only; cocotb remains functional truth. **Commander** (demoboard) is post-silicon.

## CI notes (GDS workflow)

- **SRAM GDS:** `src/macros/RM_IHPSG13_1P_2048x32_c2_bm_bist.gds` is the PDK macro with illegal Sky130 `prBoundary` layer `(235,4)` stripped (`tools/strip_gds_layers.py`). Pointed from `src/config.json` so TT precheck layer check passes.
- **Gate-level tests:** LibreLane flattens hierarchy; cocotb peeks of `u_eng*` / `u_mem` are RTL-only. GL runs keep pin-level checks.
- **GitHub Pages (viewer job):** Repo → **Settings** → **Pages** → Build and deployment **Source** = **GitHub Actions** (not “Deploy from a branch”). Then re-run the `gds` / `viewer` workflow.

## Not done yet

- Submission write-up (PR-8).
- Richer JSON→image compiler (PR-8).
- Browser Explorer switch-level smoke (manual: load GDS above).

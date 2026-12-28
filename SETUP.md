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

- RTL sim: `cd test && make -B` → pass.
- Prefer `python ./tt/tt_tool.py --ihp ...` (not `--pdk`; keeps cairo dylib path).
- Local harden succeeded: `python ./tt/tt_tool.py --ihp --harden` → Antenna/LVS/DRC passed; views in `runs/wokwi/final/` (incl. `gds/tt_um_example.gds`).
- KLayout **0.30.12** installed to `~/Applications/klayout.app`; CLI symlink `~/.local/bin/klayout`. Open GDS: `open -a ~/Applications/klayout.app runs/wokwi/final/gds/tt_um_example.gds`.

## Soft CPU (PicoRV32)

- Vendored YosysHQ `picorv32.v` in `src/vendor/`.
- `src/project.v` is a Tiny Tapeout SoC: PicoRV32 + 256 B RAM + host byte-load + GPIO MMIO.
- `info.yaml` tiles set to `8x2`; sources list `project.v` and `vendor/picorv32.v`.
- Pin map: `PROG_EN`/`PROG_WR`/`PROG_RST` on `ui_in[2:0]`; program bytes on `uio_in`; GPIO on `uo_out`.
- Docs: `docs/info.md`.

## Not done yet

- Re-harden after soft CPU (expect longer / denser than 1×1 adder).
- Unique `top_module` name (still `tt_um_example`).
- Grow to `8x4` if 8×2 is tight; UART firmware / protocol programs.

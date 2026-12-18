# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# Development shells, one per chip (x86_64-linux):
#   nix develop .#greyhound   fabric flow (yosys, nextpnr, fasm) + xPack riscv-none-elf GCC + python3/Pillow + make
#                             + mpy-cross 1.27.0 (.mpy v6.3) / mpremote 1.25.0 for the RP2040
#   nix develop .#gf180       gf180 (wafer.space run 1) fabric flow (yosys, nextpnr 3e53a0bf, fasm) + iverilog + GCC
#                             + mpy-cross / mpremote for the RP2040
#   nix develop .#heichips    HeiChips 2025 fabric flow (its own yosys/nextpnr pins) + GCC + iverilog/verilator
#   nix develop .#di-owas     GCC + python3/Pillow + host cc, NEORV32_HOME = pinned public neorv32
#   nix develop .#host        g++ + SDL 1.2 (sdl12-compat) + SDL_mixer 1.2 for the desktop Wolf3D build
# The riscv GCC is the xPack 15.2.0-1 release binary (older xPack 14.2.0-3 lacks Zcmp cm.mva01s).
{
  description = "open-silicon-arcade: games for Greyhound, DI-OWAS and HeiChips, development shells";

  nixConfig = {
    extra-substituters = [
      "https://nix-cache.fossi-foundation.org"
    ];
    extra-trusted-public-keys = [
      "nix-cache.fossi-foundation.org:3+K59iFwXqKsL7BNu6Guy0v+uTlwsxYQxjspXzqLYQs="
    ];
  };

  inputs = {
    # Greyhound fabric flow: the pins of greyhound-ihp-bringup greyhound_v1/user_designs/flake.nix.
    nix-eda.url = "github:fossi-foundation/nix-eda/7.8.0";
    # HeiChips 2025 fabric flow: the pins of heichips25-tapeout user_designs/flake.nix (000939e).
    nix-eda-heichips.url = "github:fossi-foundation/nix-eda/6.0.2";
    # NEORV32 SDK for DI-OWAS images: the commit the DI-OWAS chip checkout pins (v1.13.6-3), identical images.
    neorv32 = {
      url = "github:stnolting/neorv32/90a4c8675de567c67b385cfa7f3441cec13a63cc";
      flake = false;
    };
  };

  outputs =
    {
      self,
      nix-eda,
      nix-eda-heichips,
      neorv32,
    }:
    let
      system = "x86_64-linux";
      lib = nix-eda.inputs.nixpkgs.lib;

      fasmOverlay =
        eda:
        eda.composePythonOverlay (
          pkgs': pkgs: pypkgs': pypkgs:
          let
            callPythonPackage = lib.callPackageWith (pkgs' // pkgs'.python3.pkgs);
          in
          {
            fasm = callPythonPackage ./nix/fasm.nix { };
          }
        );

      # Verbatim from greyhound-ihp-bringup user_designs/flake.nix (same derivation -> same store path).
      greyhoundOverlay = lib.composeManyExtensions [
        (fasmOverlay nix-eda)
        (final: prev: {
          nextpnr = prev.nextpnr.overrideAttrs {
            version = "9691ce8c";
            src = prev.fetchFromGitHub {
              owner = "YosysHQ";
              repo = "nextpnr";
              rev = "9691ce8c43fa49cfa38c68778fdeb14bf7e4ca82";
              hash = "sha256-GK4RJWosdJuQ0fWimOjaKQ2FxklSPP+pO5OOjam9XYM=";
              fetchSubmodules = true;
            };
            cmakeFlags = [
              "-DCURRENT_GIT_VERSION=nextpnr-9691ce8c"
              "-DARCH=generic"
              "-DBUILD_TESTS=ON"
              "-DUSE_OPENMP=ON"
              # `Compatibility with CMake < 3.5 has been removed from CMake.`
              "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"
            ];
          };
        })
      ];

      # gf180 (wafer.space run 1) fabric flow: verbatim from mole99/wsrun1-fpga-bringup user_designs/flake.nix
      # (nix-eda 7.8.0, nextpnr 3e53a0bf with the FABulous bel.v3 format).
      gf180Overlay = lib.composeManyExtensions [
        (fasmOverlay nix-eda)
        (final: prev: {
          nextpnr = prev.nextpnr.overrideAttrs {
            version = "3e53a0bf";
            src = prev.fetchFromGitHub {
              owner = "YosysHQ";
              repo = "nextpnr";
              rev = "3e53a0bf44d13c0de603dd089a323ea85d67d4ef";
              hash = "sha256-zxdd0D2/YamP9djRsb613ktPofxbBUNS0jK0iZdtPhU=";
              fetchSubmodules = true;
            };
            cmakeFlags = [
              "-DCURRENT_GIT_VERSION=nextpnr-3e53a0bf"
              "-DARCH=generic"
              "-DBUILD_TESTS=ON"
              "-DUSE_OPENMP=ON"
              # `Compatibility with CMake < 3.5 has been removed from CMake.`
              "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"
            ];
          };
        })
      ];

      # Verbatim from heichips25-tapeout user_designs/flake.nix (mole99 yosys + nextpnr forks).
      heichipsOverlay = lib.composeManyExtensions [
        (fasmOverlay nix-eda-heichips)
        (final: prev: {
          nextpnr = prev.nextpnr.overrideAttrs {
            version = "87f8f83b";
            src = prev.fetchFromGitHub {
              owner = "mole99";
              repo = "nextpnr";
              rev = "87f8f83ba44a380ca502a726dbaf7040a12931ab";
              hash = "sha256-7QCpZI6Pje92howE/x0fHguaQLefM1VQJma1RMXgXzw=";
              fetchSubmodules = true;
            };
            cmakeFlags = [
              "-DCURRENT_GIT_VERSION=nextpnr-0e66c0ce"
              "-DARCH=generic"
              "-DBUILD_TESTS=ON"
              "-DUSE_OPENMP=ON"
              # `Compatibility with CMake < 3.5 has been removed from CMake.`
              "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"
            ];
          };
        })
        (final: prev: {
          yosys = prev.yosys.overrideAttrs {
            version = "2231c860";
            src = prev.fetchGitHubSnapshot {
              owner = "mole99";
              repo = "yosys";
              rev = "2231c860ec7afd8eef9ba97231c3a10950469e95";
              hash = "sha256-OwLoMsdEmTvlrD7q7yU/rkLzX6h4GGB98OKzfRFFW/0=";
              add-gitcommit = true;
            };
          };
        })
      ];

      pkgs = import nix-eda.inputs.nixpkgs {
        inherit system;
        overlays = [
          nix-eda.overlays.default
          greyhoundOverlay
        ];
      };
      pkgsGf180 = import nix-eda.inputs.nixpkgs {
        inherit system;
        overlays = [
          nix-eda.overlays.default
          gf180Overlay
        ];
      };
      pkgsHeichips = import nix-eda-heichips.inputs.nixpkgs {
        inherit system;
        overlays = [
          nix-eda-heichips.overlays.default
          heichipsOverlay
        ];
      };

      riscvGcc = pkgs.callPackage ./nix/xpack-riscv-none-elf-gcc.nix { };
      python = pkgs.python3.withPackages (ps: [
        ps.fasm
        ps.pillow
      ]);
      pythonHeichips = pkgsHeichips.python3.withPackages (ps: [ ps.fasm ]);
      pythonGf180 = pkgsGf180.python3.withPackages (ps: [ ps.fasm ]);
      # NEORV32 SDK with its host tool image_gen prebuilt (sw/common/common.mk builds it inside NEORV32_HOME,
      # which is read-only in the store; same command as common.mk's CC_HOST rule).
      neorv32Sdk = pkgs.stdenv.mkDerivation {
        pname = "neorv32-sdk";
        version = "1.13.6-3-g90a4c867";
        src = neorv32;
        dontConfigure = true;
        buildPhase = "gcc -Wall -O -g sw/image_gen/image_gen.c -o sw/image_gen/image_gen";
        installPhase = "cp -r . $out";
        dontStrip = true;
      };
      # Pico tools for sdk/pico.mk: mpy-cross from the MicroPython 1.27.0 source in nixpkgs (.mpy v6.3, the
      # 1.23 .. 1.29 range pico.mk accepts; nixpkgs' micropython package has no mpy-cross) + mpremote 1.25.0.
      mpyCross = pkgs.stdenv.mkDerivation {
        pname = "mpy-cross";
        inherit (pkgs.micropython) version src;
        nativeBuildInputs = [ pkgs.python3 ];
        dontConfigure = true;
        buildPhase = "make -C mpy-cross";
        installPhase = "install -Dm755 mpy-cross/build/mpy-cross $out/bin/mpy-cross";
      };
      # firmware builds: data fetch (tools/fetch_wad.sh, fetch_freedoom.sh) + image packing
      fwTools = [
        pkgs.gnumake
        pkgs.curl
        pkgs.p7zip
        pkgs.unzip
        pkgs.xz
        pkgs.gnutar
      ];
    in
    {
      packages.${system} = {
        riscv-none-elf-gcc = riscvGcc;
        inherit (pkgs) yosys nextpnr;
      };

      devShells.${system} = rec {
        greyhound = pkgs.mkShell {
          packages = [
            pkgs.yosys
            pkgs.nextpnr
            python
            riscvGcc
            mpyCross
            pkgs.mpremote
          ]
          ++ fwTools;
        };
        gf180 = pkgsGf180.mkShell {
          packages = [
            pkgsGf180.yosys
            pkgsGf180.nextpnr
            pythonGf180
            pkgsGf180.iverilog
            riscvGcc
            mpyCross
            pkgs.mpremote
          ]
          ++ fwTools;
        };
        heichips = pkgsHeichips.mkShell {
          packages = [
            pkgsHeichips.yosys
            pkgsHeichips.nextpnr
            pythonHeichips
            pkgsHeichips.iverilog
            pkgsHeichips.verilator
            riscvGcc
          ]
          ++ fwTools;
        };
        di-owas = pkgs.mkShell {
          packages = [
            python
            riscvGcc
          ]
          ++ fwTools;
          shellHook = ''
            export NEORV32_HOME=${neorv32Sdk}
          '';
        };
        host = pkgs.mkShell {
          packages = [
            pkgs.SDL
            pkgs.SDL_mixer
            pkgs.pkg-config
            pkgs.gnumake
          ];
        };
        default = greyhound;
      };
    };
}

# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# xPack GNU RISC-V Embedded GCC: the release binary the reference images were built with (same compiler, newlib
# and multilibs -> byte-identical firmware). Only the ELF interpreter / rpath are patched for Nix.
{
  lib,
  stdenv,
  fetchurl,
  autoPatchelfHook,
  zlib,
  ncurses,
  expat,
  xz,
}:
stdenv.mkDerivation rec {
  pname = "xpack-riscv-none-elf-gcc";
  version = "15.2.0-1";

  src = fetchurl {
    url = "https://github.com/xpack-dev-tools/riscv-none-elf-gcc-xpack/releases/download/v${version}/xpack-riscv-none-elf-gcc-${version}-linux-x64.tar.gz";
    hash = "sha256-qqqAYMkUhRo+XuG6gsw9b4CXL5BjigXG6COjdVejN1g=";
  };

  nativeBuildInputs = [ autoPatchelfHook ];
  buildInputs = [
    stdenv.cc.cc.lib
    zlib
    ncurses
    expat
    xz
  ];
  # gdb's optional Python support links a libpython the release ships in lib/; the rest is self-contained.
  autoPatchelfIgnoreMissingDeps = [ "libpython3*" ];

  dontConfigure = true;
  dontBuild = true;
  dontStrip = true;

  installPhase = ''
    runHook preInstall
    mkdir -p $out
    cp -r . $out/
    runHook postInstall
  '';

  meta = {
    description = "xPack GNU RISC-V Embedded GCC (riscv-none-elf), release binary";
    homepage = "https://xpack-dev-tools.github.io/riscv-none-elf-gcc-xpack/";
    license = lib.licenses.gpl3Plus;
    platforms = [ "x86_64-linux" ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
}

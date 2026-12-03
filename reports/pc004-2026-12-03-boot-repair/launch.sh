#!/bin/sh
# Run from any directory; temporary guest writes are discarded on exit.
set -eu
cd "$(dirname "$0")"
exec qemu-system-i386 -machine pc -accel tcg -m 16 \
  -drive file=repaired.img,format=raw,if=none,id=disk,snapshot=on \
  -device ide-hd,drive=disk,cyls=280,heads=16,secs=32,lcyls=70,lheads=64,lsecs=32,bios-chs-trans=none \
  -boot c -nic none

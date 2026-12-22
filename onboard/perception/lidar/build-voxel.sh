#!/bin/bash
set -eu
src=$(cd "$(dirname "$0")" && pwd)
dest=$(realpath "${1:?output path for voxel_reader}")
tmp=$(mktemp -d)
trap 'rm -f "$tmp/voxel.c" "$tmp/voxel.h"; rmdir "$tmp"' EXIT
cd "$tmp"
export LD_LIBRARY_PATH=/usr/local/lib
/usr/local/bin/idlc "$src/voxel.idl"
gcc -O2 -Wall -I. -I/usr/local/include "$src/voxel_reader.c" voxel.c -L/usr/local/lib -lddsc -o "$dest"

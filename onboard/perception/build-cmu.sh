#!/usr/bin/env bash
# Build the unchanged CMU stream wrapper used by the existing navigation baseline.
set -euo pipefail
header=$(realpath "$1")
wrapper=$(realpath "$2")
output=$(realpath -m "$3")
printf '%s  %s\n' fbe94bfd86d6fa2d2c7633e06495d2ba4fc61405669e1f341ae0c705a09954f2 "$header" | sha256sum -c -
printf '%s  %s\n' 922a5e1cf58bc6d50d96206c3c9b5bdc3a5cac85fd12dc6c93914cd47337f34e "$wrapper" | sha256sum -c -
if pkg-config --exists pcl_filters pcl_common; then
    read -r -a pcl_flags <<< "$(pkg-config --cflags --libs pcl_filters pcl_common)"
else
    test -r /usr/include/pcl-1.10/pcl/pcl_config.h
    pcl_flags=(-I/usr/include/pcl-1.10 -I/usr/include/eigen3 -lpcl_filters -lpcl_common)
fi
mkdir -p "$(dirname "$output")"
"${CXX:-g++}" -std=c++17 -O3 -I"$(dirname "$header")" "$wrapper" -o "$output" "${pcl_flags[@]}"
sha256sum "$header" "$wrapper" "$output"
ldd "$output"

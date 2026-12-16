#!/bin/bash
# A Blender program on Linux without installing one: Ubuntu 26.04's Blender package (5.0.1, with
# OpenVDB) and everything it needs, unpacked into one folder and run with that release's own
# loader, so it works on an older Ubuntu too. Nothing outside the folder is touched.
#
#     tools/testing/ubuntu_blender.sh /tmp/blender50          # about 1.3 GB, a few minutes
#     /tmp/blender50/blender --version
#     xvfb-run -a -s "-screen 0 1280x800x24" /tmp/blender50/blender --factory-startup --python tests/test_volume.py
#
# For the tests that need Blender itself rather than the bpy module (test_volume needs OpenVDB,
# which the bpy module lacks). It needs apt, dpkg-deb and archive.ubuntu.com; windowed tests need
# xvfb-run. Background GPU (gpu.init) needs Blender 5.2, so test_cli_render still skips with it.
# Ubuntu's Cycles renders no volumes (it is built without NanoVDB): test_volume notes that.
set -euo pipefail
OUT=$(realpath -m "${1:?usage: ubuntu_blender.sh <folder>}")
RELEASE=${UBUNTU_RELEASE:-resolute}
A=$OUT/apt
P=$OUT/root
mkdir -p "$A"/etc/apt/{sources.list.d,apt.conf.d,preferences.d,trusted.gpg.d} "$A"/var/lib/apt/lists/partial \
         "$A"/var/cache/apt/archives/partial "$A"/var/lib/dpkg "$P"
touch "$A"/var/lib/dpkg/status
echo "deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu $RELEASE main universe" \
  > "$A"/etc/apt/sources.list
cat > "$A"/apt.conf <<EOF
Dir "$A/";
Dir::State::status "$A/var/lib/dpkg/status";
APT::Architecture "amd64";
APT::Install-Recommends "false";
EOF
export APT_CONFIG=$A/apt.conf
apt-get update -qq
apt-get install --download-only -y -qq -o Debug::NoLocking=1 blender python3-numpy python3-openvdb
for deb in "$A"/var/cache/apt/archives/*.deb; do
  dpkg-deb -x "$deb" "$P" 2>/dev/null || true
done
# links to /etc/... are unpacked as files by some sandboxes: put the real sitecustomize back
PY=$(ls -d "$P"/usr/lib/python3.* | head -1)
[ -f "$P/etc/$(basename "$PY")/sitecustomize.py" ] && cp "$P/etc/$(basename "$PY")/sitecustomize.py" "$PY/sitecustomize.py"
L='$P/usr/lib/x86_64-linux-gnu'
cat > "$OUT"/blender <<EOF
#!/bin/bash
# Blender from Ubuntu $RELEASE's packages, run with that release's own loader and libraries
P=$P
L=$L
export BLENDER_SYSTEM_RESOURCES=\$P/usr/lib/blender
export LIBGL_DRIVERS_PATH=\$L/dri
export __GLX_VENDOR_LIBRARY_NAME=mesa
export __EGL_VENDOR_LIBRARY_DIRS=\$P/usr/share/glvnd/egl_vendor.d
export PYTHONHOME=\$P/usr
export BLENDER=\${BLENDER:-$OUT/blender}        # tests that start another Blender start this launcher
export XDG_RUNTIME_DIR=\${XDG_RUNTIME_DIR:-$OUT/xdg}
mkdir -p "\$XDG_RUNTIME_DIR" && chmod 700 "\$XDG_RUNTIME_DIR"
exec \$L/ld-linux-x86-64.so.2 --library-path \$L:\$L/pulseaudio:\$L/openblas-pthread:\$L/blas:\$L/lapack:\$P/usr/lib \\
  \$P/usr/bin/blender --python-use-system-env "\$@"
EOF
chmod +x "$OUT"/blender
rm -rf "$A"/var/cache/apt/archives/*.deb
"$OUT"/blender --version | head -1

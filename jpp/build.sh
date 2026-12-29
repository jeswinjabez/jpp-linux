#!/bin/sh
# Builds jpp_<version>_all.deb from src/ and packaging/.
set -e
cd "$(dirname "$0")"
VERSION=$(sed -n 's/^Version: //p' packaging/DEBIAN/control)
STAGE=$(mktemp -d)
cp -a packaging/. "$STAGE/"
mkdir -p "$STAGE/usr/lib/jpp"
cp -a src/run.py src/jpp "$STAGE/usr/lib/jpp/"
find "$STAGE" -name __pycache__ -prune -exec rm -rf {} +
find "$STAGE" -type d -exec chmod 755 {} +
find "$STAGE/usr/lib/jpp" -type f -exec chmod 644 {} +
chmod 755 "$STAGE/usr/bin/j++" "$STAGE/DEBIAN/postrm" "$STAGE/DEBIAN/prerm"
chmod 644 "$STAGE/etc/profile.d/jpp-login.sh" "$STAGE/DEBIAN/control" "$STAGE/DEBIAN/conffiles"
mkdir -p dist
dpkg-deb --root-owner-group --build "$STAGE" "dist/jpp_${VERSION}_all.deb"
rm -rf "$STAGE"
echo "Built dist/jpp_${VERSION}_all.deb"

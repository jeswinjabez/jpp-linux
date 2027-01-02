#!/bin/sh
# Builds jpp_<version>_all.deb from src/ and packaging/.
set -e
cd "$(dirname "$0")"
VERSION=$(sed -n 's/^Version: //p' packaging/DEBIAN/control)
STAGE=$(mktemp -d)
cp -a packaging/. "$STAGE/"
mkdir -p "$STAGE/usr/lib/jpp"
cp -a src/run.py src/jpp "$STAGE/usr/lib/jpp/"
cp CHANGELOG.md "$STAGE/usr/lib/jpp/jpp/"
mkdir -p "$STAGE/usr/share/man/man1"
(cd "$STAGE/usr/lib/jpp" && python3 -B -m jpp.manual) | gzip -9n > "$STAGE/usr/share/man/man1/j++.1.gz"
gzip -9nc CHANGELOG.md > "$STAGE/usr/share/doc/jpp/changelog.gz"
find "$STAGE" -name __pycache__ -prune -exec rm -rf {} +
find "$STAGE" -type d -exec chmod 755 {} +
find "$STAGE/usr/lib/jpp" -type f -exec chmod 644 {} +
find "$STAGE/usr/share" -type f -exec chmod 644 {} +
chmod 755 "$STAGE/usr/bin/j++" "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/postrm" "$STAGE/DEBIAN/prerm"
chmod 644 "$STAGE/etc/profile.d/jpp-login.sh" "$STAGE/DEBIAN/control" "$STAGE/DEBIAN/conffiles"
SIZE=$(du -sk --apparent-size --exclude=DEBIAN "$STAGE" | cut -f1)
sed -i "s/^Architecture: .*/&\nInstalled-Size: $SIZE/" "$STAGE/DEBIAN/control"
mkdir -p dist
dpkg-deb -Zxz --root-owner-group --build "$STAGE" "dist/jpp_${VERSION}_all.deb"
rm -rf "$STAGE"
echo "Built dist/jpp_${VERSION}_all.deb"

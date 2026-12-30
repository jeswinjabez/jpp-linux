#!/bin/sh
# Makes the page that "apt install j++" gets its packages from: a small package repository for Debian.
#
#   sh make.sh DEBS OUT ADDRESS
#   DEBS: a folder with the finished jpp_*_all.deb files     OUT: an empty folder for the page
#   ADDRESS: where the page will be, like https://name.github.io/jpp-linux
#
# It signs with the only secret key that gpg knows (GNUPGHOME). The secret key itself never goes into OUT.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
debs=$(cd "$1" && pwd); address=${3%/}
mkdir -p "$2"; out=$(cd "$2" && pwd)
[ -z "$(ls -A "$out")" ] || { echo "$out isn't empty."; exit 1; }
ls "$debs"/jpp_*_all.deb > /dev/null 2>&1 || { echo "There is no jpp_..._all.deb in $debs. Attach the file to a release first."; exit 1; }
keys=$(gpg --batch --list-secret-keys --with-colons | grep -c '^sec:' || true)
[ "$keys" = 1 ] || { echo "gpg should know exactly one secret key here, but it knows $keys."; exit 1; }
key=$(gpg --batch --list-secret-keys --with-colons | sed -n 's/^fpr:*\([0-9A-F]*\):$/\1/p' | head -1)

mkdir -p "$out/pool" "$out/dists/stable/main"
cp "$debs"/jpp_*_all.deb "$out/pool/"
cd "$out"
# j++ is the same file on every kind of computer, but apt asks for the list of its own kind.
for arch in all amd64 arm64 armhf i386 ppc64el riscv64 s390x; do
    mkdir -p "dists/stable/main/binary-$arch"
    dpkg-scanpackages --multiversion pool > "dists/stable/main/binary-$arch/Packages" 2> /dev/null
    gzip -9 -n -k "dists/stable/main/binary-$arch/Packages"
done
{
    echo "Origin: j++"
    echo "Label: j++"
    echo "Suite: stable"
    echo "Codename: stable"
    echo "Date: $(LC_ALL=C date -u '+%a, %d %b %Y %H:%M:%S UTC')"
    echo "Architectures: all amd64 arm64 armhf i386 ppc64el riscv64 s390x"
    echo "Components: main"
    echo "Description: j++, a plain-English home screen for Debian servers"
    echo "SHA256:"
    (cd dists/stable && find main -type f | sort | while read -r f; do echo " $(sha256sum "$f" | cut -d' ' -f1) $(stat -c %s "$f") $f"; done)
} > Release.new
mv Release.new dists/stable/Release
gpg --batch --yes --local-user "$key" --clearsign -o dists/stable/InRelease dists/stable/Release
gpg --batch --yes --local-user "$key" --armor --detach-sign -o dists/stable/Release.gpg dists/stable/Release
gpg --batch --armor --export "$key" > jpp.asc
version=$(sed -n 's/^Version: //p' dists/stable/main/binary-all/Packages | sort -V | tail -1)
print=$(echo "$key" | sed 's/..../& /g; s/ $//')
sed -e "s|@ADDRESS@|$address|g" -e "s|@VERSION@|$version|g" -e "s|@KEY@|$print|g" "$here/index.html" > index.html
touch .nojekyll
if grep -rlq "PRIVATE KEY" .; then echo "A secret key is in $out. Nothing may be published."; exit 1; fi
echo "Made the page for j++ $version in $out, signed with $print"

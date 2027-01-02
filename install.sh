#!/bin/sh
# Installs the newest j++ from its releases, or brings an older one up to date:
#
#   wget -nv -O- https://raw.githubusercontent.com/jeswinjabez/jplusplus/main/install.sh | sh
#
# It downloads one package from GitHub and gives it to apt. Nothing else is changed. Remove it with: sudo apt remove jpp
set -eu
REPO=https://github.com/jeswinjabez/jplusplus

say() { printf '%s\n' "$*"; }
stop() { printf '\n%s\n' "$*" >&2; exit 1; }

where_it_goes_on() {          # the address that "latest release" leads to
    if command -v wget > /dev/null; then
        LC_ALL=C wget --spider -S --max-redirect=0 "$1" 2>&1 | sed -n 's/^ *[Ll]ocation: *\([^ ]*\).*/\1/p' | head -n 1 | tr -d '\r'
    else
        curl -sSI "$1" | sed -n 's/^[Ll]ocation: *//p' | head -n 1 | tr -d '\r'
    fi
}

download() {
    if command -v wget > /dev/null; then wget -q -O "$2" "$1"; else curl -fL -o "$2" "$1"; fi
}

# All of it is one function, so half a download never does anything.
main() {
    [ "$(uname -s)" = Linux ] || stop "j++ runs on Linux. On a Mac, use it in a virtual machine with Debian 13."
    command -v apt-get > /dev/null && command -v dpkg > /dev/null || stop "j++ needs Debian 12 or 13. This Linux doesn't use apt."
    command -v wget > /dev/null || command -v curl > /dev/null || stop "This needs wget. Type: sudo apt install wget"

    system=$(. /etc/os-release && printf '%s' "${PRETTY_NAME:-this Linux}")
    case $(. /etc/os-release && printf '%s' "${ID:-}") in
        debian) ;;
        *) say "This is $system. j++ is made for Debian 12 and 13 and was only tested there, so some jobs may not work here." ;;
    esac

    if [ "$(id -u)" = 0 ]; then
        admin=
    elif command -v sudo > /dev/null; then
        admin=sudo
    else
        stop "This needs admin rights, and sudo isn't on this server. Type  su -  and the password of root, then this line again, without the words sudo in it."
    fi

    page=$(where_it_goes_on "$REPO/releases/latest")
    case $page in */releases/latest) page=$(where_it_goes_on "$page") ;; esac          # the repository has got a new name
    version=${page##*/tag/v}
    case $version in
        "" | *[!0-9.]*) stop "I couldn't find the newest version at $REPO/releases. Is this computer on the internet?" ;;
    esac

    here=$(dpkg-query -W -f '${db:Status-Abbrev}${Version}' jpp 2> /dev/null || true)
    here=${here#ii }
    if [ -n "$here" ] && dpkg --compare-versions "$here" ge "$version" 2> /dev/null; then
        say "j++ $here is here already, and there is nothing newer. Start it with: j++"
        return
    fi

    say "Getting j++ $version. apt may ask for your password."
    dir=$(mktemp -d)
    trap 'rm -rf "$dir"' EXIT
    chmod 755 "$dir"
    file=jpp_${version}_all.deb
    download "$REPO/releases/download/v$version/$file" "$dir/$file" || stop "The download didn't work. Try again in a moment, or get the file from $REPO/releases"

    $admin apt-get update -q < /dev/null || say "Some package lists couldn't be renewed. Going on with the ones that are here."
    python=$(apt-cache policy python3 | sed -n 's/^ *Candidate: *//p')
    dpkg --compare-versions "${python:-0}" ge 3.11 || stop "j++ needs Python 3.11 or newer, and $system has ${python:-none}. Debian 12 and 13 have it."
    $admin env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "$dir/$file" < /dev/null || stop "apt couldn't install j++. The reason stands above."
    say ""
    say "j++ $version is installed. Start it with: j++"
}

main

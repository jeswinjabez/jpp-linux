# Opens j++ when you log in. Off by default.
# Turn it on:  sudo mkdir -p /etc/jpp && sudo touch /etc/jpp/autostart
# Turn it off: sudo rm /etc/jpp/autostart
if [ -f /etc/jpp/autostart ] && [ -x /usr/bin/j++ ] && [ -z "$JPP_LMODE" ] && [ -z "$JPP_RUNNING" ] && [ -t 0 ] && [ -t 1 ]; then
    case $- in
        *i*) /usr/bin/j++ ;;
    esac
fi

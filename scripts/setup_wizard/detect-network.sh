#!/usr/bin/env bash
# Prints what this computer knows about its home or school network, one
# KEY=VALUE per line, for `docker run --env-file`. The setup wizard runs in a
# container and cannot see the host's network itself, so the launcher runs
# this first (scripts/setup-gui-common.sh).
#
#   HOST_LAN_IP         this computer's address on the network
#   HOST_LAN_PREFIX     the network's size (24 for 255.255.255.0)
#   HOST_GATEWAY        the router
#   HOST_DHCP           yes: the router hands out this address and may change
#                       it; no: set by hand; unknown
#   HOST_DNS            the DNS servers this computer uses, comma separated
#   HOST_SEARCH_DOMAIN  the domain the router gives its computers (often lan,
#                       home or a name like attlocal.net)
#   HOST_SHORTNAME      this computer's own short name
#
# Reads only. Sends nothing anywhere and changes nothing. Every value may be
# empty; the wizard then asks rather than guesses.
set -u

out() { printf '%s=%s\n' "$1" "$2"; }

iface="" ip="" prefix="" gw="" dhcp="unknown" dns="" search="" short=""

if [[ "$(uname)" == "Darwin" ]]; then
  route_out=$(route -n get default 2>/dev/null || true)
  gw=$(awk '/gateway:/{print $2}' <<<"$route_out")
  iface=$(awk '/interface:/{print $2}' <<<"$route_out")
  [[ -n "$iface" ]] && ip=$(ipconfig getifaddr "$iface" 2>/dev/null || true)
  if [[ -n "$iface" ]]; then
    mask=$(ipconfig getoption "$iface" subnet_mask 2>/dev/null || true)
    if [[ "$mask" =~ ^[0-9.]+$ ]]; then
      prefix=0
      IFS=. read -r a b c d <<<"$mask"
      for o in $a $b $c $d; do
        while (( o > 0 )); do prefix=$(( prefix + (o & 1) )); o=$(( o >> 1 )); done
      done
    fi
    # A DHCP lease exists only when the router handed out the address.
    if ipconfig getpacket "$iface" 2>/dev/null | grep -q "yiaddr"; then dhcp="yes"; else dhcp="no"; fi
  fi
  scutil_out=$(scutil --dns 2>/dev/null || true)
  dns=$(awk '/nameserver\[[0-9]+\]/{print $3}' <<<"$scutil_out" | awk '!seen[$0]++' | head -3 | paste -sd, -)
  search=$(awk '/search domain\[0\]/{print $4; exit}' <<<"$scutil_out")
  [[ -z "$search" ]] && search=$(awk '/^ *domain *:/{print $3; exit}' <<<"$scutil_out")
  short=$(scutil --get LocalHostName 2>/dev/null || hostname -s 2>/dev/null || true)
elif command -v ip >/dev/null 2>&1; then
  def=$(ip -4 route show default 2>/dev/null | head -1)
  gw=$(awk '{for(i=1;i<=NF;i++) if($i=="via") print $(i+1)}' <<<"$def")
  iface=$(awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' <<<"$def")
  if [[ -n "$iface" ]]; then
    addr=$(ip -4 -o addr show dev "$iface" scope global 2>/dev/null | head -1)
    cidr=$(awk '{print $4}' <<<"$addr")
    ip=${cidr%/*}; prefix=${cidr#*/}
    [[ "$cidr" == "$prefix" ]] && prefix=""
    if grep -q "dynamic" <<<"$addr"; then dhcp="yes"; elif [[ -n "$addr" ]]; then dhcp="no"; fi
  fi
  # systemd-resolved answers on 127.0.0.53; ask it which servers it really uses.
  if command -v resolvectl >/dev/null 2>&1 && [[ -n "$iface" ]]; then
    dns=$(resolvectl dns "$iface" 2>/dev/null | sed 's/^[^:]*: *//' | tr ' ' '\n' | grep -v '^$' | head -3 | paste -sd, -)
    search=$(resolvectl domain "$iface" 2>/dev/null | sed 's/^[^:]*: *//' | tr ' ' '\n' | grep -v '^~' | grep -v '^$' | head -1)
  fi
  if [[ -z "$dns" && -r /etc/resolv.conf ]]; then
    dns=$(awk '/^nameserver/{print $2}' /etc/resolv.conf | grep -v '^127\.' | head -3 | paste -sd, -)
  fi
  if [[ -z "$search" && -r /etc/resolv.conf ]]; then
    search=$(awk '/^(search|domain)/{print $2; exit}' /etc/resolv.conf)
  fi
  short=$(hostname -s 2>/dev/null || hostname 2>/dev/null || true)
fi

out HOST_LAN_IP "$ip"
out HOST_LAN_PREFIX "$prefix"
out HOST_GATEWAY "$gw"
out HOST_DHCP "$dhcp"
out HOST_DNS "$dns"
out HOST_SEARCH_DOMAIN "$search"
out HOST_SHORTNAME "$short"

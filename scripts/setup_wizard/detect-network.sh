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
#   HOST_LINKS          every connection with an address, separated by ";",
#                       each "iface|kind|ip|prefix|speed_mbps|band_ghz|wifi_gen|signal_dbm|default"
#                       kind is wired, wifi or other; band 2.4, 5 or 6;
#                       wifi_gen 4, 5, 6, 6E or 7 (802.11n, ac, ax, ax at 6 GHz,
#                       be); empty when not known; default is 1 for the
#                       connection the computer uses to reach the router.
#
# Reads only. Sends nothing anywhere and changes nothing. Every value may be
# empty; the wizard then asks rather than guesses.
set -u

out() { printf '%s=%s\n' "$1" "$2"; }

iface="" ip="" prefix="" gw="" dhcp="unknown" dns="" search="" short=""

links=""
add_link() { # iface kind ip prefix speed band gen signal
  local d=0; [[ "$1" == "$iface" ]] && d=1
  links="${links:+$links;}$1|$2|$3|$4|$5|$6|$7|$8|$d"
}
gen_from_phy() { # 802.11 mode text, then frequency band
  # macOS says "802.11ax"; Linux iw says "HE-MCS", "VHT-MCS", "EHT-MCS", or
  # a bare "MCS" for 802.11n.
  case "$1" in
    *802.11be*|*EHT-*) echo 7;;
    *802.11ax*|*HE-*) [[ "$2" == "6" ]] && echo 6E || echo 6;;
    *802.11ac*|*VHT-*) echo 5;;
    *802.11n*|*" MCS "*) echo 4;;
    *) echo "";;
  esac
}
band_from_mhz() { local f=${1%%.*}; [[ -z "$f" ]] && return; if (( f >= 5925 )); then echo 6; elif (( f >= 4900 )); then echo 5; elif (( f >= 2400 )); then echo 2.4; fi; }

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

  # Every hardware port with an address: Wi-Fi, Ethernet (any speed), USB or
  # Thunderbolt adapters. The bridge between Macs is not a home network.
  current_port=""
  while IFS= read -r line; do
    case "$line" in
      "Hardware Port: "*) current_port=${line#Hardware Port: };;
      "Device: "*)
        dev=${line#Device: }
        [[ "$current_port" == *Bridge* ]] && continue
        lip=$(ipconfig getifaddr "$dev" 2>/dev/null || true)
        [[ -z "$lip" ]] && continue
        lmask=$(ipconfig getoption "$dev" subnet_mask 2>/dev/null || true)
        lpre=""
        if [[ "$lmask" =~ ^[0-9.]+$ ]]; then
          lpre=0; IFS=. read -r a b c d <<<"$lmask"
          for o in $a $b $c $d; do while (( o > 0 )); do lpre=$(( lpre + (o & 1) )); o=$(( o >> 1 )); done; done
        fi
        if [[ "$current_port" == *Wi-Fi* || "$current_port" == *AirPort* ]]; then
          sp=$(system_profiler SPAirPortDataType 2>/dev/null | awk '/Current Network Information:/{f=1} f' || true)
          phy=$(awk -F': ' '/PHY Mode:/{print $2; exit}' <<<"$sp")
          chan=$(awk -F': ' '/Channel:/{print $2; exit}' <<<"$sp")
          band=""; [[ "$chan" == *2GHz* ]] && band=2.4; [[ "$chan" == *5GHz* ]] && band=5; [[ "$chan" == *6GHz* ]] && band=6
          sig=$(awk -F': ' '/Signal \/ Noise:/{print $2; exit}' <<<"$sp" | awk '{print $1}')
          rate=$(awk -F': ' '/Transmit Rate:/{print $2; exit}' <<<"$sp" | awk '{print $1}')
          add_link "$dev" wifi "$lip" "$lpre" "$rate" "$band" "$(gen_from_phy "$phy" "$band")" "$sig"
        else
          media=$(ifconfig "$dev" 2>/dev/null | awk -F': ' '/media:/{print $2; exit}')
          speed=""
          case "$media" in
            *10Gbase*|*10GBase*) speed=10000;; *5Gbase*|*5GBase*|*5000base*) speed=5000;;
            *2500base*|*2500Base*) speed=2500;; *1000base*) speed=1000;; *100base*) speed=100;; *10base*) speed=10;;
          esac
          kind=wired; [[ "$current_port" == *iPhone* || "$current_port" == *Bluetooth* ]] && kind=other
          add_link "$dev" "$kind" "$lip" "$lpre" "$speed" "" "" ""
        fi;;
    esac
  done < <(networksetup -listallhardwareports 2>/dev/null || true)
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

  # Every network device with an address. Containers, bridges and VPNs are
  # not how a tablet reaches this computer, so they are left out.
  SYSNET=${BEDE_SYS_NET:-/sys/class/net}
  for path in "$SYSNET"/*; do
    dev=${path##*/}
    case "$dev" in lo|docker*|br-*|veth*|virbr*|tun*|tap*|wg*|tailscale*|zt*|cni*|flannel*|vmnet*) continue;; esac
    a=$(ip -4 -o addr show dev "$dev" scope global 2>/dev/null | head -1)
    c=$(awk '{print $4}' <<<"$a"); [[ -z "$c" ]] && continue
    lip=${c%/*}; lpre=${c#*/}
    if [[ -e "$path/wireless" || -e "$path/phy80211" ]]; then
      lk=$(iw dev "$dev" link 2>/dev/null || true)
      freq=$(awk '/freq:/{print $2; exit}' <<<"$lk")
      band=$(band_from_mhz "$freq")
      sig=$(awk '/signal:/{print $2; exit}' <<<"$lk")
      txl=$(grep -m1 'tx bitrate:' <<<"$lk" || true)
      rate=$(awk '{print $3; exit}' <<<"$txl"); rate=${rate%%.*}
      add_link "$dev" wifi "$lip" "$lpre" "$rate" "$band" "$(gen_from_phy "$txl" "$band")" "$sig"
    else
      speed=$(cat "$path/speed" 2>/dev/null || true)
      [[ "$speed" =~ ^[0-9]+$ ]] || speed=""
      kind=wired; [[ -e "$path/device" ]] || kind=other
      add_link "$dev" "$kind" "$lip" "$lpre" "$speed" "" "" ""
    fi
  done
fi

out HOST_LAN_IP "$ip"
out HOST_LAN_PREFIX "$prefix"
out HOST_GATEWAY "$gw"
out HOST_DHCP "$dhcp"
out HOST_DNS "$dns"
out HOST_SEARCH_DOMAIN "$search"
out HOST_SHORTNAME "$short"
out HOST_LINKS "$links"

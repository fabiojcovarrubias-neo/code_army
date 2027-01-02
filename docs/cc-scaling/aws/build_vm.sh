#!/usr/bin/env bash
# Builds the test VM, on a stock Ubuntu Server 24.04 image (x86-64): run it once, without arguments. Not run yet.
# The VM switches itself off, without help from outside, from the first minute of this script on:
#   - 5 minutes after its last command, or this build, ended or failed;
#   - when a command has used under 1% of one processor for 10 minutes: it is stuck;
#   - within 1 hour of starting in any case, and sooner on 32 processors or more, so that one start costs under $1.
# A run shortens its own limit by writing seconds since boot, as root, to /run/ptm/life.
# Needs outbound ports 80 (Ubuntu's signed packages) and 443; 443 is enough afterwards.
# It gets no background updates: one in progress can delay a switch-off by half an hour. Build it again to update the test tools.
# It installs tools only: no project file, no skill and no credential. The skills travel with each run, so a
# run always uses the version on the computer that started it.
# Ubuntu 24.04 because it brings Python 3.12, git and the AWS agent (a snap) in the stock image.
set -euo pipefail

install_switch_off() {  # counts seconds since boot, so a clock change cannot fool it; reads the size at every check
  mkdir -p /opt/ptm/bin /run/ptm
  cat > /opt/ptm/bin/watch <<'WATCH'
#!/usr/bin/env bash
set -u
idle_s=300
stuck_s=600
cpu_s=80000  # processor-seconds that cost under $1 on c7i
stop_s=150   # what a stop may take, and what AWS bills before the clock starts
life_s=$(( 3600 - stop_s ))
paid_s=$(( cpu_s / $(nproc) - stop_s ))
(( paid_s < life_s )) && life_s=$paid_s
asked=$(cat /run/ptm/life 2>/dev/null)
[[ $asked =~ ^[1-9][0-9]{0,5}$ ]] && (( asked < life_s )) && life_s=$asked

last() { local n; n=$(cat "/run/ptm/$1" 2>/dev/null); [[ $n =~ ^[0-9]{1,18}$ ]] && echo "$((10#$n))" || echo 0; }
active() { systemctl --quiet is-active "$1"; }
mkdir -p /run/ptm
up=$(cut -d. -f1 /proc/uptime)
if active ptm-build.service; then  # it may wait long for other services, and has its own limit
  echo "$up" | tee /run/ptm/busy > /run/ptm/moved
elif active 'ptm-cmd-*.service'; then
  echo "$up" > /run/ptm/busy
  used=$(systemctl show --property=CPUUsageNSec --value 'ptm-cmd-*.service' | awk '/^[0-9]+$/ && length < 19 { s += $1 } END { printf "%d", s / 1e6 }')
  moved=$(( used - $(last used) ))
  if (( moved < 0 || moved >= stuck_s * 10 )); then echo "$used" > /run/ptm/used; echo "$up" > /run/ptm/moved; fi
else
  echo "$up" > /run/ptm/moved
fi

if (( up > life_s )); then why="lifetime of ${life_s}s over"
elif (( up - $(last busy) > idle_s )); then why="idle for more than ${idle_s}s"
elif (( up - $(last moved) > stuck_s )); then why="its command is stuck: under 1% of a processor for ${stuck_s}s"
else exit 0; fi
logger -t ptm-watch "stopping the VM: $why"
systemctl poweroff
WATCH
  chmod 755 /opt/ptm/bin/watch
  cat > /etc/systemd/system/ptm-watch.service <<'UNIT'
[Service]
Type=oneshot
TimeoutStartSec=60
ExecStart=/opt/ptm/bin/watch
UNIT
  cat > /etc/systemd/system/ptm-watch.timer <<'UNIT'
[Timer]
OnBootSec=60
OnUnitActiveSec=30
AccuracySec=5
[Install]
WantedBy=timers.target
UNIT
  cut -d. -f1 /proc/uptime | tee /run/ptm/busy > /run/ptm/moved  # the first check may not count the time before this script
  systemctl daemon-reload
  systemctl enable --now ptm-watch.timer
}

# Without an argument: set the switch-off, then build as a service, which a lost connection cannot stop or leave behind.
if [[ ${1:-} != build ]]; then
  if (( EUID != 0 )); then exec sudo -n bash "$0"; fi
  trap 'systemctl poweroff' EXIT  # until the switch-off is in place, a failure here switches the VM off
  install_switch_off
  trap - EXIT
  if systemctl --quiet is-active ptm-build.service; then echo "a build is already running" >&2; exit 3; fi
  if (( $(nproc) > 16 || $(cut -d. -f1 /proc/uptime) > 1500 )); then  # a build may take 1800 s of the VM's life
    echo "NOT BUILT: this needs at most 16 processors and a VM started less than 25 minutes ago" >&2; exit 3
  fi
  [[ $0 -ef /opt/ptm/build_vm.sh ]] || cp "$0" /opt/ptm/build_vm.sh
  echo "Building; the log is /var/log/ptm-build.log. The VM switches itself off 5 minutes after the end."
  code=0
  systemd-run --quiet --wait --collect --unit=ptm-build --property=RuntimeMaxSec=1800 --setenv=HOME=/root \
    --property=StandardOutput=truncate:/var/log/ptm-build.log --property=StandardError=inherit \
    /bin/bash /opt/ptm/build_vm.sh build || code=$?
  tail -n 40 /var/log/ptm-build.log || true
  if (( code == 0 )); then echo "BUILT"; else echo "NOT BUILT: exit code $code" >&2; fi
  exit "$code"
fi

trap 'systemctl stop "ptm-cmd-*.service"' EXIT  # a failed proof may leave its command running
systemctl reset-failed 'ptm-cmd-*' 2>/dev/null || true
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo "this is $PRETTY_NAME, not Ubuntu 24.04" >&2; exit 2; }

# 1. Tools
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1  # without the second, apt may restart this very service
cloud-init status --wait || true  # it may still hold the package lock
updates=(apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service unattended-upgrades.service)
systemctl stop "${updates[@]}"  # first, and waited for: masked first, one in progress would be cut inside a package
systemctl mask "${updates[@]}"
dpkg --configure -a
snap wait system seed.loaded
apt-get -o DPkg::Lock::Timeout=300 update
apt-get -o DPkg::Lock::Timeout=300 install -y git python3.12 python3.12-venv build-essential
snap list amazon-ssm-agent
snap install aws-cli --classic
snap refresh --hold  # a refresh of the AWS agent would end what it started

# 2. The account commands run as. It has no password, no sudo and no login.
id ptm &>/dev/null || useradd --system --create-home --home-dir /work --shell /usr/sbin/nologin ptm
python3.12 -m venv /opt/ptm/venv
/opt/ptm/venv/bin/pip install --upgrade 'pytest-gremlins==1.15.1' pytest pytest-randomly pytest-timeout hypothesis 'coverage>=7.10'

# 3. What holds for every test command, whoever starts it: it ends as a whole, and cannot reach the VM's AWS permissions.
mkdir -p /etc/systemd/system/ptm-cmd-.service.d
cat > /etc/systemd/system/ptm-cmd-.service.d/ptm.conf <<'UNIT'
[Service]
KillMode=control-group
TimeoutStopSec=5
IPAddressDeny=169.254.169.254 fd00:ec2::254
UNIT
systemctl daemon-reload

# 4. Proof that ending a command ends all of it. A command runs as one systemd service, so every process it
#    starts stays in the service's control group, even one that detaches itself into a new session.
probe='setsid --fork sleep 7391; setsid --fork bash -c "trap \"\" TERM; while :; do sleep 7391; done"; sleep 7391'
run_probe() {  # <name> <more systemd-run options>
  local name=$1; shift
  systemd-run --quiet --unit="ptm-cmd-$name" --uid=ptm "$@" /bin/bash -c "$probe"
  sleep 2
  (( $(pgrep -u ptm -c -x sleep) >= 3 )) || { echo "the probe's processes never started" >&2; exit 1; }
}
nothing_left() {
  if pgrep -u ptm -l; then echo "FAILED: the processes above outlived their command ($1)" >&2; exit 1; fi
  echo "ok: nothing outlived its command ($1)"
}
run_probe stopped
systemctl stop ptm-cmd-stopped.service
nothing_left "stopped"
run_probe limit --property=RuntimeMaxSec=5
sleep 12
nothing_left "time limit"
systemctl reset-failed 'ptm-cmd-*' 2>/dev/null || true

# 5. Proof that a command cannot reach the VM's own AWS permissions. The same account reaches them outside a
#    command, so it is the rule of section 3 that stops it.
meta='curl -s -o /dev/null -m 3 -X PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 60"'
runuser -u ptm -- /bin/bash -c "$meta" || { echo "metadata is unreachable anyway, so the next check would prove nothing" >&2; exit 1; }
code=0
systemd-run --quiet --wait --collect --unit=ptm-cmd-meta --uid=ptm /bin/bash -c "$meta" || code=$?
if (( code != 7 && code != 28 )); then  # curl: no connection, or none in time
  echo "FAILED: a command can reach the VM's permissions, or the check did not run (exit code $code)" >&2; exit 1
fi
echo "ok: a command cannot reach the VM's permissions"
/opt/ptm/venv/bin/python -c 'import sys, pytest_gremlins, coverage; from importlib.metadata import version; print("ok: Python", sys.version.split()[0], "gremlins", version("pytest-gremlins"), "coverage", coverage.__version__)'

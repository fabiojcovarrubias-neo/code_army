#!/usr/bin/env bash
# One start of the first trial on the test VM that build_vm.sh built. As root, right after the VM started:
#   trial.sh stuck                a command that only sleeps: the VM must switch itself off after about 10 minutes
#   trial.sh life                 a busy command and a life of 3 more minutes: the VM must switch itself off then
#   trial.sh work <name> <sha256> runs the package from the bucket's in/trial.tar.gz (that checksum) and saves the results
#                                 as out/trial-<name>.tar.gz; then the VM switches itself off, also when the work failed
# All starts of one trial together may take 1 hour and $1, counted from each start of the VM until it is off. Start the next one only
# when what is left covers its whole limit (work_s, and up to 8 minutes for start and saving); otherwise don't start it, and ask first.
# Every kind ends with the VM off. Outbound port 443 only. The package holds no secret and gets none.
set -euo pipefail
PATH=$PATH:/snap/bin  # where `aws` is; a shell started by the AWS agent may lack it
bucket=s3://BUCKET
kind=${1:-}; name=${2:-}; sum=${3:-}
work_s=1200  # the longest a command may take, tools included
if [[ $kind == work ]] && (( $(nproc) == 4 )); then work_s=1800; fi  # 15 to 21 minutes expected on 4 processors

trap 'systemctl poweroff' EXIT  # until a command runs, a failure here switches the VM off
(( EUID == 0 )) || { trap - EXIT; echo "run it as root" >&2; exit 2; }
systemctl --quiet is-active ptm-watch.timer || { echo "the VM's own switch-off is not on; run build_vm.sh first" >&2; exit 3; }
(( $(nproc) <= 16 )) || { echo "this trial needs at most 16 processors" >&2; exit 3; }
for busy in 'ptm-cmd-*.service' ptm-build.service; do
  if systemctl --quiet is-active "$busy"; then trap - EXIT; echo "another command or the VM's setup is running" >&2; exit 3; fi
done
up=$(cut -d. -f1 /proc/uptime)
echo "on for ${up} s, $(nproc) processors; how the last start ended:"
journalctl --boot=-1 --identifier=ptm-watch --lines=3 --no-pager 2>/dev/null || true

run() {  # <unit> <longest time> <more options, then the command>
  local unit=$1 limit=$2; shift 2
  systemd-run --quiet --collect --unit="$unit" --uid=ptm --property=RuntimeMaxSec="$limit" \
    --property=IPAddressDeny="169.254.169.254 fd00:ec2::254" "$@"  # never the VM's AWS permissions
}
case $kind in
stuck) run ptm-cmd-stuck "$work_s" /bin/sleep 7200 ;;
life)
  mkdir -p /run/ptm; echo $(( up + 180 )) > /run/ptm/life
  run ptm-cmd-busy "$work_s" /bin/bash -c 'while :; do :; done' ;;
work)
  [[ $name =~ ^[a-z0-9-]{1,30}$ && $sum =~ ^[0-9a-f]{64}$ ]] || { echo "usage: trial.sh work <name> <sha256>" >&2; exit 2; }
  (( up < 3450 - work_s - 480 )) || { echo "the VM has been on too long to finish this" >&2; exit 3; }
  home=/work/trial-$name
  rm -rf "$home"; install -d -o ptm -g ptm "$home" "$home/results"
  # The saving service comes first, so that whatever fails after this line is still saved before the VM goes off.
  cat > /opt/ptm/bin/trial-save <<SAVE
#!/usr/bin/env bash
cut -d. -f1 /proc/uptime > /run/ptm/moved  # saving is no stuck command
# The run folder itself, because a work cut off by its limit can't copy it: every finished mutant's log is in it.
run_folder=\$(cd "$home" && ls -d project/.proving_tests/trial 2>/dev/null || true)
tar -C "$home" --exclude=mirror --exclude=measure -czf /run/ptm-trial.tar.gz results \$run_folder
until aws s3 cp --only-show-errors /run/ptm-trial.tar.gz "$bucket/out/trial-$name.tar.gz"; do sleep 5; done
SAVE
  chmod 755 /opt/ptm/bin/trial-save
  cat > /etc/systemd/system/ptm-cmd-trial-save.service <<'UNIT'
[Service]
Environment=HOME=/root PATH=/usr/local/bin:/usr/bin:/bin:/snap/bin
ExecStart=/opt/ptm/bin/trial-save
ExecStopPost=/usr/bin/systemctl --no-block poweroff
RuntimeMaxSec=300
# It alone may ask for the VM's AWS permissions.
IPAddressAllow=169.254.169.254
UNIT
  systemctl daemon-reload
  trap 'systemctl start --no-block ptm-cmd-trial-save.service' EXIT
  exec > >(tee "$home/results/start.txt") 2>&1
  aws s3 cp --only-show-errors "$bucket/in/trial.tar.gz" "$home/trial.tar.gz"
  echo "$sum  $home/trial.tar.gz" | sha256sum --check --quiet
  tar -C "$home" -xzf "$home/trial.tar.gz" --no-same-owner
  chown -R ptm:ptm "$home"
  run ptm-cmd-trial "$work_s" --property=OnSuccess=ptm-cmd-trial-save.service --property=OnFailure=ptm-cmd-trial-save.service \
    --property=StandardOutput=truncate:"$home/results/work.txt" --property=StandardError=inherit --setenv=HOME=/work \
    /usr/bin/python3.12 -I "$home/work.py" "$home" ;;
*) echo "usage: trial.sh stuck | life | work <name> <sha256>" >&2; exit 2 ;;
esac
trap - EXIT
echo "STARTED $kind at ${up} s after the start; the VM switches itself off"

#!/usr/bin/env bash
set -euo pipefail

release=$1
archive=$2
mode=${3:-full}
site=/var/www/amirhossein-danesh.ir
service=/etc/systemd/system/hamnava.service
vhost=/etc/nginx/sites-available/hamnava
enabled=/etc/nginx/sites-enabled/hamnava
esferizname_vhost=/etc/nginx/sites-available/esferizname
esferizname_enabled=/etc/nginx/sites-enabled/esferizname
focus_service=/etc/systemd/system/focus-tracker.service
focus_location=/etc/nginx/focus-tracker.conf
main_vhost=/etc/nginx/sites-available/learning-sites
focus_config=/etc/focus-tracker/production.env
focus_changed=false
focus_enabled=false
previous=$(readlink "$site/current")
backup=$(mktemp -d)
test -s "$release/dist/index.html"
test -s "$release/dist/esferizname/index.html"
test ! -e "$site/current.next"
if [[ $mode == full ]]; then
  test -s /etc/hamnava/production.env
  test -s "$release/dist/music/index.html"
  test -s "$release/dist/music-admin/index.html"
  if [[ -e $service ]]; then cp -p "$service" "$backup/service"; fi
  if [[ -e $vhost ]]; then cp -p "$vhost" "$backup/vhost"; fi
fi
if [[ -e $esferizname_vhost ]]; then cp -p "$esferizname_vhost" "$backup/esferizname"; fi
if [[ -L $enabled ]]; then was_enabled=true; else was_enabled=false; fi
if [[ -L $esferizname_enabled ]]; then esferizname_was_enabled=true; else esferizname_was_enabled=false; fi
switched=false
if [[ -s $focus_config ]]; then
  test -s "$release/dist/focus/index.html"
  test -s "$release/focus-tracker/server.py"
  if [[ -f $main_vhost ]]; then
    sed '/include \/etc\/nginx\/focus-tracker.conf;/d' "$release/ops/focus/learning-sites.conf" > "$backup/main-baseline"
    sed '/include \/etc\/nginx\/focus-tracker.conf;/d' "$main_vhost" > "$backup/main-current"
    if ! cmp -s "$backup/main-baseline" "$backup/main-current"; then
      echo 'The live main vhost differs from the version reviewed for Focus Tracker.' >&2
      exit 1
    fi
    cp -p "$main_vhost" "$backup/main"
  fi
  if [[ -f $focus_service ]]; then cp -p "$focus_service" "$backup/focus-service"; fi
  if [[ -f $focus_location ]]; then cp -p "$focus_location" "$backup/focus-location"; fi
  if systemctl is-enabled --quiet focus-tracker.service; then focus_enabled=true; fi
fi

rollback() {
  local status=$?
  set +e
  if (( status != 0 )); then
    if $switched; then
      ln -s "$previous" "$site/current.next"
      mv -Tf "$site/current.next" "$site/current"
    fi
    if [[ $mode == full ]]; then
      if [[ -f $backup/service ]]; then
        cp -p "$backup/service" "$service"
        systemctl daemon-reload
        systemctl restart hamnava.service
      else
        systemctl disable --now hamnava.service
        rm -f "$service"
        systemctl daemon-reload
      fi
      if ! $was_enabled; then rm -f "$enabled"; fi
      if [[ -f $backup/vhost ]]; then cp -p "$backup/vhost" "$vhost"; else rm -f "$vhost"; fi
    fi
    if ! $esferizname_was_enabled; then rm -f "$esferizname_enabled"; fi
    if [[ -f $backup/esferizname ]]; then
      cp -p "$backup/esferizname" "$esferizname_vhost"
    else
      rm -f "$esferizname_vhost"
    fi
    if $focus_changed; then
      if ! $focus_enabled; then systemctl disable --now focus-tracker.service; fi
      if [[ -f $backup/focus-service ]]; then
        cp -p "$backup/focus-service" "$focus_service"
      else
        rm -f "$focus_service"
      fi
      if [[ -f $backup/focus-location ]]; then cp -p "$backup/focus-location" "$focus_location"; else rm -f "$focus_location"; fi
      if [[ -f $backup/main ]]; then cp -p "$backup/main" "$main_vhost"; else rm -f "$main_vhost"; fi
      systemctl daemon-reload
      if $focus_enabled; then systemctl restart focus-tracker.service; fi
    fi
    nginx -t && systemctl reload nginx
  fi
  rm -f "$backup/service" "$backup/vhost" "$backup/esferizname" "$backup/main" "$backup/main-baseline" "$backup/main-current" "$backup/focus-service" "$backup/focus-location"
  rmdir "$backup"
  exit "$status"
}
trap rollback EXIT

if [[ $mode == full ]]; then
  install -m 644 "$release/ops/music/hamnava.service" "$service"
  install -m 644 "$release/ops/music/hamnava.nginx.conf" "$vhost"
  if ! $was_enabled; then ln -s "$vhost" "$enabled"; fi
fi
install -m 644 "$release/ops/esferizname.nginx.conf" "$esferizname_vhost"
if ! $esferizname_was_enabled; then ln -s "$esferizname_vhost" "$esferizname_enabled"; fi
if [[ -s $focus_config ]]; then
  focus_changed=true
  install -m 644 "$release/ops/focus/location.conf" "$focus_location"
  install -m 644 "$release/ops/focus/learning-sites.conf" "$main_vhost"
  install -m 644 "$release/ops/focus/focus-tracker.service" "$focus_service"
fi
nginx -t
ln -s "$release/dist" "$site/current.next"
mv -Tf "$site/current.next" "$site/current"
switched=true
if [[ $mode == full ]]; then
  systemctl daemon-reload
  systemctl enable hamnava.service
  systemctl restart hamnava.service
  curl -fsS --retry 5 --retry-connrefused http://127.0.0.1:3102/api/pieces >/dev/null
fi
if $focus_changed; then
  systemctl daemon-reload
  systemctl enable --now focus-tracker.service
  if $focus_enabled; then systemctl restart focus-tracker.service; fi
  for attempt in 1 2 3 4 5; do
    result=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:3103/focus/api/sessions || true)
    if [[ $result == 401 ]]; then break; fi
    sleep 1
  done
  test "$result" = 401
fi
systemctl reload nginx

check_origin() {
  local host=$1 path=$2 scheme=${3:-http} port=${4:-80}
  echo "Checking $scheme://$host$path on the origin"
  curl -fsS --max-time 5 --retry 4 --retry-delay 1 --retry-all-errors --resolve "$host:$port:127.0.0.1" "$scheme://$host$path" >/dev/null
}

check_origin amirhossein-danesh.ir /
if $focus_changed; then
  check_origin amirhossein-danesh.ir /focus/
  for attempt in 1 2 3 4 5; do
    status=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 --resolve amirhossein-danesh.ir:80:127.0.0.1 http://amirhossein-danesh.ir/focus/api/sessions || true)
    if [[ $status == 401 ]]; then break; fi
    sleep 1
  done
  echo "Focus Tracker unsigned API returned HTTP $status"
  test "$status" = 401
fi
check_origin esferizname.amirhossein-danesh.ir /
check_origin esferizname.amirhossein-danesh.ir / https 443
if [[ $mode == full ]]; then
  check_origin music.amirhossein-danesh.ir /
  check_origin music.amirhossein-danesh.ir /api/pieces
  check_origin music-admin.amirhossein-danesh.ir /
fi
cat "$site/current/REVISION"
rm -f "$archive"

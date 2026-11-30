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
    nginx -t && systemctl reload nginx
  fi
  rm -f "$backup/service" "$backup/vhost" "$backup/esferizname"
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
systemctl reload nginx

check_origin() {
  local host=$1 path=$2 scheme=${3:-http} port=${4:-80}
  echo "Checking $scheme://$host$path on the origin"
  curl -fsS --max-time 5 --retry 4 --retry-delay 1 --retry-all-errors --resolve "$host:$port:127.0.0.1" "$scheme://$host$path" >/dev/null
}

check_origin amirhossein-danesh.ir /
check_origin esferizname.amirhossein-danesh.ir /
check_origin esferizname.amirhossein-danesh.ir / https 443
if [[ $mode == full ]]; then
  check_origin music.amirhossein-danesh.ir /
  check_origin music.amirhossein-danesh.ir /api/pieces
  check_origin music-admin.amirhossein-danesh.ir /
fi
cat "$site/current/REVISION"
rm -f "$archive"

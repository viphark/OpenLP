#!/bin/bash
# Puts a downloaded Abundant Life Live in place of the running one, once that has closed.
# swap.sh <pid of the app> <installed .app> <new .app> <1: open it again afterwards>
pid="$1"; old="$2"; new="$3"; relaunch="$4"
for _ in $(seq 1 240); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
[ -d "$new" ] || exit 1
backup="$old.previous"
rm -rf "$backup"
if mv "$old" "$backup"; then
  if mv "$new" "$old"; then
    rm -rf "$backup"
  else
    mv "$backup" "$old"   # couldn't put the new one in: keep the old one
  fi
fi
command -v xattr >/dev/null && xattr -cr "$old" 2>/dev/null
if [ "$relaunch" = "1" ] && command -v open >/dev/null; then open "$old"; fi
exit 0

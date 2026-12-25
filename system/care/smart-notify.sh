#!/bin/bash
# Called by smartd (-M exec) as root when the disk gets worse. smartd waits for it, notify has its own timeout.
"${NOTIFY:-/usr/local/bin/notify}" "homebox: ДИСК" \
  "$(printf '%s %s: %s' "${SMARTD_FAILTYPE:-?}" "${SMARTD_DEVICE:-?}" "${SMARTD_MESSAGE:-}" | head -c 500)" 5
exit 0

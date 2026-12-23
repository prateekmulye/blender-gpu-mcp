#!/bin/bash
# Run a command as an unprivileged user with no network, and without /root, /mnt or our repositories.
exec unshare -n -m --propagation private bash -c '/usr/local/bin/lo-up; mount -t tmpfs t /root; mount -t tmpfs t /mnt; for h in $SANDBOX_HIDE; do mount -t tmpfs t $h; done; exec setpriv --reuid=bench --regid=bench --clear-groups env -i HOME=/home/bench PATH=/opt/rust/bin:/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 CARGO_HOME=/opt/cargohome CARGO_NET_OFFLINE=true BLENDER_PATH=/opt/blender53/blender $SANDBOX_ENV "$@"' x "$@"

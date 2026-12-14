#!/usr/bin/env bash
# Install waynotch into ~/.local (no root required).
set -euo pipefail

APP_NAME="waynotch"
PREFIX="${PREFIX:-$HOME/.local}"
BIN_DIR="$PREFIX/bin"
APP_DIR="$PREFIX/share/$APP_NAME"
DESKTOP_DIR="$PREFIX/share/applications"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { printf 'error: %s\n' "$1" >&2; exit 1; }

command -v python3 >/dev/null || die "python3 not found"

python3 - <<'EOF' || die "GTK4 / PyGObject missing (install python-gobject and gtk4)"
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
EOF

if python3 - <<'EOF'
import gi
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk4LayerShell  # noqa: F401
EOF
then
  layer="yes"
else
  layer="no"
  printf 'warning: gtk4-layer-shell not found — waynotch will not anchor to the top edge\n'
  printf '         install it for the intended behaviour (Arch: pacman -S gtk4-layer-shell)\n'
fi

printf '==> installing to %s\n' "$PREFIX"
mkdir -p "$BIN_DIR" "$APP_DIR" "$DESKTOP_DIR"
cp -r "$SRC_DIR/waynotch" "$APP_DIR/"
mkdir -p "$APP_DIR/waynotch/ui"
cp "$SRC_DIR/waynotch/ui/styles.css" "$APP_DIR/waynotch/ui/styles.css"

cat > "$BIN_DIR/$APP_NAME" <<EOF
#!/usr/bin/env bash
PYTHONPATH="$APP_DIR\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m $APP_NAME "\$@"
EOF
chmod +x "$BIN_DIR/$APP_NAME"

cat > "$DESKTOP_DIR/$APP_NAME.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=waynotch
GenericName=Dynamic Island HUD
Comment=Native Dynamic Island HUD for Wayland compositors
Exec=$BIN_DIR/$APP_NAME
Terminal=false
Categories=Utility;
EOF

printf '==> done (layer-shell: %s)\n' "$layer"
printf '    run: %s/%s\n' "$BIN_DIR" "$APP_NAME"
printf '    autostart: add "exec-once = %s" to ~/.config/hypr/hyprland.conf\n' "$APP_NAME"

#!/bin/sh
# Adds the ChargeTimer app in this folder to your application menu (with its icon).
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
mkdir -p "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/256x256/apps"
cp _internal/chargetimer/assets/chargetimer-256.png "$HOME/.local/share/icons/hicolor/256x256/apps/chargetimer.png"
cat > "$HOME/.local/share/applications/chargetimer.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=ChargeTimer
Comment=Time work across charge codes
Exec=$HERE/ChargeTimer
Icon=chargetimer
Terminal=false
Categories=Office;Utility;
StartupWMClass=chargetimer
DESK
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null
echo "Installed. Search for ChargeTimer in your app menu (keep this folder where it is)."

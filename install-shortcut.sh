#!/bin/sh
# Adds Negi Box to your app menu. Run again if you move the folder.
DIR="$(dirname "$(readlink -f "$0")")"
python3 -c "import tkinter" 2>/dev/null || { echo "First run:  sudo dnf install python3-tkinter"; exit 1; }
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/negibox.desktop" <<END
[Desktop Entry]
Type=Application
Name=Negi Box
Comment=Mega Mix+ mod manager by Sylvie4Faith/ELFH
Exec=python3 "$DIR/negibox.py"
Icon=$DIR/img/icon.png
StartupWMClass=Negibox
Categories=Game;
END
echo "Negi Box is now in your app menu."

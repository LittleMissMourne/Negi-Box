#!/bin/sh
if ! python3 -c "import tkinter" 2>/dev/null; then
  echo "Negi Box needs Tk. Run:  sudo dnf install python3-tkinter"; exit 1
fi
exec python3 "$(dirname "$(readlink -f "$0")")/negibox.py"

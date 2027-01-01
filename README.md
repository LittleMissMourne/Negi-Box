# Negi Box

A simple mod manager for Hatsune Miku: Project DIVA Mega Mix+, made by Sylvie4Faith/ELFH.

## Features

- Add mods from a .zip, .7z or .rar without unpacking them
- Turn mods on and off, and save mod profiles
- Mods sorted into groups by name
- Check for clashes and missing helper mods
- English, Spanish, Russian, Japanese and Simplified Chinese

## You need

- The game on Steam and DivaModLoader
- 7-Zip or bsdtar for .7z and .rar mods

## Run it

- **Windows:** download the Windows zip from Releases, unzip it all, open `Negi Box.exe`. Python is included.
  The exe is not code-signed, so Windows may warn you the first time.
- **Linux / Steam Deck:** download the AppImage from Releases, allow it to run as a program
  (`chmod +x NegiBox-x86_64.AppImage`) and open it. Python is included. Set the game's Steam launch option to
  `WINEDLLOVERRIDES="dinput8.dll=n,b" %command%`

## From source

`python3 negibox.py` (needs Python 3.8+ with tkinter). The Windows launcher is in `windows/launcher.c`.

## Credits and licence

Character art (c) Crypton Future Media, Inc., [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/), resized and cropped.
Unofficial fan project, not affiliated with SEGA, Crypton or Valve. See [LICENSE.txt](LICENSE.txt).

**AI disclosure:** Claude (by Anthropic) wrote the code and translations and made the logo and layout from my ideas and feedback.

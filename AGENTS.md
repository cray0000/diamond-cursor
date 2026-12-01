# Working on Diamond Cursor

Diamond Cursor turns physical keys into navigation keys before the desktop applies a text layout. Linux uses keyd and macOS uses Karabiner-Elements. The Linux touchpad tools are independent, opt-in extras. Start with the [public mappings](README.md#mappings) for expected behavior and the [architecture guide](architecture.md) for how each component implements it.

## Where to make a change

| If you are changing… | Start here | Check alongside it |
| --- | --- | --- |
| A key or modifier | [Linux keyd config](linux/diamond.conf) and [macOS profiles](macos/karabiner.json) | Binding tests, both platform guides, root mapping table, keyboard artwork and site key labels |
| Ubuntu keyboard setup or touchpad pairing | [Install](linux/install.sh), [uninstall](linux/uninstall.sh), [pairing rule](linux/keyd.quirks) | [Installer tests](linux/test/installer.py), including existing configs and symlinks |
| A touchpad setting, gesture or filter | [Linux extras](linux/extras) and [how the extras fit together](architecture.md#linux-touchpad-extras) | [Extras tests](linux/test/extras.py), the relevant Linux README section, and [gesture replay](linux/test/three_finger_drag.py) for libinput changes |
| Setup instructions, the site or the key illustration | [Site guide](site/README.md) and [page builder](site/build.py) | Build the site and check its links. Render the PNG when changing the SVG |

## Behavior to preserve

- Key names refer to **physical US QWERTY positions**. The same fingers should work in QWERTY, Programmer Dvorak and Russian. Test either Shift, physical Left Ctrl for line navigation, and ordinary shortcuts outside the diamond.
- On macOS the thumb key varies by device. Check all three profiles and manipulator order when changing a shared binding. [macOS profiles and line navigation](macos/README.md#profiles)
- For installer work, exercise a fresh install, a repeat install and removal. Preserve user-owned files and later preference changes. Use the sandbox tests for routine development. A real install changes keyboard input, touchpad settings or the GNOME session on that machine.
- Keep personal settings distinct from fresh-install defaults. For example, swipe up for Overview is opt-in, and reinstalling the drag extra preserves the existing choice.

## Checks from the repository root

| Change | Command |
| --- | --- |
| Linux installer or extras | `python3 linux/test/installer.py` and `python3 -B linux/test/extras.py` (Bubblewrap required) |
| Linux bindings | `python3 linux/test/bindings.py /path/to/keyd` with the keyd **v2.5.0 source checkout** |
| Native drag or four-finger swipe | `python3 linux/test/three_finger_drag.py /path/to/built/libinput.so.10` with `umockdev` and the private build |
| Karabiner config | `python3 -m json.tool macos/karabiner.json >/dev/null` for syntax, then check physical behavior on macOS |
| README-derived pages | `python3 site/build.py` with the [site dependencies](site/README.md#preview-locally), then `python3 site/test_links.py` |
| Key illustration | `./scripts/render-keyboard.sh`, inspect the resulting image and commit the SVG and PNG together |

The [Linux test guide](linux/test/README.md) gives prerequisites. The [CI workflow](.github/workflows/linux-tests.yml) gives the exact dependency revision and commands for a standalone native drag build.

"""Manage the optional GNOME input features for the current user."""
import argparse
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent
UNIT = "org.gnome.Shell@ubuntu.service"
TOUCHPAD = "org.gnome.desktop.peripherals.touchpad"


@dataclass(frozen=True)
class Bundle:
    source: Path
    features: tuple
    lib: str
    patch: str
    package: str
    version: str

    def files(self):
        return ("prepare", "ubuntu.sha256", "recipe", self.lib, *(f"{n}.conf" for n in self.features))

    def dropin(self, feature):
        if feature == "drag":
            return "65-diamond-cursor-three-finger-drag.conf"
        return f"65-diamond-cursor-scroll-{feature}.conf"


SCROLL = Bundle(SOURCE, ("flick", "speed"), "lib/libmutter-clutter-51.so.0", "mutter-51.patch",
                "libmutter-51-0", "51.0-1ubuntu3 amd64")
DRAG = Bundle(SOURCE.parent / "gnome-drag", ("drag",), "lib/libinput.so.10", "libinput.patch",
              "libinput10", "1.31.3-1ubuntu1 amd64")


def tap_drag_value():
    if os.getenv("GSETTINGS_BACKEND", "dconf") != "dconf":
        raise ValueError("Run this in your GNOME session using dconf.")
    return subprocess.check_output(["dconf", "read", "/org/gnome/desktop/peripherals/touchpad/tap-and-drag"],
                                   text=True).strip()


def set_tap_drag(value):
    if value not in ("", "true", "false"):
        raise ValueError("Unexpected saved tap-and-drag setting.")
    args = ["set", TOUCHPAD, "tap-and-drag", value] if value else ["reset", TOUCHPAD, "tap-and-drag"]
    subprocess.run(["gsettings", *args], check=True)
    if tap_drag_value() != value:
        raise ValueError("Could not update the GNOME tap-and-drag preference.")


def verify(release, manifest):
    return subprocess.run(["sha256sum", "--check", "--status", manifest], cwd=release).returncode == 0


def check_platform(feature, bundle):
    os_info = platform.freedesktop_os_release()
    if os_info.get("ID") != "ubuntu" or os_info.get("VERSION_ID") != "26.10":
        raise ValueError("This build supports Ubuntu 26.10 with GNOME on Wayland.")
    version = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Version} ${Architecture}", bundle.package], text=True).strip()
    if version != bundle.version:
        raise ValueError(f"This build needs Ubuntu {bundle.package} {bundle.version}. Found {version}.")
    subprocess.run(["systemctl", "--user", "cat", UNIT], stdout=subprocess.DEVNULL, check=True)
    if feature == "drag":
        if os.getenv("XDG_SESSION_TYPE") != "wayland":
            raise ValueError("Install from your Ubuntu GNOME Wayland session.")
        subprocess.run(["systemctl", "--user", "is-active", "--quiet", UNIT], check=True)
        if any(c.isspace() or c == ":" for c in str(Path.home())):
            raise ValueError("The dynamic loader needs a home directory without spaces or colons.")
        if subprocess.check_output(["gsettings", "writable", TOUCHPAD, "tap-and-drag"], text=True).strip() != "true":
            raise ValueError("GNOME tap-and-drag must be writable.")
    if feature == "speed":
        subprocess.run(["gsettings", "range", "org.gnome.desktop.peripherals.touchpad", "scroll-speed"],
                       stdout=subprocess.DEVNULL, check=True)


def build_release(root, recipe, bundle):
    release = Path(tempfile.mkdtemp(prefix="build-", dir=root))
    try:
        subprocess.run([bundle.source / "build.sh", release], check=True)
        shutil.copy2(bundle.source / "prepare", release)
        template = (bundle.source / "feature.conf.in").read_text()
        for feature in bundle.features:
            (release / f"{feature}.conf").write_text(
                template.replace("@FLAG@", feature.upper()).replace("@NAME@", feature))
        (release / "recipe").write_text(recipe)
        with (release / "files.sha256").open("w") as output:
            subprocess.run(["sha256sum", *bundle.files()], cwd=release, stdout=output, check=True)
        if not verify(release, "ubuntu.sha256"):
            raise ValueError("The Ubuntu libraries changed during the build. Run install again.")
    except BaseException:
        shutil.rmtree(release)
        raise
    return release


def remove_release(release, bundle):
    if not verify(release, "files.sha256"):
        print(f"Keeping edited build at {release}.", file=sys.stderr)
        return
    for name in (*bundle.files(), "files.sha256"):
        (release / name).unlink()
    for directory in (release / "lib", release):
        if not any(directory.iterdir()):
            directory.rmdir()


def select_release(current, release, temp):
    if release is None:
        current.unlink(missing_ok=True)
    else:
        link = temp / "next"
        link.symlink_to(release.name)
        link.replace(current)


def manage(feature, action, overview_direction=None):
    if os.getuid() == 0:
        raise ValueError("Run this as your desktop user, without sudo.")
    parent = Path.home() / ".local/share/diamond-cursor"
    bundle = DRAG if feature == "drag" else SCROLL
    root = parent / bundle.source.name
    backup = root / "tap-and-drag.before"
    overview_up = root / "swipe-up-for-overview"
    config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    units = config / "systemd/user" / f"{UNIT}.d"
    link = units / bundle.dropin(feature)
    current = root / "current"
    target = current / f"{feature}.conf"
    if action == "uninstall" and not parent.exists():
        return
    parent.mkdir(parents=True, exist_ok=True)
    lock = os.open(parent, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in bundle.features:
            conf = units / bundle.dropin(name)
            if os.path.lexists(conf) and (not conf.is_symlink() or conf.readlink() != current / f"{name}.conf"):
                raise ValueError(f"Another configuration owns {conf}.")
        previous = None
        if os.path.lexists(current):
            if not current.is_symlink() or current.resolve().parent != root or not current.resolve().name.startswith("build-"):
                raise ValueError(f"Review the existing installation at {current}.")
            previous = current.resolve(strict=True)

        if action == "uninstall":
            if not link.is_symlink():
                return
            link.unlink()
            try:
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
                if bundle == DRAG and backup.exists():
                    if tap_drag_value() == "false":
                        set_tap_drag(backup.read_text().strip())
                    backup.unlink()
            except BaseException:
                link.symlink_to(target)
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
                raise
            if feature == "drag":
                overview_up.unlink(missing_ok=True)
            if not any((units / bundle.dropin(name)).is_symlink() for name in bundle.features):
                current.unlink(missing_ok=True)
                if previous:
                    remove_release(previous, bundle)
                if root.exists() and not any(root.iterdir()):
                    root.rmdir()
            return

        check_platform(feature, bundle)
        if bundle == SCROLL and (units / "60-diamond-cursor-scroll-lift.conf").exists():
            raise ValueError("Disable the earlier scroll-lift prototype before installing these extras.")
        inputs = (bundle.patch, "build.sh", "prepare", "feature.conf.in")
        if bundle == DRAG:
            inputs += ("compile.sh",)
        recipe = hashlib.sha256(b"".join((bundle.source / name).read_bytes() for name in inputs)).hexdigest()
        before = tap_drag_value() if bundle == DRAG else None
        root.mkdir(exist_ok=True)
        units.mkdir(parents=True, exist_ok=True)
        if previous and not verify(previous, "files.sha256"):
            raise ValueError(f"Review the edited build at {previous}.")
        reuse = previous and (previous / "recipe").read_text() == recipe and verify(previous, "ubuntu.sha256")
        release = previous if reuse else build_release(root, recipe, bundle)
        was_enabled = link.is_symlink()
        new_backup = bundle == DRAG and not backup.exists()
        with tempfile.TemporaryDirectory(dir=root) as temp:
            try:
                if new_backup:
                    pending = Path(temp) / "tap-and-drag.before"
                    pending.write_text(before + "\n")
                    pending.replace(backup)
                if release != previous:
                    select_release(current, release, Path(temp))
                if not was_enabled:
                    link.symlink_to(target)
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
                if bundle == DRAG and before != "false":
                    set_tap_drag("false")
                if overview_direction == "up":
                    overview_up.touch()
                elif overview_direction == "system":
                    overview_up.unlink(missing_ok=True)
            except BaseException:
                if not was_enabled:
                    link.unlink(missing_ok=True)
                if release != previous:
                    select_release(current, previous, Path(temp))
                    remove_release(release, bundle)
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
                if bundle == DRAG and tap_drag_value() != before:
                    set_tap_drag(before)
                if new_backup:
                    backup.unlink(missing_ok=True)
                raise
        if previous and previous != release:
            remove_release(previous, bundle)
    finally:
        os.close(lock)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("feature", choices=(*SCROLL.features, *DRAG.features))
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--overview-direction", choices=("up", "system"),
                        help="four-finger swipe direction for Overview (three-finger drag install only)")
    args = parser.parse_args()
    if args.overview_direction and (args.feature, args.action) != ("drag", "install"):
        parser.error("--overview-direction applies only to three-finger-drag.sh install")
    os.umask(0o077)
    try:
        manage(args.feature, args.action, args.overview_direction)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
    print(f"GNOME {args.feature} {args.action} complete. Log out and back in to apply it.")

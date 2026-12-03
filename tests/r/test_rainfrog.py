"""Tests for the Rainfrog database TUI package."""
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import shutil
import sqlite3
import struct
import subprocess
import termios
import time

import pytest

from tests.lib.xpkg_parser import parse_xpkg
from tests.lib.assertions import (
    assert_required_fields, assert_valid_spec, assert_valid_type,
    assert_no_typos, assert_valid_xvm_node_kinds,
    assert_no_exec_xvm, assert_no_bashrc_modification,
    assert_no_direct_path_modification, assert_uses_new_api,
    assert_no_direct_pkg_manager, assert_xim_add_succeeds,
    assert_install_succeeds, assert_xvm_registered, assert_xvm_shim_exists,
)
from tests.lib.platform_utils import skip_if_not, under_test, xlings_home

PKG = "rainfrog"
PKG_FILE = "pkgs/r/rainfrog.lua"
VERSION = "0.4.7"


def _run_lua(script, *args):
    lua = shutil.which("lua5.4") or shutil.which("lua")
    if not lua:
        pytest.skip("Lua interpreter is unavailable")
    return subprocess.run(
        [lua, "-", *args], input=script, text=True, capture_output=True,
        timeout=15, check=True,
    ).stdout


@pytest.fixture(scope="module")
def meta():
    return parse_xpkg(PKG_FILE)


class TestStatic:
    @pytest.mark.static
    def test_required_fields_and_spec(self, meta):
        assert_required_fields(meta)
        assert_valid_spec(meta)
        assert_valid_type(meta)
        assert_no_typos(PKG_FILE)
        assert_valid_xvm_node_kinds(meta)

    @pytest.mark.static
    def test_official_complete_resource_matrix(self):
        _run_lua('''
import = function() end
dofile(arg[1])
local version = arg[2]
assert(package.spec == "2" and package.xvm_enable == true)
assert(package.programs[1] == "rainfrog")
assert(package.licenses[1] == "MIT")
assert(package.xpm.source:find("v${version}", 1, true))
local expected = {
    linux = {
        x86_64 = {"x86_64-unknown-linux-musl", "b208d72a7e8c65e298ade5ee14cd05b831c106167947c701e8f3465be790927a"},
        aarch64 = {"aarch64-unknown-linux-musl", "c9db5df7d103faf4ccbff07371f2cdea8c4f0a26c542185c6fa50d3df3d69228"},
    },
    macosx = {
        x86_64 = {"x86_64-apple-darwin", "a1a49097f1627241c521dcbfcd98c5c15d7e8949cc0139dcc8eed058ea00b9c9"},
        aarch64 = {"aarch64-apple-darwin", "09ceaa811d99eafb449d7d4aac4d21a50403c275138add1a8259215f73be6352"},
    },
    windows = {
        x86_64 = {"x86_64-pc-windows-msvc", "9b50e029621dfefd6eaf68a8e6f1c8ed9a94ac424938e864a70f02051f169b26"},
    },
}
for platform, arches in pairs(expected) do
    local entries = assert(package.xpm[platform])
    assert(entries.latest.ref == version)
    for arch, item in pairs(arches) do
        assert(entries[version].arch_alias[arch] == item[1])
        assert(entries[version].sha256[arch] == item[2])
        assert(#item[2] == 64 and item[2]:match("^%x+$"))
    end
    for _, arch in ipairs({"x86_64", "aarch64"}) do
        assert((entries[version].sha256[arch] ~= nil) == (arches[arch] ~= nil), platform .. "/" .. arch .. " matrix mismatch")
    end
end
local deps = package.xpm.windows.deps.runtime
assert(#deps == 1 and deps[1] == "xim:vcruntime")
local auto = assert(package.extensions.autoupdate)
assert(auto.source == "https://github.com/achristmascarl/rainfrog/releases")
assert(auto.resources.GLOBAL.required == true)
for platform, arches in pairs(expected) do
    for arch, item in pairs(arches) do
        local url = auto.resources.GLOBAL.url[platform][arch]
        assert(url:find("${tag}", 1, true) and url:find(item[1], 1, true))
    end
end
assert(package.extensions.autoupdate.resources.CN == nil)
''', PKG_FILE, VERSION)

    @pytest.mark.static
    def test_lifecycle_hooks_install_permissions_and_routing(self):
        _run_lua('''
local required, chmod, added, removed = {}, {}, {}, {}
local present = { ["/cache/rainfrog"] = true }
local archive = "/cache/rainfrog-v0.4.7-x86_64-unknown-linux-musl.tar.gz"
pkginfo = {
    install_file = function() return archive end,
    install_dir = function() return "/opt/xpkgs/rainfrog/0.4.7" end,
    version = function() return "0.4.7" end,
}
fs = { mkdir_p = function() end, files = function() return {} end }
os.isfile = function(path) return present[path] == true end
os.tryrm = function() end
os.mv = function(src, dst)
    assert(src == "/cache/rainfrog")
    present[src] = nil
    present[dst] = true
end
payload = {
    require = function(files)
        required = files
        assert(#files == 1 and files[1] == "rainfrog")
    end,
    present = function(files) return #files == 1 and os.isfile("/opt/xpkgs/rainfrog/0.4.7/" .. files[1]) end,
}
shell = { exec = function(argv) chmod = argv end }
xvm = {
    add = function(name, options) added[#added + 1] = {name, options} end,
    remove = function(name) removed[#removed + 1] = name end,
}
system = {}
import = function(name) return _G[name] end
dofile(arg[1])
assert(not installed())
assert(install())
assert(present["/opt/xpkgs/rainfrog/0.4.7/rainfrog"])
assert(chmod[1] == "chmod" and chmod[2] == "+x" and chmod[3] == "/opt/xpkgs/rainfrog/0.4.7/rainfrog")
assert(installed())
assert(config())
assert(#added == 1 and added[1][1] == "rainfrog")
assert(added[1][2].bindir == "/opt/xpkgs/rainfrog/0.4.7")
assert(uninstall() and #removed == 1 and removed[1] == "rainfrog")
''', PKG_FILE)

    @pytest.mark.static
    def test_windows_installs_app_local_runtime(self):
        _run_lua('''
local copied, required = {}, {}
local present = { ["C:/cache/rainfrog.exe"] = true }
pkginfo = {
    install_file = function() return "C:/cache/rainfrog-v0.4.7-x86_64-pc-windows-msvc.tar.gz" end,
    install_dir = function() return "C:/xlings/rainfrog/0.4.7" end,
    dep_install_dir = function(name)
        assert(name == "xim:vcruntime")
        return "C:/xlings/vcruntime/14.44"
    end,
}
fs = {
    mkdir_p = function() end,
    files = function(dir)
        assert(dir == "C:/xlings/vcruntime/14.44/bin")
        return {dir .. "/VCRUNTIME140.dll", dir .. "/MSVCP140.dll"}
    end,
}
payload = {
    require = function(files) required = files end,
    present = function(files) return #files == 1 and present["C:/xlings/rainfrog/0.4.7/" .. files[1]] end,
}
os.getenv = function() return nil end
os.isfile = function(path) return present[path] == true end
os.tryrm = function() end
os.mv = function(src, dst)
    assert(src == "C:/cache/rainfrog.exe")
    present[src] = nil
    present[dst] = true
end
os.cp = function(src, dst) copied[#copied + 1] = {src, dst} end
shell = { exec = function() error("Windows must not invoke chmod") end }
xvm = { add = function() end, remove = function() end }
system = {}
import = function(name) return _G[name] end
dofile(arg[1])
assert(install())
assert(present["C:/xlings/rainfrog/0.4.7/rainfrog.exe"])
assert(#required == 1 and required[1] == "rainfrog.exe")
assert(#copied == 2 and copied[1][2] == "C:/xlings/rainfrog/0.4.7")
''', PKG_FILE)


class TestIndex:
    @pytest.mark.index
    def test_xim_add(self):
        assert_xim_add_succeeds(PKG_FILE)


class TestIsolation:
    @pytest.mark.isolation
    def test_isolation_helpers(self):
        assert_no_exec_xvm(PKG_FILE)
        assert_no_bashrc_modification(PKG_FILE)
        assert_no_direct_path_modification(PKG_FILE)
        assert_uses_new_api(PKG_FILE)
        assert_no_direct_pkg_manager(PKG_FILE)

    @pytest.mark.isolation
    def test_only_portable_lua_and_libxpkg_apis(self):
        src = Path(PKG_FILE).read_text(encoding="utf-8")
        assert set(re.findall(r'import\("([^"]+)"\)', src)) <= {
            "xim.libxpkg.fs", "xim.libxpkg.pkginfo", "xim.libxpkg.system",
            "xim.libxpkg.xvm", "xim.pkgindex.payload", "xim.pkgindex.shell",
        }
        assert not re.search(r'\b(?:path\.|is_host\(|os\.host\(|raise\()', src)


class TestLifecycle:
    @pytest.mark.lifecycle
    @skip_if_not("linux")
    def test_install(self):
        assert_install_succeeds(under_test(PKG), timeout=180)


class TestVerify:
    @pytest.mark.verify
    @skip_if_not("linux")
    def test_registered_shim_and_version(self):
        assert_xvm_registered(PKG)
        home = Path(xlings_home())
        subos_names = [os.environ.get("XLINGS_TEST_SUBOS", ""), "current", "default"]
        shim = next((home / "subos" / name / "bin" / PKG
                     for name in subos_names if name and (home / "subos" / name / "bin" / PKG).is_file()), None)
        assert shim is not None, f"rainfrog xvm shim not found under {home}/subos"
        result = subprocess.run([str(shim), "--version"], capture_output=True,
                                text=True, timeout=15, check=True)
        assert f"rainfrog {VERSION}" in result.stdout

    @pytest.mark.verify
    @skip_if_not("linux")
    def test_sqlite_table_preview_in_real_pty(self, tmp_path):
        import signal

        home = tmp_path / "home"
        xdg = {
            "HOME": home,
            "XDG_CONFIG_HOME": tmp_path / "xdg-config",
            "XDG_DATA_HOME": tmp_path / "xdg-data",
            "XDG_CACHE_HOME": tmp_path / "xdg-cache",
            "XDG_STATE_HOME": tmp_path / "xdg-state",
            "RAINFROG_CONFIG": tmp_path / "rainfrog-config",
            "RAINFROG_EXPORT": tmp_path / "exports",
            "RAINFROG_FAVORITES": tmp_path / "favorites",
        }
        for directory in xdg.values():
            directory.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env.pop("DATABASE_URL", None)
        env.update({key: str(value) for key, value in xdg.items()})

        db = tmp_path / "rainfrog-scratch.sqlite"
        marker = "rainfrog_sqlite_pty_probe_20261203"
        with sqlite3.connect(db) as connection:
            connection.execute("CREATE TABLE isolated_probe (value TEXT)")
            connection.execute("INSERT INTO isolated_probe VALUES (?)", (marker,))

        home_xlings = Path(xlings_home())
        subos_names = [os.environ.get("XLINGS_TEST_SUBOS", ""), "current", "default"]
        shim = next((home_xlings / "subos" / name / "bin" / PKG
                     for name in subos_names if name and (home_xlings / "subos" / name / "bin" / PKG).is_file()), None)
        assert shim is not None, f"rainfrog xvm shim not found under {home_xlings}/subos"

        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 140, 0, 0))
        proc = subprocess.Popen(
            [str(shim), "--url", f"sqlite://{db}"],
            stdin=slave, stdout=slave, stderr=slave, cwd=tmp_path, env=env,
            close_fds=True, start_new_session=True,
        )
        os.close(slave)
        transcript = bytearray()
        status = None
        enter_sent = False
        quit_sent = False
        deadline = time.monotonic() + 12
        try:
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.05)[0]:
                    try:
                        transcript.extend(os.read(master, 65536))
                    except OSError:
                        break
                if not enter_sent and b"isolated_probe" in transcript:
                    os.write(master, b"\r")
                    enter_sent = True
                if enter_sent and not quit_sent and marker.encode() in transcript:
                    os.write(master, b"\x03")
                    quit_sent = True
                if proc.poll() is not None:
                    status = proc.returncode
                    break
            assert enter_sent, "Rainfrog TUI did not show the isolated SQLite table"
            assert marker.encode() in transcript, "TUI table preview did not display the scratch row"
            if status is None:
                try:
                    status = proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.send_signal(signal.SIGTERM)
                    status = proc.wait(timeout=3)
            assert status == 0, transcript.decode("utf-8", "replace")[-3000:]
            assert not any(path.name.endswith(("-journal", "-wal", "-shm"))
                           for path in tmp_path.rglob("*")), "SQLite journal artifacts were left behind"
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=3)
            os.close(master)

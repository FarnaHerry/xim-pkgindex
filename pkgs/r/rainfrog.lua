-- rainfrog: cross-platform terminal UI for database browsing.
--
-- Release v0.4.7 (2026-11-11) ships official single-binary tarballs. Every
-- archive contains only `rainfrog` (or `rainfrog.exe`) at its root. The two
-- Linux builds are statically linked musl ELF binaries; macOS assets are Mach-O
-- x86_64/arm64. The Windows x86_64 PE imports MSVC runtime DLLs, copied
-- app-local from xim:vcruntime at install time.
package = {
    spec = "2",

    name = "rainfrog",
    description = "Terminal user interface for browsing and querying databases",
    homepage = "https://github.com/achristmascarl/rainfrog",
    authors = {"Carl Anderson"},
    licenses = {"MIT"},
    repo = "https://github.com/achristmascarl/rainfrog",
    docs = "https://github.com/achristmascarl/rainfrog#readme",

    type = "package",
    archs = {"x86_64", "aarch64"},
    status = "stable",
    categories = {"cli", "database", "terminal", "tools"},
    keywords = {"rainfrog", "database", "sqlite", "postgres", "mysql", "tui"},

    programs = {"rainfrog"},
    xvm_enable = true,

    extensions = {
        autoupdate = {
            source = "https://github.com/achristmascarl/rainfrog/releases",
            resources = {
                GLOBAL = {
                    required = true,
                    url = {
                        linux = {
                            x86_64 = "https://github.com/achristmascarl/rainfrog/releases/download/${tag}/rainfrog-${tag}-x86_64-unknown-linux-musl.tar.gz",
                            aarch64 = "https://github.com/achristmascarl/rainfrog/releases/download/${tag}/rainfrog-${tag}-aarch64-unknown-linux-musl.tar.gz",
                        },
                        macosx = {
                            x86_64 = "https://github.com/achristmascarl/rainfrog/releases/download/${tag}/rainfrog-${tag}-x86_64-apple-darwin.tar.gz",
                            aarch64 = "https://github.com/achristmascarl/rainfrog/releases/download/${tag}/rainfrog-${tag}-aarch64-apple-darwin.tar.gz",
                        },
                        windows = {
                            x86_64 = "https://github.com/achristmascarl/rainfrog/releases/download/${tag}/rainfrog-${tag}-x86_64-pc-windows-msvc.tar.gz",
                        },
                    },
                },
            },
        },
    },

    xpm = {
        source = "https://github.com/achristmascarl/rainfrog/releases/download/v${version}/rainfrog-v${version}-${arch_alias}.tar.gz",
        linux = {
            ["latest"] = { ref = "0.4.7" },
            ["0.4.7"] = {
                arch_alias = {
                    x86_64 = "x86_64-unknown-linux-musl",
                    aarch64 = "aarch64-unknown-linux-musl",
                },
                sha256 = {
                    x86_64 = "b208d72a7e8c65e298ade5ee14cd05b831c106167947c701e8f3465be790927a",
                    aarch64 = "c9db5df7d103faf4ccbff07371f2cdea8c4f0a26c542185c6fa50d3df3d69228",
                },
            },
        },
        macosx = {
            ["latest"] = { ref = "0.4.7" },
            ["0.4.7"] = {
                arch_alias = {
                    x86_64 = "x86_64-apple-darwin",
                    aarch64 = "aarch64-apple-darwin",
                },
                sha256 = {
                    x86_64 = "a1a49097f1627241c521dcbfcd98c5c15d7e8949cc0139dcc8eed058ea00b9c9",
                    aarch64 = "09ceaa811d99eafb449d7d4aac4d21a50403c275138add1a8259215f73be6352",
                },
            },
        },
        windows = {
            deps = { runtime = { "xim:vcruntime" } },
            ["latest"] = { ref = "0.4.7" },
            ["0.4.7"] = {
                arch_alias = { x86_64 = "x86_64-pc-windows-msvc" },
                sha256 = {
                    x86_64 = "9b50e029621dfefd6eaf68a8e6f1c8ed9a94ac424938e864a70f02051f169b26",
                },
            },
        },
    },
}

import("xim.libxpkg.fs")
import("xim.libxpkg.pkginfo")
import("xim.libxpkg.system")
import("xim.libxpkg.xvm")
import("xim.pkgindex.payload")
import("xim.pkgindex.shell")

local function is_windows(archive, dir)
    return os.getenv("OS") == "Windows_NT"
        or tostring(dir):match("^[A-Za-z]:") ~= nil
        or tostring(archive):match("%-pc%-windows%-msvc%.tar%.gz$") ~= nil
end

local function executable_name()
    local archive = tostring(pkginfo.install_file() or "")
    local dir = tostring(pkginfo.install_dir() or "")
    return is_windows(archive, dir) and "rainfrog.exe" or "rainfrog"
end

function installed()
    return payload.present({ executable_name() })
end

function install()
    local archive = tostring(pkginfo.install_file() or "")
    if archive == "" then
        error("rainfrog: install_file is empty")
    end

    local normalized = archive:gsub("\\", "/")
    local filename = normalized:match("([^/]+)$") or ""
    local stem = filename:gsub("%.tar%.gz$", "")
    if stem == filename then
        error("rainfrog: expected a .tar.gz release archive, got " .. filename)
    end

    local dir = pkginfo.install_dir()
    local exe = executable_name()
    local parent = normalized:match("^(.*)/[^/]+$") or "."

    os.tryrm(dir)
    fs.mkdir_p(dir)
    local source = parent .. "/" .. exe
    if not os.isfile(source) then
        error("rainfrog: extracted executable is missing at " .. source)
    end
    os.mv(source, dir .. "/" .. exe)
    if exe == "rainfrog.exe" then
        if not pkginfo.dep_install_dir then
            error("rainfrog: xim:vcruntime runtime dependency lookup is unavailable")
        end
        local crt = assert(pkginfo.dep_install_dir("xim:vcruntime"),
                           "rainfrog: xim:vcruntime payload directory is missing")
        local dlls = fs.files(crt .. "/bin") or {}
        if #dlls == 0 then
            error("rainfrog: no vcruntime DLLs found in " .. crt .. "/bin")
        end
        for _, dll in ipairs(dlls) do
            os.cp(dll, dir)
        end
    else
        shell.exec({ "chmod", "+x", dir .. "/" .. exe })
    end

    payload.require({ exe })
    return true
end

function config()
    xvm.add("rainfrog", { bindir = pkginfo.install_dir() })
    return true
end

function uninstall()
    xvm.remove("rainfrog")
    return true
end

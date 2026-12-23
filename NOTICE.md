# Notices

RoN-RV-Debugger itself is licensed under the Mozilla Public License 2.0 (`LICENSE`); rondbg, from which the engine is copied, is the same project's own code.

`RoN-Debugger.exe` carries the third-party parts listed below. Some sit inside the exe itself. The
others are in its payload, which the exe unpacks into `%LOCALAPPDATA%\RoN-RV-Debugger\runtime\<build>\`;
the folders named below are the payload's. Each part's full licence text is in `notices\`, one file each,
and that folder ships in the payload too.

## Python 3.14.8

- **Licence:** PSF License Version 2. The same file holds the extra conditions of the Windows build and
  the licences of the libraries it bundles (bzip2, libffi, Zstandard and others).
- **Where:** payload `python\`: Python's Windows embeddable package, unchanged except that
  `python314._pth` also lists `Lib\site-packages`.
- **Text:** `notices\python-LICENSE.txt`, the package's own `LICENSE.txt` (which also stays in `python\`).
- **Source:** https://www.python.org/ftp/python/3.14.8/python-3.14.8-embed-amd64.zip, SHA-256
  `a93abe456ab01bd96d7a085b3cdb6566b3063f4241360d114142fbdb07f0a310` as python.org publishes it.

## Frida 17.27.4

- **Licence:** wxWindows Library Licence, Version 3.1.
- **Where:** payload `python\Lib\site-packages\frida\`: the Python bindings and `_frida.pyd`, which holds
  Frida's core, including the helper programs it writes to a temporary folder while it works.
- **Text:** `notices\frida-LICENSE.txt`, the wheel's `licenses\COPYING`. The payload build copies it from
  the wheel that ships.
- **Source:** https://pypi.org/project/frida/17.27.4/, the wheel
  `frida-17.27.4-cp37-abi3-win_amd64.whl`, SHA-256
  `9958304b63ee29fc27a67513a29b8f68e448f5e0aa6730f6bc20ac5594d44f69` as PyPI publishes it. Code:
  https://github.com/frida/frida.

## mini-racer 0.14.1, with V8 and ICU

- **Licence:** ISC (mini-racer); V8 under its BSD licence; ICU's data under the Unicode License V3.
- **Where:** payload `python\Lib\site-packages\py_mini_racer\`: Code Mode's JavaScript sandbox, with V8
  linked into `mini_racer.dll` and ICU's `icudtl.dat` beside it.
- **Text:** `notices\mini-racer.txt`, the wheel's own licence file, which the payload build copies from the
  wheel that ships; `notices\v8.txt` and `notices\icu.txt`.
- **Source:** https://pypi.org/project/mini-racer/0.14.1/, the wheel
  `mini_racer-0.14.1-py3-none-win_amd64.whl`, SHA-256
  `4abd58c62c9955988dbc0cbf5a798914334fe570d2b192f8890bec20135ab6d1` as PyPI publishes it.

## TypeScript 5.9.3

- **Licence:** Apache License 2.0, with the third-party notices the package carries.
- **Where:** payload `engine\vendor\typescript.js`, the compiler that turns Code Mode's programs into
  JavaScript.
- **Text:** `notices\typescript.txt` (the package's `LICENSE.txt`) and
  `notices\typescript-ThirdPartyNoticeText.txt` (its `ThirdPartyNoticeText.txt`), both copied unchanged from
  the tarball that ships.
- **Source:** https://registry.npmjs.org/typescript/-/typescript-5.9.3.tgz, SHA-256
  `10e108c9cf7d5f2879053dff18515fb405abf2ccef63eaaf017d9c571687a1d3` as the npm registry serves it.

## Microsoft Edge WebView2 SDK 1.0.4314.35

- **Licence:** the SDK's own licence, a BSD-style licence from Microsoft Corporation.
- **Where:** inside the exe: `Microsoft.Web.WebView2.Core.dll` and the native `WebView2Loader.dll`, which
  .NET unpacks to `%TEMP%\.net\RoN-Debugger\` when the exe starts.
- **Text:** `notices\webview2-LICENSE.txt`, the NuGet package's `LICENSE.txt`. The package's `NOTICE.txt`
  covers Antlr3.Runtime and StringTemplate4, which sit only in its `tools\wv2winrt` code generator and are
  not shipped.
- **Source:** https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4314.35
- The WebView2 Runtime itself is not shipped: Windows 11 has it, and on Windows 10 it comes from Microsoft.

## xterm.js 6.0.0 and its fit add-on 0.11.0

- **Licence:** MIT, for both. The fit add-on comes from the same repository and authors under the same
  terms; its own licence file differs only in its copyright line, so it ships as a second file.
- **Where:** payload `ui\vendor\xterm\` (`xterm.js`, `xterm.css` and the add-on's `addon-fit.js`).
- **Text:** `notices\xterm-LICENSE.txt` (xterm.js) and `notices\xterm-addon-fit-LICENSE.txt` (the add-on).
- **Source:** https://github.com/xtermjs/xterm.js (`LICENSE` and `addons/addon-fit/LICENSE`), published on
  npm as `@xterm/xterm` and `@xterm/addon-fit`.

## .NET runtime and ASP.NET Core 10.0

- **Licence:** MIT, with the third-party notices of each repository.
- **Where:** inside the exe, a self-contained single file: the .NET runtime and libraries, and ASP.NET Core,
  whose Kestrel server serves the window's page on the loopback address. The exact version is the runtime
  packs of the SDK that builds the exe: with SDK 10.0.404, `Microsoft.NETCore.App.Runtime.win-x64` and
  `Microsoft.AspNetCore.App.Runtime.win-x64` 10.0.15.
- **Text:** `notices\dotnet-LICENSE.txt` (the MIT text, the same in both repositories),
  `notices\dotnet-THIRD-PARTY-NOTICES.txt` (from dotnet/runtime) and
  `notices\aspnetcore-THIRD-PARTY-NOTICES.txt` (from dotnet/aspnetcore, which lists other parts).
- **Source:** https://github.com/dotnet/runtime and https://github.com/dotnet/aspnetcore, branch
  `release/10.0`.

## MinGW-w64 runtime

- **Licence:** mostly the Zope Public License 2.1; the file lists every licence and notice that applies
  when a program is statically linked against the runtime.
- **Where:** linked into the capture DLL, payload `engine\capture\build\rondbg_cap.dll`: its start-up code
  and its pseudo-relocation support. zig cc builds the DLL for `x86-windows-gnu` from the MinGW-w64 files
  that come with zig 0.17.1.
- **How this was checked:** the DLL's imports include the C runtime calls that MinGW-w64's DLL start-up
  code makes (`_initterm`, `_initialize_onexit_table`, `_register_onexit_function` and
  `_execute_onexit_table` from the Universal C Runtime, and `VirtualQuery` for the relocations), and the
  DLL holds MinGW-w64's runtime error messages (`Mingw-w64 runtime failure`, the pseudo-relocation
  errors). Its other imports are Windows' own DLLs: `kernel32`, `ole32` and the Universal C Runtime.
- **Text:** `notices\mingw-w64-LICENSE.txt`, the runtime licence file meant for such programs.
- **Source:** https://github.com/mingw-w64/mingw-w64
  (`COPYING.MinGW-w64-runtime/COPYING.MinGW-w64-runtime.txt`).

## Zig's compiler-rt

- **Licence:** MIT (Expat).
- **Where:** linked into the capture DLL as well. zig cc adds its compiler-rt for the helpers a target
  lacks; on 32-bit x86 the capture code's 64-bit divisions need one, and the DLL holds a function of that
  shape.
- **Text:** `notices\zig-LICENSE.txt`, Zig's licence, from the `ziglang` 0.17.1 package that builds the DLL.
- **Source:** https://ziglang.org

## Play handbook (`strategy.md`), from the Rise of Nations Wiki

- **Licence:** Creative Commons Attribution-ShareAlike (CC BY-SA), https://www.fandom.com/licensing. The file
  `strategy.md` stays under it; it is not covered by the Mozilla Public License.
- **Where:** the agent's files, which the exe writes into the agent's folder.
- **Changes:** text by the wiki's contributors, shortened, reworded, and corrected with the game's own data.
- **Source:** https://riseofnations.fandom.com.

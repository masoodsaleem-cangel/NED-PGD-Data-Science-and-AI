"""Build a per-user, offline Windows x64 MSI using Python and Windows' MSI APIs.

Only fixed application files are staged. No model, trace or source directory is
enumerated into the package. Invoke via Build-MSI.cmd or see --help.
"""
import argparse
import ctypes as C
from contextlib import contextmanager
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile

if sys.platform != "win32":
    raise SystemExit("Build the MSI on Windows.")
ROOT = Path(__file__).resolve().parents[1]
FAMILY = uuid.UUID("4ad54c94-6730-4437-9fe0-c121c6842470")
VERSION = re.search(r"project\(TokenScope VERSION (\d+\.\d+\.\d+)", (ROOT/"CMakeLists.txt").read_text()).group(1)
NAME = f"TokenScope-{VERSION}-x64.msi"
CRT_NAMES = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
msi = C.WinDLL("msi")
U, I, S, P = C.c_uint, C.c_int, C.c_wchar_p, C.c_void_p
H = C.POINTER(U)


def api(name, *args):
    func = getattr(msi, "Msi" + name)
    func.argtypes, func.restype = args, U
    return func


opendb = api("OpenDatabaseW", S, P, H)
openview = api("DatabaseOpenViewW", U, S, H)
execute = api("ViewExecute", U, U)
fetch = api("ViewFetch", U, H)
commit = api("DatabaseCommit", U)
close = api("CloseHandle", U)
make_record = api("CreateRecord", U)
set_text = api("RecordSetStringW", U, U, S)
set_int = api("RecordSetInteger", U, U, I)
set_stream = api("RecordSetStreamW", U, U, S)
get_text = api("RecordGetStringW", U, U, S, H)
get_summary = api("GetSummaryInformationW", U, S, U, H)
set_prop = api("SummaryInfoSetPropertyW", U, U, U, I, P, S)
persist = api("SummaryInfoPersist", U)
last_error = api("GetLastErrorRecord")
format_record = api("FormatRecordW", U, U, S, H)
get_version = api("GetFileVersionW", S, S, H, S, H)


def check(rc, operation="MSI"):
    if not rc:
        return
    record = last_error()
    msg = C.create_unicode_buffer(2048)
    if record:
        format_record(0, record, msg, C.byref(U(len(msg))))
        close(record)
    raise RuntimeError(f"{operation} failed ({rc}): {msg.value or C.FormatError(rc)}")


@contextmanager
def database(path, create=False):
    db = U()
    check(opendb(str(path), 3 if create else 0, C.byref(db)), "Open database")
    try:
        yield db
        if create:
            check(commit(db), "Commit database")
    finally:
        close(db)


def sql(db, statement, args=(), columns=0):
    view, record = U(), 0
    check(openview(db, statement, C.byref(view)), statement)
    try:
        if args:
            record = make_record(len(args))
            if not record:
                raise MemoryError("Cannot allocate MSI row")
            for n, val in enumerate(args, 1):
                if val is None:
                    continue
                if isinstance(val, Path):
                    check(set_stream(record, n, str(val)))
                elif isinstance(val, int):
                    check(set_int(record, n, val))
                else:
                    check(set_text(record, n, val))
        check(execute(view, record), statement)
        rows = []
        if columns:
            while True:
                row = U()
                rc = fetch(view, C.byref(row))
                if rc == 259:  # ERROR_NO_MORE_ITEMS
                    break
                check(rc)
                try:
                    fields = []
                    for n in range(1, columns + 1):
                        buf = C.create_unicode_buffer(1024)
                        check(get_text(row, n, buf, C.byref(U(len(buf)))))
                        fields.append(buf.value)
                    rows.append(tuple(fields))
                finally:
                    close(row)
        return rows
    finally:
        if record:
            close(record)
        close(view)


def table(db, name, definition, rows, keys=1):
    # Windows Installer IDT column types. Uppercase indicates a nullable column.
    names, specs = [], []
    for field in definition.split():
        column, spec = field.split(":")
        kind, size = spec[0], int(spec[1:])
        field_type = {"s": f"CHAR({size})", "l": f"CHAR({size})",
                      "i": "SHORT" if size == 2 else "LONG", "v": "OBJECT"}[kind.lower()]
        if kind.islower():
            field_type += " NOT NULL"
        if kind.lower() == "l":
            field_type += " LOCALIZABLE"
        names.append(f"`{column}`")
        specs.append(f"{names[-1]} {field_type}")
    if name != "_Streams":
        sql(db, f"CREATE TABLE `{name}` ({', '.join(specs)} PRIMARY KEY {', '.join(names[:keys])})")
    statement = f"INSERT INTO `{name}` ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})"
    for row in rows:
        if len(row) != len(names):
            raise ValueError(f"Invalid {name} row: {row}")
        sql(db, statement, row)


def guid(label):
    return "{" + str(uuid.uuid5(FAMILY, label)).upper() + "}"


def summary(db):
    h = U()
    check(get_summary(db, None, 16, C.byref(h)))
    try:
        fields = {1: 1252, 2: "Installation Database", 3: "TokenScope", 4: "TokenScope",
                  5: "Installer,MSI,TokenScope", 6: "TokenScope for Windows x64",
                  7: "x64;1033", 9: "{" + str(uuid.uuid4()).upper() + "}",
                  14: 500, 15: 10, 18: "TokenScope MSI builder", 19: 2}
        for key, value in fields.items():
            # 10 = compressed cabinet, non-elevated per-user installation.
            if isinstance(value, int):
                check(set_prop(h, key, 2 if key == 1 else 3, value, None, None))
            else:
                check(set_prop(h, key, 30, 0, None, value))
        check(persist(h))
    finally:
        close(h)


def file_version(path):
    buf = C.create_unicode_buffer(80)
    rc = get_version(str(path), buf, C.byref(U(len(buf))), None, None)
    if rc in (1006, 1812, 1813, 1814):  # Unversioned file
        return None
    check(rc, "Read file version for " + path.name)
    return buf.value or None


def collect_files(bin_dir, viewer, scratch, crt_dir):
    files = [viewer, bin_dir/"Capture.exe", bin_dir/"llama.dll", bin_dir/"ggml.dll",
             bin_dir/"ggml-base.dll", bin_dir/"libomp.dll", bin_dir/"ggml-vulkan.dll"]
    cpu = sorted(bin_dir.glob("ggml-cpu-*.dll"))
    if not (bin_dir/"ggml-cpu-x64.dll").is_file():
        raise SystemExit("The matching llama.cpp x64 CPU backends are missing.")
    files.extend(cpu)
    if crt_dir:
        files.extend(crt_dir/name for name in CRT_NAMES)
    for path in files:
        if not path.is_file():
            raise SystemExit(f"Missing runtime file: {path}")
        with path.open("rb") as fp:
            if fp.read(2) != b"MZ":
                raise SystemExit(f"Invalid Windows executable: {path}")
            fp.seek(60)
            fp.seek(int.from_bytes(fp.read(4), "little"))
            if fp.read(6) != b"PE\x00\x00\x64\x86":
                raise SystemExit(f"Expected a Windows x64 executable: {path}")
    if file_version(viewer) != VERSION + ".0":
        raise SystemExit(f"Rebuild the TokenScope {VERSION} viewer before packaging.")
    notices = scratch/"ThirdPartyNotices.txt"
    with notices.open("w", encoding="utf8") as out:
        for credit, path in [
            ("llama.cpp", ROOT/"bin/LICENSE-llama.cpp.txt"),
            ("LLVM OpenMP", ROOT/"bin/LICENSE-LLVM-OpenMP"),
            ("GLFW", ROOT/"vendor/glfw/LICENSE.md"),
            ("GLAD", ROOT/"vendor/glad/LICENSE"),
            ("Dear ImGui", ROOT/"vendor/imgui/LICENSE.txt"),
            ("nlohmann/json", ROOT/"vendor/json/LICENSE.MIT")
        ]:
            out.write(credit + "\n\n" + path.read_text(encoding="utf-8-sig") + "\n\n")
    files.append(notices)
    return {"f_" + re.sub("[^a-zA-Z0-9_]", "_", p.name): p for p in files}


def cabinet(files, scratch):
    # Local ASCII aliases keep MakeCab independent of spaces and the user's code page.
    lines = [".OPTION EXPLICIT", ".Set CabinetNameTemplate=payload.cab", ".Set DiskDirectory1=.",
             ".Set MaxDiskSize=0", ".Set MaxCabinetSize=0", ".Set Cabinet=ON",
             ".Set Compress=ON", ".Set CompressionType=LZX", ".Set CompressionMemory=19",
             ".Set InfFileName=build.inf", ".Set RptFileName=build.rpt"]
    for key, path in files.items():
        shutil.copyfile(path, scratch/key)
        lines.append(f"{key} {key}")
    (scratch/"files.ddf").write_text("\n".join(lines) + "\n", encoding="ascii")
    r = subprocess.run(["makecab.exe", "/F", "files.ddf"], cwd=scratch,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode or not (scratch/"payload.cab").is_file():
        raise RuntimeError(r.stdout.decode(errors="replace")[-2000:])
    return scratch/"payload.cab"


def build_msi(db, files, cab):
    summary(db)
    upgrade = "{" + str(FAMILY).upper() + "}"
    props = {"ProductName": "TokenScope", "ProductLanguage": "1033",
             "ProductCode": guid("product/" + VERSION), "ProductVersion": VERSION,
             "UpgradeCode": upgrade, "Manufacturer": "TokenScope",
             "INSTALLLEVEL": "1", "ARPPRODUCTICON": "TokenScope.ico", "ARPNOMODIFY": "1",
             "ARPCOMMENTS": "Visualize a local GGUF model in 3D.",
             "SecureCustomProperties": "OLDPRODUCTS;NEWERPRODUCTS", "LIMITUI": "1"}
    table(db, "Property", "Property:s72 Value:l0", props.items())
    table(db, "Icon", "Name:s72 Data:v0", [("TokenScope.ico", ROOT/"src/ts.ico")])
    table(db, "Directory", "Directory:s72 Directory_Parent:S72 DefaultDir:l255", [
        ("TARGETDIR", None, "SourceDir"), ("LocalAppDataFolder", "TARGETDIR", "."),
        ("AppPrograms", "LocalAppDataFolder", "Programs"),
        ("INSTALLDIR", "AppPrograms", "TOKENS~1|TokenScope"),
        ("ProgramMenuFolder", "TARGETDIR", "."), ("DesktopFolder", "TARGETDIR", ".")])
    table(db, "Feature", "Feature:s38 Feature_Parent:S38 Title:L64 Description:L255 Display:I2 "
          "Level:i2 Directory_:S72 Attributes:i2",
          [("Main", None, "TokenScope", "Viewer and local GGUF runtime", 1, 1, "INSTALLDIR", 0)])
    components, registers, payload = [], [], []
    for seq, (key, path) in enumerate(files.items(), 1):
        component, reg = "c_" + key, "reg_" + key
        # 64-bit, per-user registry key path. Each managed file has a stable component ID.
        components.append((component, guid("file/" + path.name.lower()), "INSTALLDIR", 260, None, reg))
        registers.append((reg, 1, r"Software\TokenScope\Installer", key, "[ProductVersion]", component))
        short = f"TS{seq:06d}" + path.suffix.upper()[:4]
        payload.append((key, component, short + "|" + path.name, path.stat().st_size,
                        file_version(path) if path.suffix.lower() != ".txt" else None,
                        None, 512, seq))
    table(db, "Component", "Component:s72 ComponentId:S38 Directory_:s72 Attributes:i2 Condition:S255 KeyPath:S72", components)
    table(db, "FeatureComponents", "Feature_:s38 Component_:s72", [("Main", c[0]) for c in components], 2)
    table(db, "Registry", "Registry:s72 Root:i2 Key:l255 Name:L255 Value:L0 Component_:s72", registers)
    table(db, "File", "File:s72 Component_:s72 FileName:l255 FileSize:i4 Version:S72 Language:S20 Attributes:I2 Sequence:i2", payload)
    table(db, "Media", "DiskId:i2 LastSequence:i2 DiskPrompt:L64 Cabinet:S255 VolumeLabel:S32 Source:S72",
          [(1, len(payload), None, "#payload.cab", None, None)])
    table(db, "_Streams", "Name:s62 Data:v0", [("payload.cab", cab)])
    main_file = "f_TokenScope_exe"
    table(db, "Shortcut", "Shortcut:s72 Directory_:s72 Name:l128 Component_:s72 Target:s72 Arguments:S255 "
          "Description:L255 Hotkey:I2 Icon_:S72 IconIndex:I2 ShowCmd:I2 WkDir:S72",
          [(place + "_link", place, "TOKENS~1|TokenScope", "c_" + main_file, "[#" + main_file + "]",
            None, "TokenScope - LLM Embedding Visualizer", None, None, None, 1, "INSTALLDIR")
           for place in ("ProgramMenuFolder", "DesktopFolder")])
    table(db, "RemoveFile", "FileKey:s72 Component_:s72 FileName:L255 DirProperty:s72 InstallMode:i2",
          [("RemoveEmptyAppDir", "c_" + main_file, None, "INSTALLDIR", 2)])
    table(db, "Upgrade", "UpgradeCode:s38 VersionMin:S20 VersionMax:S20 Language:S255 Attributes:i4 "
          "Remove:S255 ActionProperty:s72", [
              (upgrade, None, VERSION, None, 0, None, "OLDPRODUCTS"),
              (upgrade, VERSION, None, None, 2, None, "NEWERPRODUCTS")], 5)
    table(db, "LaunchCondition", "Condition:s255 Description:l255", [
        ("Installed OR VersionNT64", "TokenScope requires 64-bit Windows."),
        ("Installed OR NOT NEWERPRODUCTS", "A newer version of TokenScope is already installed.")])
    seq_def = "Action:s72 Condition:S255 Sequence:I2"
    costing = [("CostInitialize", None, 800), ("FileCost", None, 900), ("CostFinalize", None, 1000)]
    begin = [("InstallValidate", None, 1400), ("InstallInitialize", None, 1500)]
    install = [("InstallFiles", None, 4000)]
    end = [("InstallFinalize", None, 6600)]
    table(db, "InstallExecuteSequence", seq_def, [
        ("FindRelatedProducts", "NOT Installed", 25), ("LaunchConditions", None, 100),
        ("ValidateProductID", None, 700)] + costing + begin + [
        ("RemoveExistingProducts", "OLDPRODUCTS", 1510), ("ProcessComponents", None, 1600),
        ("UnpublishFeatures", None, 1800), ("RemoveRegistryValues", None, 2600),
        ("RemoveShortcuts", None, 3200), ("RemoveFiles", None, 3500),
        ("RemoveFolders", None, 3600), ("CreateFolders", None, 3700)] + install + [
        ("CreateShortcuts", None, 4500), ("WriteRegistryValues", None, 5000),
        ("RegisterUser", None, 6000), ("RegisterProduct", None, 6100),
        ("PublishFeatures", None, 6300), ("PublishProduct", None, 6400)] + end)
    table(db, "AdminExecuteSequence", seq_def, costing + begin + [("InstallAdminPackage", None, 3900)] + install + end)
    table(db, "AdminUISequence", seq_def, costing + [("ExecuteAction", None, 1300)])
    table(db, "InstallUISequence", seq_def, [
        ("FindRelatedProducts", "NOT Installed", 25), ("LaunchConditions", None, 100)]
        + costing + [("ExecuteAction", None, 1300)])
    table(db, "ActionText", "Action:s72 Description:L0 Template:L0", [
        ("InstallFiles", "Installing TokenScope", "Copying [1]"),
        ("RemoveFiles", "Removing TokenScope", "Removing [1]"),
        ("CreateShortcuts", "Creating TokenScope shortcuts", "[1]"),
        ("RemoveShortcuts", "Removing TokenScope shortcuts", "[1]")])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=ROOT/"bin", help="Matching Capture.exe and llama.cpp runtime")
    parser.add_argument("--viewer", type=Path, help="Freshly built TokenScope.exe")
    parser.add_argument("--out", type=Path, default=ROOT/"dist", help="MSI output folder")
    parser.add_argument("--crt-dir", type=Path, help="Optional licensed Visual C++ x64 application-local CRT directory")
    parser.add_argument("--portable", action="store_true", help="Also write an app-only portable ZIP using the same file list")
    args = parser.parse_args()
    out, runtime = args.out.resolve(), args.bin.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out, prefix="msi-build-") as tmp:
        scratch = Path(tmp)
        files = collect_files(runtime, (args.viewer or runtime/"TokenScope.exe").resolve(), scratch,
                              args.crt_dir.resolve() if args.crt_dir else None)
        print(f"Compressing {len(files)} application files. No GGUF models are included.", flush=True)
        cab = cabinet(files, scratch)
        result = scratch/NAME
        with database(result, create=True) as db:
            build_msi(db, files, cab)
        # Reopen the committed file and verify the exact payload and both shortcuts.
        with database(result) as db:
            actual = sql(db, "SELECT `File`, `FileSize` FROM `File`", columns=2)
            if dict(actual) != {key: str(path.stat().st_size) for key, path in files.items()}:
                raise RuntimeError("The installer file list does not match the expected runtime.")
            if len(sql(db, "SELECT `Shortcut` FROM `Shortcut`", columns=1)) != 2:
                raise RuntimeError("Missing shortcuts")
        digest = hashlib.sha256(result.read_bytes()).hexdigest()
        target = out/NAME
        result.replace(target)
        if args.portable:
            portable = scratch / f"TokenScope-{VERSION}-portable-x64.zip"
            with zipfile.ZipFile(portable, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
                for path in files.values():
                    archive.write(path, "TokenScope/" + path.name)
            with zipfile.ZipFile(portable) as archive:
                if archive.testzip() is not None or len(archive.namelist()) != len(files):
                    raise RuntimeError("Portable ZIP did not pass verification.")
            portable.replace(out/portable.name)
            print(f"Portable ZIP {out/portable.name}")
        print(f"Built {target} ({target.stat().st_size / 1e6:.1f} MB)\nSHA-256 {digest}")


if __name__ == "__main__":
    main()


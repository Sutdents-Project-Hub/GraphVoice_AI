"""Build on the target OS. Downloaded inputs are pinned and verified before use."""

import argparse
import hashlib
import importlib.metadata
import json
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
REPO = BACKEND.parent
MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"


def run(*args: str | Path) -> None:
    subprocess.run(args, check=True)


def prepare(work: Path) -> Path:
    for name, (url, expected) in json.loads((HERE / "sources.json").read_text()).items():
        output = work / name
        if not output.exists():
            run("curl.exe" if WIN else "curl", "-fsSL", "--retry", "4", "-o", output, url)
        with output.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unverified input: {name}")

    with tarfile.open(work / "whisper.tgz") as tar:
        tar.extractall(work, filter="data")
    native = work / "native"
    run(
        "cmake",
        "-S",
        work / "whisper.cpp-1.9.1",
        "-B",
        native,
        "-DCMAKE_BUILD_TYPE=Release",
        *(
            ["-DCMAKE_POLICY_DEFAULT_CMP0091=NEW", "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded"]
            if WIN
            else []
        ),
        *(["-DCMAKE_OSX_DEPLOYMENT_TARGET=15.0"] if MAC else []),
        "-DBUILD_SHARED_LIBS=OFF",
        "-DWHISPER_BUILD_SERVER=OFF",
        "-DWHISPER_BUILD_TESTS=OFF",
        "-DGGML_NATIVE=OFF",
        "-DGGML_OPENMP=OFF",
        "-DGGML_METAL=OFF",
        "-DGGML_ACCELERATE=OFF",
        "-DGGML_AVX2=OFF",
        "-DGGML_FMA=OFF",
        "-DGGML_F16C=OFF",
        "-DGGML_BMI2=OFF",
        "-DGGML_AVX=OFF",
        "-DGGML_SSE42=OFF",
        "-DGGML_CCACHE=OFF",
    )
    run("cmake", "--build", native, "--target", "whisper-cli", "--config", "Release", "--parallel", "4")
    return native / "bin" / ("Release/whisper-cli.exe" if WIN else "whisper-cli")


def notices(work: Path, fonts: Path) -> None:
    js = REPO / "web/node_modules"
    files = [
        (name, work / name)
        for name in json.loads((HERE / "sources.json").read_text())
        if name.endswith("-license")
    ]
    files.extend(
        [
            ("whisper.cpp 1.9.1", work / "whisper.cpp-1.9.1/LICENSE"),
            ("DejaVu Sans", fonts / "LICENSE_DEJAVU"),
            ("Next.js", js / "next/license.md"),
            ("React", js / "react/LICENSE"),
            ("React DOM", js / "react-dom/LICENSE"),
        ]
    )
    for dist in importlib.metadata.distributions():
        for f in dist.files or ():
            if ".dist-info/" in str(f) and f.name.lower().startswith(("license", "copying", "notice")):
                files.append((f"{dist.name} {dist.version}", Path(f.locate())))
    with (work / "notices.txt").open("w", encoding="utf-8") as stream:
        print("GraphVoice_AI • Third-party components and build tools", file=stream)
        print("This software is based in part on the work of the Independent JPEG Group.", file=stream)
        for name, path in sorted(files):
            print("\n", name, "\n", path.read_text(encoding="utf-8", errors="replace"), file=stream)


def package(work: Path, web: Path, cli: Path) -> None:
    import matplotlib

    sys.path.insert(0, str(BACKEND))
    from app.evaluation_summary import (
        ASR_ARCHIVE,
        CHART_ARCHIVES,
        EVIDENCE_ROOT,
        FRESH_PAIR,
        SUPPLEMENTARY_CONDITIONS,
    )

    fonts = Path(matplotlib.get_data_path()) / "fonts/ttf"
    notices(work, fonts)
    if not (web / "index.html").is_file():
        raise RuntimeError("Build web/out with NEXT_PUBLIC_GRAPHVOICE_DESKTOP=1 first")
    if not (web / "practice.html").is_file():  # 由 web/public/practice.html 隨靜態匯出產生
        raise RuntimeError("web/out/practice.html is missing; rebuild web/out")
    data = [
        (web, "site"),
        (work / "notices.txt", "site"),
        (work / "eng.traineddata", "models"),
        (work / "ggml-base.bin", "models"),
        (fonts / "DejaVuSans.ttf", "fonts"),
        (BACKEND / "prompts", "prompts"),
    ]
    for name in (*CHART_ARCHIVES, ASR_ARCHIVE, *(item[0] for item in SUPPLEMENTARY_CONDITIONS)):
        path = EVIDENCE_ROOT / ("ocr-26-20261213" if name in FRESH_PAIR else "") / name
        for file in ("summary.json", "manifest.json"):
            if (path / file).is_file():
                data.append((path / file, str(path.relative_to(BACKEND))))

    dist = work / "dist"
    args = [
        "--noconfirm",
        "--clean",
        "--noupx",
        "--name",
        "GraphVoice",
        "--paths",
        str(BACKEND),
        "--distpath",
        str(dist),
        "--workpath",
        str(work / "obj"),
        "--specpath",
        str(work),
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "tkinter",
        "--collect-binaries",
        "tesserocr",
        "--add-binary",
        f"{cli}:bin",
    ]
    if WIN:
        import tesserocr

        libs = Path(tesserocr.__file__).parent.parent / "tesserocr.libs"
        for item in libs.glob("*"):
            args.extend(
                ["--add-binary" if item.suffix.lower() == ".dll" else "--add-data", f"{item}:tesserocr.libs"]
            )
    for source, target in data:
        args.extend(["--add-data", f"{source}:{target}"])
    if WIN or MAC:
        icon = Image.new("RGBA", (1024, 1024))
        draw = ImageDraw.Draw(icon)
        draw.rounded_rectangle((0, 0, 1023, 1023), radius=192, fill="#2443b8")
        for points in [[(18, 15), (18, 47), (49, 47)], [(23, 38), (32, 28), (40, 33), (49, 21)]]:
            draw.line([(x * 16, y * 16) for x, y in points], "white", width=64, joint="curve")
        icon.save(work / "icon.png")
        args.extend(["--icon", str(work / "icon.png")])
    if MAC:
        args.extend(["--onedir", "--windowed", "--osx-bundle-identifier", "org.graphvoice.desktop"])
    else:
        args.append("--onefile")
    run(sys.executable, "-m", "PyInstaller", *args, HERE / "launch.py")

    release = work / "release"
    release.mkdir(exist_ok=True)
    if MAC:
        bundle = dist / "GraphVoice.app"
        run("codesign", "--force", "--deep", "--sign", "-", bundle)
        run("codesign", "--verify", "--deep", "--strict", bundle)
        run(bundle / "Contents/MacOS/GraphVoice", "--check")
        stage = Path(tempfile.mkdtemp(dir=work, prefix="image-"))
        shutil.move(bundle, stage / "GraphVoice.app")
        (stage / "Applications").symlink_to("/Applications", target_is_directory=True)
        arch = "AppleSilicon" if platform.machine() == "arm64" else "Intel"
        asset = release / f"GraphVoice-macOS-{arch}.dmg"
        run(
            "hdiutil",
            "create",
            "-volname",
            "GraphVoice",
            "-srcfolder",
            stage,
            "-format",
            "UDZO",
            "-ov",
            asset,
        )
        run("hdiutil", "verify", asset)
    else:
        asset = release / ("GraphVoice-Windows-x64.exe" if WIN else "GraphVoice-Linux-x64.run")
        shutil.copy2(dist / ("GraphVoice.exe" if WIN else "GraphVoice"), asset)
        run(asset, "--check")
    with asset.open("rb") as f:
        print(hashlib.file_digest(f, "sha256").hexdigest(), asset.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, default=REPO / "build/desktop")
    parser.add_argument("--web", type=Path, default=REPO / "web/out")
    opts = parser.parse_args()
    directory = opts.work.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    package(directory, opts.web.resolve(), prepare(directory))

#!/usr/bin/env python3
"""校验手工规则集成品。

手工成品不经过本项目编译，因此这里只检查可发布性：扩展名、文件名、
非空、大小上限和格式魔数。真正的语义校验由成品来源方负责。

用法：
    python3 scripts/validate_manual_rules.py
    python3 scripts/validate_manual_rules.py -v

退出码：0 = 通过，1 = 有 error。
"""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_FILE_SIZE = 95 * 1024 * 1024
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

@dataclass(frozen=True)
class TargetSpec:
    name: str
    directory: Path
    extension: str
    magic: bytes
    format_name: str


TARGETS = (
    TargetSpec(
        name="mihomo",
        directory=ROOT / "manual-rules" / "mihomo",
        extension=".mrs",
        magic=b"\x28\xb5\x2f\xfd",
        format_name="zstd-compressed mihomo rule set",
    ),
    TargetSpec(
        name="singbox",
        directory=ROOT / "manual-rules" / "singbox",
        extension=".srs",
        magic=b"SRS",
        format_name="sing-box binary rule set",
    ),
)

errors: list[str] = []
warnings: list[str] = []
stats = {"files": 0, "bytes": 0}


def error(message: str) -> None:
    errors.append(message)


def check_target(spec: TargetSpec, verbose: bool) -> None:
    directory = spec.directory
    ext = spec.extension
    magic = spec.magic
    fmt = spec.format_name

    if not directory.is_dir():
        error(f"{directory.relative_to(ROOT)}: 目录不存在")
        return

    seen: set[str] = set()
    files = sorted(p for p in directory.iterdir() if p.name != ".gitkeep")
    for path in files:
        rel = path.relative_to(ROOT)
        if path.is_symlink():
            error(f"{rel}: 不允许符号链接")
            continue
        if not path.is_file():
            error(f"{rel}: 只允许普通文件")
            continue
        if path.name.startswith("."):
            error(f"{rel}: 不允许隐藏文件；空目录占位只允许使用 .gitkeep")
            continue
        if path.suffix != ext:
            error(f"{rel}: {spec.name} 成品扩展名必须是 {ext}")
            continue
        if not SAFE_NAME.fullmatch(path.stem):
            error(f"{rel}: 文件名必须使用 ASCII 字母、数字、点、下划线或连字符")
            continue

        key = path.name.lower()
        if key in seen:
            error(f"{rel}: 文件名与其他文件仅大小写不同，可能在不同文件系统上冲突")
            continue
        seen.add(key)

        size = path.stat().st_size
        if size == 0:
            error(f"{rel}: 文件为空")
            continue
        if size > MAX_FILE_SIZE:
            error(f"{rel}: 文件 {size} 字节，超过 95 MiB 发布上限")
            continue

        with path.open("rb") as stream:
            head = stream.read(8)
        if not head.startswith(magic):
            error(f"{rel}: 魔数不匹配，不像 {fmt}")
            continue

        stats["files"] += 1
        stats["bytes"] += size
        if verbose:
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            print(f"{rel}  {size} bytes  sha256={digest.hexdigest()}")


def main() -> int:
    verbose = "-v" in sys.argv
    for spec in TARGETS:
        check_target(spec, verbose)

    for message in warnings:
        print(f"::warning::{message}")
    for message in errors:
        print(f"::error::{message}")

    print(
        f"\n汇总：手工成品 {stats['files']} 个 / {stats['bytes']} 字节，"
        f"error {len(errors)}，warning {len(warnings)}"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

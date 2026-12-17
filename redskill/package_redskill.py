"""从工程源码生成 RedSkill ZIP，并同步表单文案。仅使用 Python 3.10+ 标准库。"""
import ast
import hashlib
import re
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_ID = "xhs-product-selection-skill"
RELEASE = ROOT.parent / "redskill-release"
FORM = Path(__file__).with_name("RedSkill上架信息.md")

# 只分发经过确认的运行文件，避免误收新增的私人笔记、脚本或业务数据。
FILES = [
    "SKILL.md", "README.md", "assets/report-template.html", "assets/report-template.md",
    *("scripts/" + name + ".py" for name in (
        "analysis_metrics", "profit_scenarios", "project", "rank_products", "render_report",
    )),
    *("references/" + name + ".md" for name in (
        "category-discovery", "category-evaluation", "freshness", "html-report",
        "image-text-notes", "live-research", "manual-search-playbook", "persona-fit",
        "phone-stand-example", "product-evaluation", "profit-calculation", "review",
        "runtime", "scoring", "security", "storage", "video-notes",
    )),
]


def sources():
    entries = {}
    total = 0
    for name in sorted(FILES):
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"运行文件缺失或指向链接：{name}")
        size = path.stat().st_size
        total += size
        if size > 10_000_000 or total > 30_000_000:
            raise ValueError(f"超过单文件 10 MB 或总计 30 MB：{name}")
        data = path.read_bytes()
        text = data.decode("utf-8")
        if name == "SKILL.md" and text.splitlines()[:2] != ["---", f"name: {SKILL_ID}"]:
            raise ValueError("SKILL.md 的 name 与发布 ID 不一致")
        if path.suffix == ".py":
            ast.parse(text, filename=name, feature_version=(3, 10))
        if path.suffix == ".md":
            for link in re.findall(r"\]\(([^) #]+\.md)(?:#[^)]*)?\)", text):
                if "://" not in link and (path.parent / link).resolve() not in INCLUDED:
                    raise ValueError(f"{name} 引用了未打包的文档：{link}")
        entries[f"{SKILL_ID}/{name}"] = data
    return entries


INCLUDED = {ROOT / name for name in FILES}


def main():
    entries = sources()
    form = FORM.read_bytes()
    form.decode("utf-8")
    RELEASE.mkdir(exist_ok=True)
    if RELEASE.is_symlink():
        raise ValueError("请使用实际发布目录")
    target = RELEASE / f"{SKILL_ID}.zip"
    with tempfile.TemporaryDirectory(dir=RELEASE) as tmp:
        package = Path(tmp) / target.name
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in entries.items():
                info = zipfile.ZipInfo(name)
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
        if package.stat().st_size > 30_000_000:
            raise ValueError("ZIP 超过 30 MB")
        with zipfile.ZipFile(package) as archive:
            if archive.namelist() != list(entries) or any(
                archive.read(name) != data for name, data in entries.items()
            ):
                raise ValueError("ZIP 内容校验失败")
        copy = Path(tmp) / FORM.name
        copy.write_bytes(form)
        copy.replace(RELEASE / FORM.name)
        package.replace(target)
    print(f"{target}，共 {len(entries)} 个文件，{target.stat().st_size} 字节")
    print("SHA-256", hashlib.sha256(target.read_bytes()).hexdigest())
    print("上架信息", RELEASE / FORM.name)


if __name__ == "__main__":
    main()

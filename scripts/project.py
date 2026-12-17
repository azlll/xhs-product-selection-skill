"""本地任务目录、图片归档、可重建的报告索引与账号历史。"""
import argparse
import hashlib
import json
import re
import tempfile
from datetime import datetime
from html import escape
from pathlib import Path
from statistics import median
from urllib.parse import quote, urlsplit

from rank_products import WEIGHTS, number, instant

INSTALL = Path(__file__).resolve().parents[1]


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as f:
        f.write(text + "\n")
    Path(f.name).replace(path)


def safe(path):
    path = path.expanduser().resolve()
    if path == INSTALL or INSTALL in path.parents or path == Path(path.anchor):
        raise ValueError("请选择安装目录外的项目数据目录")
    return path


def output_dir(path):
    path = safe(path)
    if path == Path.home().resolve() or path in INSTALL.parents:
        raise ValueError("请选择独立的报告子目录")
    return path


def local(base, path):
    if base not in path.resolve().parents or path.is_symlink():
        raise ValueError("文件超出许可目录或为符号链接")
    return path


def public_source(value):
    """保留普通材料编号或去掉认证信息、参数和片段的公开地址。"""
    value = value.strip()
    if not value:
        raise ValueError("缺少来源")
    if re.match(r"^https?://", value, re.I):
        parts = urlsplit(value)
        host = parts.hostname
        if not host or re.search(r"[\s\\]", value):
            raise ValueError("请改用材料编号")
        host = f"[{host}]" if ":" in host else host
        port = f":{parts.port}" if parts.port is not None else ""
        return f"{parts.scheme}://{host}{port}{parts.path.split(';')[0]}"
    if not re.fullmatch(r"[\w .（）()、：-]{1,100}", value):
        raise ValueError("来源请使用公开 HTTP(S) 地址或简短材料编号")
    return value


def root_for(project, output):
    if output:
        root = output_dir(Path(output))
        if project and root == Path(project).expanduser().resolve():
            raise ValueError("输出根不能等于项目根")
        return root
    if not project:
        raise ValueError("请指定项目或输出根目录")
    base = safe(Path(project))
    config = read(local(base, base/".xhs-selection.json"), {})
    root = output_dir(base/Path(config.get("output_root","xhs-selection-reports")).expanduser())
    if base not in root.parents:
        raise ValueError("项目配置只能指定项目内子目录，外部专用目录请明确传 --output-root")
    return root


def slug(name):
    return re.sub(r'[^\w.-]+', '-', name.strip())[:60].strip(".-") or "未命名"


def new(root, topic, account="", category="", workflow=""):
    now = datetime.now().astimezone()
    prefix = now.strftime("%Y%m%d-%H%M%S-") + slug(topic)
    i = 1
    while True:
        dest = root/(prefix if i == 1 else f"{prefix}-{i}")
        try:
            dest.mkdir(parents=True)
            break
        except FileExistsError:
            i += 1
    (dest/"data").mkdir()
    save(dest/"manifest.json",dict(version=3, created_at=now.isoformat(), topic=topic,
                                    account=account, category=category, workflow=workflow, images=[]))
    save(dest/"data"/"deliverables.json", {"items":[]})
    return dest


def archive(task, file, source, kind, purpose):
    task = output_dir(task)
    source = public_source(source)
    manifest = read(local(task, task/"manifest.json"))
    if not manifest or not source or not purpose:
        raise ValueError("需要任务、图片出处与用途")
    b = file.read_bytes()
    if b.startswith(b"\xff\xd8\xff") and b"\xff\xda" in b and b.rfind(b"\xff\xd9") > b.find(b"\xff\xda"):
        ext = "jpg"
    elif b.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in b[-16:]:
        ext = "png"
    elif b[:4] == b"RIFF" and b[8:12] == b"WEBP" and len(b) >= 20:
        ext = "webp"
    else:
        raise ValueError("仅接受有效的 JPEG、PNG、WebP 格式标记")
    digest = hashlib.sha256(b).hexdigest()
    existing = next((m["path"] for m in manifest["images"] if m["sha256"] == digest), None)
    target = task/(existing or f"images/{kind}/{digest[:20]}.{ext}")
    if task.resolve() not in target.resolve().parents or target.is_symlink():
        raise ValueError("图片目录超出任务范围")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with target.open("xb") as f:
            f.write(b)
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        raise ValueError("已有图片与内容不符")
    rel = target.relative_to(task).as_posix()
    manifest["images"].append(dict(path=rel, sha256=digest, source=source, purpose=purpose,
                                   retrieved_at=datetime.now().astimezone().isoformat()))
    save(task/"manifest.json",manifest)
    return rel


def index(root):
    for name in ("index.html", "index.json"):
        local(root, root/name)
    if (root/"index.html").exists() and "<title>选品档案</title>" not in (root/"index.html").read_text(encoding="utf-8"):
        raise ValueError("输出目录存在其他首页，请指定专用目录")
    if (root/"index.json").exists() and not (root/"index.html").exists():
        raise ValueError("目录已有独立 index.json，请确认输出目录")
    items = []
    for folder in sorted(root.glob("*/"),reverse=True):
        if not folder.is_dir() or folder.is_symlink() or folder.name == "accounts":
            continue
        meta = read(local(folder, folder/"manifest.json"),{})
        doc = local(folder, folder/"report.md")
        if not (doc.exists() or meta or any(folder.rglob("*.md"))):
            continue
        body = doc.read_text(encoding="utf-8") if doc.exists() else ""
        def field(pattern, default):
            m = re.search(pattern,body,re.M)
            return m.group(1).strip() if m else default
        link = next((p for p in ("report.html","report.md") if (folder/p).is_file()),None)
        if link is None and meta.get("entrypoint"):
            link = meta["entrypoint"]
        if link is None:
            candidates = sorted(folder.rglob("*.md"))
            if candidates:
                link = candidates[0].relative_to(folder).as_posix()
        if link is None:
            link = "manifest.json" if meta else None
        if not link:
            continue
        if Path(link).is_absolute() or ".." in Path(link).parts or not local(folder, folder/link).is_file():
            raise ValueError("报告入口必须是任务内已有文件")
        item = dict(title=field(r"^# (.+)",meta.get("topic",folder.name)),
                    date=meta.get("created_at") or field(r"^> 生成时间[：:](.+)",folder.name[:8]),
                    account=meta.get("account",""),category=meta.get("category",""),
                    workflow=field(r"^> 工作流[：:](.+)",meta.get("workflow","")),
                    path=folder.name+"/"+link)
        items.append(item)
        if meta:
            meta["files"] = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
            if link:
                meta["entrypoint"] = link
            save(folder/"manifest.json",meta)
    items.sort(key=lambda row:row["date"],reverse=True)
    save(root/"index.json",items)
    rows = "".join('<li data-path="'+escape(r["path"])+'"><a href="'+quote(r["path"])+'">'+escape(r["title"])+'</a><br><small>'+
                   escape("  ·  ".join(filter(None,(r["date"][:10],r["category"],r["account"],r["workflow"]))))+
                   '</small></li>' for r in items)
    save(root/"index.html",'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>选品档案</title>
<style>body{max-width:900px;margin:7vh auto;padding:0 6%;font:16px/1.8 system-ui;color:#192b27;background:#fafaf7}
input{padding:12px;width:100%;box-sizing:border-box;font:inherit;border:1px solid #abbab5;border-radius:6px}
ul{padding:0}li{list-style:none;border-bottom:1px solid #dbdfdc;padding:20px 0}small{color:#54635e}
a{font-size:19px;color:#126254;font-weight:600;text-decoration:none}a:hover{text-decoration:underline}</style>
<h1>选品档案</h1><input aria-label="搜索记录" placeholder="搜索日期、账号、类目或工作流" type="search">
<ul>'''+rows+'''</ul><script>document.querySelector('input').oninput=e=>document.querySelectorAll('li').forEach(
r=>r.hidden=!e.target.value.toLowerCase().trim().split(/ +/).every(q=>(r.textContent+" "+r.dataset.path).toLowerCase().includes(q)))</script></html>''')
    return root/"index.html"


def account_folder(root, account):
    if not account.strip() or slug(account)!=account:
        raise ValueError("请使用唯一、简短的账号别名，仅含中文、字母、数字、点、横线、下划线")
    dest = root/"accounts"/account
    if (root/"accounts").is_symlink() or dest.is_symlink() or root not in dest.resolve().parents:
        raise ValueError("账号目录超出项目")
    return dest


def review(root, account, row, *, confirmed=False):
    folder = account_folder(root,account)
    if row.get("account") != account or row.get("demo"):
        raise ValueError("账号不匹配或含演示数据")
    keys = ["category","format","window_days"]
    if not all(row.get(k) for k in keys+["id"]) or not number(row["window_days"]):
        raise ValueError("缺少记录标识、类目、形式或观察期")
    history = local(folder, folder/"history.jsonl")
    past = [json.loads(line) for line in history.read_text(encoding="utf-8").splitlines() if line] if history.exists() else []
    if any(r.get("account") != account for r in past):
        raise ValueError("历史记录包含其他账号")
    if confirmed and any(r["id"]==row["id"] for r in past):
        raise ValueError("记录已存在，请使用新的快照编号")
    metrics = {}
    for num,den,label in [("clicks","exposures","ctr"),("orders","clicks","cvr"),("refunds","orders","refund_rate")]:
        a,b = number(row.get(num)),number(row.get(den))
        if b and a is not None:
            metrics[label] = round(a/b,6)
    settlement = number(row.get("settlement"))
    if number(row.get("refunds")) is not None and number(row.get("orders")) is not None and row["refunds"] > row["orders"]:
        raise ValueError("退款订单数不能超过归因订单数")
    valid = [r for r in past if all(r.get(k)==row[k] for k in keys) and r.get("mature") is True]
    # 每篇内容只取最新的成熟快照
    latest = {}
    def observed(r):
        try:
            return instant(r["observed_at"]).timestamp() if r.get("observed_at") not in (None,"","unknown") else float("-inf")
        except (ValueError, TypeError, AttributeError):
            return float("-inf")
    observed(row)
    for r in valid:
        key = r.get("note_id") or r["id"]
        if key == (row.get("note_id") or row["id"]):
            continue
        if key not in latest or observed(r) >= observed(latest[key]):
            latest[key] = r
    result = {"current":metrics,"sample":len(latest),"median":{},"actions":[]}
    prediction = row.get("prediction") or {}
    actual = {"orders": number(row.get("orders"))}
    if row.get("mature") is True and settlement is not None and number(row.get("cost")) is not None:
        actual["net"] = round(settlement - number(row["cost"]), 2)
    result["actual"] = actual
    result["difference"] = {k:round(value - prediction[k],2) for k,value in actual.items()
                            if value is not None and type(prediction.get(k)) in (int,float)}
    for k,action in [("ctr","先测封面和商品露出"),("cvr","核验到手价、规格和详情页"),("refund_rate","核查质量和预期，暂停加推")]:
        vals = [r["metrics"][k] for r in latest.values() if k in r["metrics"]]
        if len(vals)>=3 and k in metrics and row.get("mature") is True:
            mid = median(vals)
            result["median"][k] = mid
            if metrics[k] > mid if k=="refund_rate" else metrics[k] < mid:
                result["actions"].append(action)
    if not result["median"]:
        result["actions"].append("可比样本或观察周期不足，继续记录")
    if not confirmed:
        return result
    if row.get("demo") is not False:
        raise ValueError("追加真实历史须明确 demo 为 false")
    folder.mkdir(parents=True,exist_ok=True)
    with history.open("a",encoding="utf-8") as f:
        f.write(json.dumps(dict(row,metrics=metrics),ensure_ascii=False,allow_nan=False)+"\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project")
    parser.add_argument("--output-root")
    commands = parser.add_subparsers(dest="cmd",required=True)
    init = commands.add_parser("new")
    init.add_argument("topic")
    init.add_argument("--category",default="")
    init.add_argument("--workflow",default="")
    init.add_argument("--account",default="")
    commands.add_parser("index")
    img = commands.add_parser("image")
    img.add_argument("task",type=Path)
    img.add_argument("file",type=Path)
    img.add_argument("--source",required=True)
    img.add_argument("--purpose",required=True)
    img.add_argument("--kind",choices=["products","screenshots","content"],default="products")
    rev = commands.add_parser("review")
    rev.add_argument("account")
    rev.add_argument("file",type=Path)
    rev.add_argument("--confirmed",action="store_true",help="仅在用户明确同意追加本次历史时使用，默认只读")
    strategy = commands.add_parser("strategy")
    strategy.add_argument("account")
    strategy.add_argument("mode",choices=WEIGHTS)
    strategy.add_argument("--confirmed",action="store_true",required=True)
    args = parser.parse_args()
    try:
        if args.cmd=="image":
            print(archive(safe(args.task), args.file,args.source,args.kind,args.purpose))
            return
        root = root_for(args.project, args.output_root)
        if args.cmd=="new":
            if args.account:
                account_folder(root,args.account)
            print(new(root,args.topic,args.account,args.category,args.workflow))
        elif args.cmd=="index":
            print(index(root))
        elif args.cmd=="review":
            print(json.dumps(review(root,args.account,read(args.file),confirmed=args.confirmed),ensure_ascii=False,indent=2))
        else:
            path = account_folder(root,args.account)/"strategy.json"
            data = read(local(path.parent, path),{"versions":[]})
            data["versions"].append({"strategy":args.mode,"at":datetime.now().astimezone().isoformat()})
            data["strategy"] = args.mode
            save(path,data)
            print(path)
    except (ValueError,OSError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()

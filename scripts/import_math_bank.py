"""从初中数学解析卷或已有 JSONL 导入题库。--dry-run 只统计，不登录或写文件。"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai-service"))

from quiz_docx_common import IMAGE, infer_grade
from quiz_docx_parser import parse_quiz_docx

DEFAULT = ROOT / ".runtime" / "quiz-import"


def _rate(ok, total):
    return round(ok / total, 6) if total else None


def _formula_counts(stats):
    total = sum(stats[k] for k in ("ole", "omml", "wmf"))
    failed = sum(stats[k + "Failed"] for k in ("ole", "omml", "wmf"))
    return dict(stats, total=total, converted=total - failed, rate=_rate(total - failed, total))


def _parse_papers(args, parse_docx):
    if args.source.is_file():
        paths = [args.source]
    else:
        paths = sorted(p for p in args.source.rglob("*") if p.is_file() and p.suffix.lower() == ".docx"
                       and "解析" in p.stem and not p.name.startswith("~$"))
    write_files = not args.dry_run or args.subject is not None
    if write_files:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.report.parent.mkdir(parents=True, exist_ok=True)

    papers, failures, rejected = [], [], []
    stats, types, reasons, fingerprints = Counter(), Counter(), Counter(), Counter()
    needs = 0
    filtered = Counter()
    with args.out.open("w", encoding="utf-8") if write_files else nullcontext() as output:
        for path in paths:
            if args.limit and len(papers) + len(failures) >= args.limit:
                break
            if args.grade and infer_grade(path) not in ("", args.grade):
                continue
            source = path.name if path == args.source else str(path.relative_to(args.source))
            try:
                paper = parse_docx(path, args.media_dir if write_files else None)
            except Exception as exc:
                # 损坏的压缩包或 XML 单卷隔离，报告保留定位信息。
                failures.append(dict(file=source, error=f"{type(exc).__name__}: {exc}"))
                continue
            if args.grade and paper["grade"] not in ("", args.grade):
                continue
            stats.update(paper["formulaStats"])
            filtered.update(paper.get("watermarkStats", {}))
            valid = paper["questions"]
            papers.append(dict(file=source, title=paper["paperTitle"], accepted=len(valid),
                               rejected=len(paper["rejected"]), formulas=_formula_counts(Counter(paper["formulaStats"])),
                               warnings=paper["warnings"]))
            if args.subject:
                papers[-1]["watermarkStats"] = paper.get("watermarkStats", {})
            for item in paper["rejected"]:
                reasons.update(item["reasons"])
                rejected.append(dict(file=source, **item))
            for item in valid:
                item["grade"] = item["grade"] or args.grade or ""
                types[item["type"]] += 1
                needs += item["needsExplanation"]
                fingerprints[item["fingerprint"]] += 1
                if output:
                    output.write(json.dumps(item, ensure_ascii=False) + "\n")
    accepted = sum(types.values())
    total = accepted + len(rejected)
    formulas = _formula_counts(stats)
    summary = dict(files=len(papers) + len(failures), parsedFiles=len(papers), total=total,
                   accepted=accepted, rejected=len(rejected), acceptanceRate=_rate(accepted, total),
                   needsExplanation=needs, types=types, reasons=reasons, formulas=formulas,
                   duplicateCount=accepted - len(fingerprints))
    if args.subject:
        summary.update(subject=args.subject, watermarkStats=filtered, watermarksFiltered=sum(filtered.values()),
                       parseRate=_rate(len(papers), summary["files"]))
        print("题型", dict(types), "过滤图片", sum(filtered.values()))
    if write_files:
        report = dict(summary=summary, papers=papers, failures=failures, rejected=rejected)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"文件 {len(papers)}/{summary['files']}，有效题 {accepted}/{total}，拒收 {len(rejected)}，"
          f"待补解析 {needs}，重复指纹 {summary['duplicateCount']}，"
          f"公式转换 {formulas['converted']}/{formulas['total']}")
    if reasons:
        print("拒收原因", dict(reasons))
    for failure in failures:
        print(failure["file"], failure["error"], file=sys.stderr)
    return 1 if failures or not papers else 0


def _post(url, body, token=None, content_type="application/json"):
    data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
    request = Request(url, data, {"Content-Type": content_type})
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urlopen(request, timeout=90) as response:
            return json.load(response)
    except HTTPError as exc:
        message = "请检查账号和密码"
        if token:
            message = json.loads(exc.read()).get("message", "请求失败")
        raise ValueError(f"HTTP {exc.code} {message}") from None


def _login(args):
    env = {}
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() in ("JAVA_PORT", "ADMIN_INITIAL_PASSWORD"):
                env[key.strip()] = value.strip()
    password = args.password if args.password is not None else env.get("ADMIN_INITIAL_PASSWORD")
    if not password:
        raise ValueError("请提供 --password 或在工作区 .env 设置 ADMIN_INITIAL_PASSWORD")
    base = args.api_url or "http://127.0.0.1:" + env.get("JAVA_PORT", "8080")
    api = base.rstrip("/").removesuffix("/api") + "/api"
    result = _post(api + "/auth/login", {"username": args.username, "password": password})
    return api, result["token"]


def _prepare_images(item, media, api, token, cache):
    def upload(name):
        if not re.fullmatch(r"[a-f0-9]{64}\.(png|jpg|jpeg|webp)", name):
            raise ValueError("无效的配图文件名")
        if name not in cache:
            data = (media / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != name.split(".")[0]:
                raise ValueError(f"配图内容与文件名不匹配：{name}")
            boundary = uuid4().hex
            header = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'
            body = header.encode() + data + f"\r\n--{boundary}--\r\n".encode()
            cache[name] = _post(api + "/quiz/media/upload", body, token, "multipart/form-data; boundary=" + boundary)
        return cache[name]

    def rewrite(text):
        return IMAGE.sub(lambda m: "![配图](" + upload(m[1])["url"] + ")", text)

    for field in ("images", "explanationImages"):
        item[field] = [upload(name)["asset"] for name in item.get(field, [])]
    for part in (item, *item.get("subQuestions", [])):
        for field in ("stem", "explanation"):
            if field in part:
                part[field] = rewrite(part[field])
        for field in ("options", "answers"):
            if isinstance(part.get(field), list):
                part[field] = [rewrite(text) for text in part[field]]


def _import_jsonl(args, api, token):
    totals, batch, cache = Counter(), [], {}

    def commit():
        try:
            stats = _post(api + "/quiz/bank/import", {"items": batch}, token)
        except (OSError, ValueError) as exc:
            raise ValueError(f"已处理 {totals['total']} 题，本批导入失败，{exc}") from exc
        totals.update(stats)
        batch.clear()

    count = 0
    with (args.input_jsonl or args.out).open(encoding="utf-8-sig") as source:
        for line_no, line in enumerate(source, 1):
            if not line.strip():
                continue
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError(f"第 {line_no} 行不是题目对象")
            if args.subject and item.get("subject") != args.subject:
                continue
            if args.grade and item.get("grade") and item["grade"] != args.grade:
                continue
            item["grade"] = item.get("grade") or args.grade
            count += 1
            if not args.dry_run:
                if not item["grade"]:
                    raise ValueError(f"第 {line_no} 行缺少年级，请指定 --grade")
                _prepare_images(item, args.media_dir, api, token, cache)
                batch.append(item)
                if len(batch) == args.batch_size:
                    commit()
            if args.input_jsonl and count == args.limit:
                break
    if batch:
        commit()
    if args.dry_run:
        print(f"JSONL 题目 {count}")
    else:
        print(f"入库 total={totals['total']} inserted={totals['inserted']} "
              f"updated={totals['updated']} skipped={totals['skipped']}")


def run(argv, parsers, description):
    parser = argparse.ArgumentParser(description=description)
    if parsers:
        parser.add_argument("--subject", required=True, choices=parsers)
    else:
        parser.set_defaults(subject=None)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source", type=Path, help="解析卷目录")
    source.add_argument("--input-jsonl", type=Path, help="直接导入已有 JSONL，默认使用同级 media 目录")
    parser.add_argument("--grade", help="限定年级，如七年级上。无法推断时按指定年级处理")
    parser.add_argument("--limit", type=int, help="最多处理的试卷数或 JSONL 题数")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--media-dir", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--api-url", help="Java 服务地址，默认读取工作区 JAVA_PORT")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password")
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args(argv)
    folder = DEFAULT / args.subject if args.subject else DEFAULT
    args.out = args.out or folder / "questions.jsonl"
    args.report = args.report or folder / "report.json"
    if args.batch_size < 1 or (args.limit is not None and args.limit < 1):
        parser.error("batch-size 和 limit 必须为正数")
    if args.source and not args.source.is_dir() and not (
            args.subject and args.source.is_file() and args.source.suffix.lower() == ".docx"):
        parser.error("请指定可读的源目录")
    if args.source and args.source.is_file() and args.source.resolve() in (args.out.resolve(), args.report.resolve()):
        parser.error("输出不能覆盖源文件")
    if args.input_jsonl and not args.input_jsonl.is_file():
        parser.error("请指定可读的 JSONL 文件")
    if args.source and args.out.resolve() == args.report.resolve():
        parser.error("JSONL 和报告不能写入同一文件")
    if not args.media_dir:
        args.media_dir = (args.input_jsonl or args.out).parent / "media"
    try:
        api, token = (None, None) if args.dry_run else _login(args)
        parse_docx = parsers[args.subject] if parsers else parse_quiz_docx
        result = _parse_papers(args, parse_docx) if args.source else 0
        if args.input_jsonl or not args.dry_run:
            _import_jsonl(args, api, token)
        return result
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 1


def main(argv=None):
    return run(argv, None, __doc__)


if __name__ == "__main__":
    raise SystemExit(main())


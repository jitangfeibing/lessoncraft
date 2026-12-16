"""按学科批量导入解析卷或 JSONL。--dry-run 仅生成本地文件或统计 JSONL，不登录、不上传。"""

if __package__:
    from .import_math_bank import run
else:
    from import_math_bank import run
from quiz_chinese_parser import parse_chinese_docx
from quiz_docx_parser import parse_quiz_docx


def main(argv=None):
    return run(argv, {"初中语文": parse_chinese_docx, "初中数学": parse_quiz_docx}, __doc__)


if __name__ == "__main__":
    raise SystemExit(main())

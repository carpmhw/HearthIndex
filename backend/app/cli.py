import argparse
import getpass
import json
import sys
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Settings
from app.db import make_engine
from app.errors import AppError
from app.main import create_app
from app.migrations import upgrade_to_head
from app.services import auth as auth_service


# 主機端管理指令入口；只能在容器內執行，網頁介面刻意不提供忘記密碼功能。
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset-password", help="重設管理員密碼並登出所有裝置")
    reset.add_argument(
        "--password-stdin", action="store_true", help="從標準輸入讀取新密碼（供自動化使用）"
    )
    sub.add_parser("openapi", help="輸出 OpenAPI JSON（供前端產生型別）")
    args = parser.parse_args(argv)

    if args.command == "openapi":
        # 只產生文件、不連資料庫；指向不存在的暫存路徑避免在工作目錄建立資料檔。
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Settings(database_path=Path(tmp) / "unused.db"))
            print(json.dumps(app.openapi(), ensure_ascii=False, indent=2))
        return 0

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("新密碼：")
        if getpass.getpass("再次輸入：") != password:
            print("兩次輸入不一致", file=sys.stderr)
            return 1

    engine = make_engine(Settings().database_path)
    upgrade_to_head(engine)
    with Session(engine) as db:
        try:
            auth_service.reset_password(db, password)
        except AppError as exc:
            print(exc.message, file=sys.stderr)
            return 1
        db.commit()
    print("密碼已重設，所有裝置需要重新登入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

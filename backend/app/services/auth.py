import hashlib
import secrets
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import User, UserSession, utcnow

MIN_PASSWORD_LENGTH = 12
_hasher = PasswordHasher()


# 密碼規則集中在此，建立帳號與 CLI 重設共用同一套檢查。
def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AppError(
            422,
            "password_too_short",
            f"密碼至少需要 {MIN_PASSWORD_LENGTH} 個字元",
            field="password",
        )


# 系統是否還沒有管理員；前端據此決定導向設定頁或登入頁。
def setup_required(db: Session) -> bool:
    return db.scalar(select(func.count()).select_from(User)) == 0


# 建立唯一的管理員帳號；已存在任何帳號時一律拒絕，確保設定流程只能走一次。
def create_admin(db: Session, username: str, password: str) -> User:
    if not setup_required(db):
        raise AppError(409, "already_setup", "管理員帳號已建立")
    validate_password(password)
    user = User(username=username, password_hash=_hasher.hash(password))
    db.add(user)
    db.flush()
    return user


# 驗證帳密；帳號不存在與密碼錯誤回同一個錯誤，不透露是哪一項錯。
def authenticate(db: Session, username: str, password: str) -> User:
    user = db.scalar(select(User).where(User.username == username))
    invalid = AppError(401, "invalid_credentials", "帳號或密碼錯誤")
    if user is None:
        raise invalid
    try:
        _hasher.verify(user.password_hash, password)
    except VerifyMismatchError:
        raise invalid from None
    return user


# token 只以 SHA-256 雜湊存入資料庫；token 本身是高熵隨機值，不需要慢雜湊。
def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# 建立新 session 並回傳要放進 cookie 的原始 token。
def create_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=_hash_token(token), user_id=user.id))
    db.flush()
    return token


# 依 cookie token 取得使用者；閒置超過期限即刪除並視為未登入，否則滑動延長（每分鐘最多寫一次，減少寫入）。
def resolve_session(db: Session, token: str, max_idle: timedelta) -> User | None:
    record = db.scalar(select(UserSession).where(UserSession.token_hash == _hash_token(token)))
    if record is None:
        return None
    now: datetime = utcnow()
    if now - record.last_used_at > max_idle:
        db.delete(record)
        db.commit()
        return None
    if now - record.last_used_at > timedelta(minutes=1):
        record.last_used_at = now
        db.commit()
    return db.get(User, record.user_id)


# 登出：讓指定 token 的 session 立即失效。
def revoke_session(db: Session, token: str) -> None:
    db.execute(delete(UserSession).where(UserSession.token_hash == _hash_token(token)))


# 主機端重設密碼：更新雜湊並清除所有 session，強迫所有裝置重新登入。
def reset_password(db: Session, password: str) -> None:
    validate_password(password)
    user = db.scalar(select(User))
    if user is None:
        raise AppError(404, "no_admin", "尚未建立管理員帳號")
    user.password_hash = _hasher.hash(password)
    db.execute(delete(UserSession))

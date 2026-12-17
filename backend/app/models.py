"""所有 ORM 模型集中於此，Alembic autogenerate 與匯出功能都從 Base.metadata 取得資料表。"""

from datetime import UTC, date, datetime

from sqlalchemy import JSON, Column, Date, ForeignKey, String, Table, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime


# 以 UTC 產生時間戳，資料庫一律存 UTC。
def utcnow() -> datetime:
    return datetime.now(UTC)


# 不屬於業務資料、匯出時必須排除的資料表（認證相關與遷移版本）。
NON_BUSINESS_TABLES = {"users", "sessions", "alembic_version"}


# 管理員帳號；系統同時只允許一筆，由 service 層保證。
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 伺服器端 session：只存 token 的雜湊，資料庫外洩也無法直接冒用 cookie。
class UserSession(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_used_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# 設備類別（例：網路、主機）；只用來分組類型與篩選。
class DeviceCategory(Base):
    __tablename__ = "device_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    sort_order: Mapped[int] = mapped_column(default=0)

    types: Mapped[list["DeviceType"]] = relationship(
        back_populates="category", order_by="DeviceType.sort_order, DeviceType.id"
    )


# 設備類型；field_definitions 定義類型專屬欄位，is_physical 決定是否要求序號與購買日等購買資料。
class DeviceType(Base):
    __tablename__ = "device_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("device_categories.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(String(64), unique=True)
    is_physical: Mapped[bool] = mapped_column(default=True)
    # 可作為其他設備「安裝於」的對象（主機放元件、跑虛擬機）；只影響表單候選清單，不限制關係
    can_host: Mapped[bool] = mapped_column(default=False, server_default=false())
    field_definitions: Mapped[list[dict]] = mapped_column(JSON, default=list)
    sort_order: Mapped[int] = mapped_column(default=0)
    # 圖示代號（見 app/icons.py）；同類型設備未另外指定時顯示這個圖示
    icon: Mapped[str] = mapped_column(String(32), default="generic", server_default="generic")

    category: Mapped[DeviceCategory] = relationship(back_populates="types")


# 設備：只有名稱與類型必填，其他欄位皆可留空，方便舊設備先登記後補資料。
# 安裝於／供電來源以 RESTRICT 保護，被參照的設備不能直接刪除。
class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    type_id: Mapped[int] = mapped_column(ForeignKey("device_types.id", ondelete="RESTRICT"))
    installed_in_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="RESTRICT")
    )
    power_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="RESTRICT")
    )
    # 供電方式：ups／mains／battery／unknown；市電與電池不建檔，只有 ups 才搭配 power_source_id
    power_supply: Mapped[str] = mapped_column(
        String(16), default="unknown", server_default="unknown"
    )
    # 另外指定的圖示代號；null 表示跟隨類型圖示
    icon: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128))
    serial_number: Mapped[str | None] = mapped_column(String(128))
    serial_number_reason: Mapped[str | None] = mapped_column(String(16))
    location: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="active")
    purchase_date: Mapped[date | None] = mapped_column(Date)
    purchase_date_precision: Mapped[str] = mapped_column(String(8), default="unknown")
    purchase_date_unavailable: Mapped[bool] = mapped_column(default=False, server_default=false())
    purchase_source: Mapped[str | None] = mapped_column(String(128))
    price: Mapped[float | None]
    warranty_expires_on: Mapped[date | None] = mapped_column(Date)
    confidence: Mapped[str] = mapped_column(String(16), default="unknown")
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    type: Mapped[DeviceType] = relationship()
    interfaces: Mapped[list["Interface"]] = relationship(
        back_populates="device",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Interface.id",
        foreign_keys="Interface.device_id",
    )


# 網卡：MAC 唯一（允許留空）；「連接到」供第三期接線拓樸使用。是否私人 MAC 由 MAC 推導，不另存。
class Interface(Base):
    __tablename__ = "interfaces"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    label: Mapped[str | None] = mapped_column(String(64))
    mac: Mapped[str | None] = mapped_column(String(17), unique=True)
    connection_type: Mapped[str] = mapped_column(String(8), default="wired")
    connected_to_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="RESTRICT")
    )
    port: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(Text)

    device: Mapped[Device] = relationship(back_populates="interfaces", foreign_keys=[device_id])
    ip_assignments: Mapped[list["IpAssignment"]] = relationship(
        back_populates="interface",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="IpAssignment.id",
    )

    # 掃描狀態（第二期）；沒有紀錄代表從未被掃描看到。
    presence: Mapped["InterfacePresence | None"] = relationship(lazy="selectin", viewonly=True)

    # 第二個十六進位字元為 2、6、A、E 代表本機管理（私人隨機）位址。
    @property
    def is_private_mac(self) -> bool:
        return self.mac is not None and self.mac[1] in "26AE"


# 網段（IPv4 CIDR）。
class Network(Base):
    __tablename__ = "networks"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    cidr: Mapped[str] = mapped_column(String(18), unique=True)
    notes: Mapped[str | None] = mapped_column(Text)

    zones: Mapped[list["NetworkZone"]] = relationship(
        back_populates="network",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="NetworkZone.start_int",
    )


# 分區與設備類型的多對多；類型被刪除時對應關係一併移除（類型刪除只受設備使用限制）。
zone_device_types = Table(
    "network_zone_device_types",
    Base.metadata,
    Column("zone_id", ForeignKey("network_zones.id", ondelete="CASCADE"), primary_key=True),
    Column("device_type_id", ForeignKey("device_types.id", ondelete="CASCADE"), primary_key=True),
)


# 網段內的用途分區；起訖 IP 另存整數方便範圍比較。
class NetworkZone(Base):
    __tablename__ = "network_zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    network_id: Mapped[int] = mapped_column(ForeignKey("networks.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(64))
    start_int: Mapped[int]
    end_int: Mapped[int]

    network: Mapped[Network] = relationship(back_populates="zones")
    device_types: Mapped[list[DeviceType]] = relationship(
        secondary=zone_device_types, order_by="DeviceType.sort_order, DeviceType.id"
    )


# IP 配置：同網段 IP 唯一、同網卡同網段一筆；observed_ip 由第二期掃描更新。
class IpAssignment(Base):
    __tablename__ = "ip_assignments"
    __table_args__ = (
        UniqueConstraint("network_id", "ip_int"),
        UniqueConstraint("interface_id", "network_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    interface_id: Mapped[int] = mapped_column(ForeignKey("interfaces.id", ondelete="CASCADE"))
    network_id: Mapped[int] = mapped_column(ForeignKey("networks.id", ondelete="RESTRICT"))
    ip: Mapped[str] = mapped_column(String(15))
    ip_int: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16), default="dhcp_reservation")
    observed_ip: Mapped[str | None] = mapped_column(String(15))
    notes: Mapped[str | None] = mapped_column(Text)

    interface: Mapped[Interface] = relationship(back_populates="ip_assignments")
    network: Mapped[Network] = relationship()


# ── 第二期：掃描、待確認設備、到期項目、提醒與通知 ──


# 掃描設定（單列，id 固定為 1）；預設關閉，避免部署後未經確認就開始掃描區網。
class ScanSettings(Base):
    __tablename__ = "scan_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    interval_minutes: Mapped[int] = mapped_column(default=30)
    cidrs: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["192.168.50.0/24"])
    tool: Mapped[str] = mapped_column(String(16), default="arp-scan")
    offline_threshold: Mapped[int] = mapped_column(default=3)


# 每次掃描的紀錄；error 有值代表該次掃描失敗且未變更任何狀態。
class ScanRun(Base):
    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_ms: Mapped[int] = mapped_column(default=0)
    trigger: Mapped[str] = mapped_column(String(16))
    found_count: Mapped[int] = mapped_column(default=0)
    new_count: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(Text)


# 網卡的在線狀態；沒有這筆紀錄代表從未被掃描看到（未知）。last_ip 用來判斷是否仍在掃描網段內。
class InterfacePresence(Base):
    __tablename__ = "interface_presence"

    interface_id: Mapped[int] = mapped_column(
        ForeignKey("interfaces.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(8), default="online")
    missed_count: Mapped[int] = mapped_column(default=0)
    last_ip: Mapped[str | None] = mapped_column(String(15))
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)


# 掃描看到但未登記的 MAC；同一 MAC 只有一筆，notified 確保「新設備出現」只通知一次。
class DiscoveredHost(Base):
    __tablename__ = "discovered_hosts"

    id: Mapped[int] = mapped_column(primary_key=True)
    mac: Mapped[str] = mapped_column(String(17), unique=True)
    last_ip: Mapped[str | None] = mapped_column(String(15))
    vendor: Mapped[str | None] = mapped_column(String(128))
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(8), default="pending")
    interface_id: Mapped[int | None] = mapped_column(
        ForeignKey("interfaces.id", ondelete="SET NULL")
    )
    notified: Mapped[bool] = mapped_column(default=False)


# 到期項目（網域、VPS、憑證、訂閱）；關聯設備以 RESTRICT 保護。
class Renewal(Base):
    __tablename__ = "renewals"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(16))
    device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id", ondelete="RESTRICT"))
    due_date: Mapped[date] = mapped_column(Date)
    cost: Mapped[float | None]
    currency: Mapped[str | None] = mapped_column(String(8))
    reminder_days: Mapped[list[int]] = mapped_column(JSON, default=list)
    auto_renew: Mapped[bool] = mapped_column(default=False)
    notes: Mapped[str | None] = mapped_column(Text)


# 提醒設定（單列）：保固與 UPS 電池的提醒天數、電池壽命、每日檢查時間。
class ReminderSettings(Base):
    __tablename__ = "reminder_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    warranty_days: Mapped[list[int]] = mapped_column(JSON, default=lambda: [30])
    battery_days: Mapped[list[int]] = mapped_column(JSON, default=lambda: [30])
    battery_life_years: Mapped[int] = mapped_column(default=3)
    daily_check_time: Mapped[str] = mapped_column(String(5), default="09:00")


# 已發送的提醒門檻；唯一約束保證同一事件同一門檻只發一次。
class ReminderDelivery(Base):
    __tablename__ = "reminder_deliveries"
    __table_args__ = (UniqueConstraint("source_type", "source_id", "due_date", "threshold_days"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[int]
    due_date: Mapped[date] = mapped_column(Date)
    threshold_days: Mapped[int]
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime)


# 已處理的到期事件；到期日改變即成為新事件，舊紀錄自然失效。
class ReminderAck(Base):
    __tablename__ = "reminder_acks"
    __table_args__ = (UniqueConstraint("source_type", "source_id", "due_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[int]
    due_date: Mapped[date] = mapped_column(Date)
    acked_at: Mapped[datetime] = mapped_column(UTCDateTime)


# 每日檢查已執行的日期（本地日期），用於開機補做。
class ReminderCheckRun(Base):
    __tablename__ = "reminder_check_runs"

    check_date: Mapped[date] = mapped_column(Date, primary_key=True)
    ran_at: Mapped[datetime] = mapped_column(UTCDateTime)


# 通知設定（單列）：靜音時段（HH:MM，可跨午夜），以系統時區（環境變數）解讀。
class NotificationSettings(Base):
    __tablename__ = "notification_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    quiet_start: Mapped[str | None] = mapped_column(String(5))
    quiet_end: Mapped[str | None] = mapped_column(String(5))


# 通知佇列兼發送紀錄（outbox）：產生端只寫入這裡，由發送器依靜音時段與重試規則送出。
class NotificationLog(Base):
    __tablename__ = "notification_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    retries: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


# ── 第三期：服務、Nginx、Cloudflare Tunnel、設定快照與附件 ──


# 服務：存取網址、對外範圍與反向代理都不在此存欄位，由存取路徑與 Nginx Location 推導，避免雙向資料不同步。
# 連接埠是零至多筆從屬紀錄（service_ports），以固定 id 供存取路徑與 Location 指定目標埠。
class Service(Base):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    host_device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="RESTRICT"))
    deploy_method: Mapped[str] = mapped_column(String(16), default="docker")
    backup_method: Mapped[str | None] = mapped_column(String(255))
    monitor_url: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)

    host: Mapped[Device] = relationship()
    # Docker 網路設定；沒有資料列＝未指定（不推定為 Bridge）
    network: Mapped["ServiceNetwork | None"] = relationship(
        foreign_keys="ServiceNetwork.service_id",
        back_populates="service",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    ports: Mapped[list["ServicePort"]] = relationship(
        back_populates="service",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ServicePort.id",
    )


# 服務的 Docker 網路模式（只是記錄設定，不讀 Compose）：bridge、host、custom（填 name）、
# service／container（以 target_service_id 共用同主機另一個 Docker 服務的網路，RESTRICT 防止刪掉被共用者）、none。
# 獨立成 1 對 1 從屬表而非 services 欄位：SQLite 無法替既有表追加具名外鍵，重建 services 又會被其他表的參照擋下。
class ServiceNetwork(Base):
    __tablename__ = "service_networks"

    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), primary_key=True
    )
    mode: Mapped[str] = mapped_column(String(16))
    name: Mapped[str | None] = mapped_column(String(128))
    target_service_id: Mapped[int | None] = mapped_column(
        ForeignKey("services.id", ondelete="RESTRICT")
    )

    service: Mapped[Service] = relationship(foreign_keys=[service_id], back_populates="network")
    target: Mapped[Service | None] = relationship(foreign_keys=[target_service_id])


# 服務關聯的類型：內建類型有穩定代碼（code），由資料遷移建立，畫面與邏輯只依代碼判斷；
# 自訂類型沒有代碼，行為固定為一般依賴。名稱可改、唯一，以 id 引用，不用名稱推斷權限或行為。
class DependencyKind(Base):
    __tablename__ = "dependency_kinds"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str | None] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    # 預設資料流向：forward（來源→目標）、reverse（目標→來源）、both、none；值由 API 驗證
    default_flow: Mapped[str] = mapped_column(String(16), default="none", server_default="none")


# 服務之間的有向使用關係（來源使用目標），例如 Prometheus 採集 cAdvisor、Gluetun 作為出站閘道。
# 不是入口：不影響存取摘要、網路模式或埠發布。來源、目標、類型與目標埠都以 RESTRICT 保護，需先解除關聯才能刪除。
# 「來源＋目標＋類型＋目標埠＋路徑」相同即重複（空值視為相同），由寫入端檢查；備註不參與比較。
class ServiceDependency(Base):
    __tablename__ = "service_dependencies"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"))
    target_service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"))
    kind_id: Mapped[int] = mapped_column(ForeignKey("dependency_kinds.id", ondelete="RESTRICT"))
    target_port_id: Mapped[int | None] = mapped_column(
        ForeignKey("service_ports.id", ondelete="RESTRICT")
    )
    path: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)
    # 個別覆寫的資料流向；None＝跟隨類型預設（動態繼承），與預設相同的值也照存，避免日後被連動修改
    flow_override: Mapped[str | None] = mapped_column(String(16))

    source: Mapped[Service] = relationship(foreign_keys=[source_service_id])
    target: Mapped[Service] = relationship(foreign_keys=[target_service_id])
    kind: Mapped[DependencyKind] = relationship()
    target_port: Mapped["ServicePort | None"] = relationship()

    # 實際資料流向：覆寫優先，否則即時採用類型預設；不複製到關聯，類型改預設後下次讀取即生效。
    # 服務明細、匯出對照與圖 API 都經由這裡，避免各處各寫一套判斷。
    @property
    def effective_flow(self) -> str:
        return self.flow_override or self.kind.default_flow


# 服務的一個連接埠或 Docker 映射：主機埠與容器埠至少一個；傳輸與應用協定預設「未指定」，不依號碼猜測。
# 同服務內「主機埠＋傳輸協定」唯一，純容器埠以「容器埠＋傳輸協定」去重，由寫入端檢查（見 routers/services.py）。
# 隨服務刪除（CASCADE）；被存取路徑或 Location 指定時以 RESTRICT 阻擋刪除。
class ServicePort(Base):
    __tablename__ = "service_ports"

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    purpose: Mapped[str | None] = mapped_column(String(128))
    host_port: Mapped[int | None]
    container_port: Mapped[int | None]
    transport: Mapped[str] = mapped_column(String(16), default="unspecified")
    app_protocol: Mapped[str] = mapped_column(String(16), default="unspecified")
    notes: Mapped[str | None] = mapped_column(Text)

    service: Mapped[Service] = relationship(back_populates="ports")


# Nginx 反向代理站台；同一主機上 server_name + 監聽 Port 唯一。代理目標由零至多條 Location 記錄。
class NginxSite(Base):
    __tablename__ = "nginx_sites"
    __table_args__ = (UniqueConstraint("host_device_id", "server_name", "listen_port"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    host_device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="RESTRICT"))
    server_name: Mapped[str] = mapped_column(String(255))
    listen_port: Mapped[int] = mapped_column(default=80)
    ssl_source: Mapped[str] = mapped_column(String(24), default="none")
    config_path: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)

    host: Mapped[Device] = relationship()
    locations: Mapped[list["NginxLocation"]] = relationship(
        back_populates="site",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="NginxLocation.path",
    )


# 站台的前綴 Location 規則：路徑在站內唯一，保留大小寫與尾斜線；upstream 位址與服務至少填一項。
# 只記錄明確的前綴，不解析設定快照，也不模擬正規表示式或 rewrite。
class NginxLocation(Base):
    __tablename__ = "nginx_locations"
    __table_args__ = (UniqueConstraint("site_id", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("nginx_sites.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(String(255))
    upstream: Mapped[str | None] = mapped_column(String(255))
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"))
    # 綁定服務的目標埠（選填），須屬於 service_id
    service_port_id: Mapped[int | None] = mapped_column(
        ForeignKey("service_ports.id", ondelete="RESTRICT")
    )
    notes: Mapped[str | None] = mapped_column(Text)
    # 使用者選擇保留原值的 IP 差異指紋（JSON 陣列）；主機配置再變或恢復一致時自然失效
    address_holds: Mapped[str | None] = mapped_column(Text)

    site: Mapped[NginxSite] = relationship(back_populates="locations")
    service: Mapped[Service | None] = relationship()
    service_port: Mapped[ServicePort | None] = relationship()


# Cloudflare Tunnel 通道設定；部署（哪台主機跑 cloudflared、怎麼安裝）記在 Connector，一條通道可多台備援。
# 不保存任何憑證，也不記錄憑證存放位置。
class Tunnel(Base):
    __tablename__ = "tunnels"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    tunnel_uuid: Mapped[str | None] = mapped_column(String(36), unique=True)
    config_method: Mapped[str] = mapped_column(String(16), default="dashboard")
    created_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)

    connectors: Mapped[list["TunnelConnector"]] = relationship(
        back_populates="tunnel",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="TunnelConnector.id",
    )


# 通道的一個 cloudflared 部署：執行設備刪除受限（RESTRICT），通道刪除時一併刪除（CASCADE）。
# 設定檔路徑只適用本機 config.yml 管理的通道。
class TunnelConnector(Base):
    __tablename__ = "tunnel_connectors"

    id: Mapped[int] = mapped_column(primary_key=True)
    tunnel_id: Mapped[int] = mapped_column(ForeignKey("tunnels.id", ondelete="CASCADE"))
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="RESTRICT"))
    install_method: Mapped[str] = mapped_column(String(16), default="docker")
    config_path: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)

    tunnel: Mapped[Tunnel] = relationship(back_populates="connectors")
    device: Mapped[Device] = relationship()


# 存取網址：一個可點擊的入口（協定＋正規化主機＋有效 Port＋路徑），組合唯一；路徑區分大小寫並保留尾斜線。
# 主機為小寫網域或標準形式 IP（IPv6 不含方括號），Port 一律存有效值（預設 80／443）。
class AccessEndpoint(Base):
    __tablename__ = "access_endpoints"
    __table_args__ = (UniqueConstraint("scheme", "host", "port", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    scheme: Mapped[str] = mapped_column(String(5))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int]
    path: Mapped[str] = mapped_column(String(255), default="/")
    notes: Mapped[str | None] = mapped_column(Text)

    routes: Mapped[list["AccessRoute"]] = relationship(
        back_populates="endpoint",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AccessRoute.id",
    )


# 網址在某個網路（內網／外網）的一條連線路徑。方式決定可用的關聯：
# 直接連線＝服務及／或內部位址；Nginx＝站台；Tunnel＝通道＋內部位址＋選填服務；Tunnel + Nginx＝通道＋內部位址＋站台。
# 經站台時服務由 Location 推導，不另存。指向服務、站台、通道的外鍵皆 RESTRICT，避免刪除共用目標。
class AccessRoute(Base):
    __tablename__ = "access_routes"

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint_id: Mapped[int] = mapped_column(ForeignKey("access_endpoints.id", ondelete="CASCADE"))
    scope: Mapped[str] = mapped_column(String(8))
    method: Mapped[str] = mapped_column(String(16))
    # 網域才有 DNS 代管、Cloudflare Proxy 與 Access；IP 網址三者皆為空
    dns_provider: Mapped[str | None] = mapped_column(String(16))
    cf_proxy: Mapped[str | None] = mapped_column(String(8))
    access_protected: Mapped[bool] = mapped_column(default=False)
    internal_address: Mapped[str | None] = mapped_column(String(255))
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"))
    # 直接連線或 Tunnel 直達服務時的目標服務埠（選填），須屬於 service_id；與網址本身的 Port 分開記錄
    service_port_id: Mapped[int | None] = mapped_column(
        ForeignKey("service_ports.id", ondelete="RESTRICT")
    )
    nginx_site_id: Mapped[int | None] = mapped_column(
        ForeignKey("nginx_sites.id", ondelete="RESTRICT")
    )
    tunnel_id: Mapped[int | None] = mapped_column(ForeignKey("tunnels.id", ondelete="RESTRICT"))
    notes: Mapped[str | None] = mapped_column(Text)
    # 使用者選擇保留原值的 IP 差異指紋（JSON 陣列）；主機配置再變或恢復一致時自然失效
    address_holds: Mapped[str | None] = mapped_column(Text)

    endpoint: Mapped[AccessEndpoint] = relationship(back_populates="routes")
    service: Mapped[Service | None] = relationship()
    service_port: Mapped[ServicePort | None] = relationship()
    nginx_site: Mapped[NginxSite | None] = relationship()
    tunnel: Mapped[Tunnel | None] = relationship()


# 升級時無法唯一判斷的舊入口（缺網址的對外宣告、手選服務與 Location 衝突、網址無法解析）。
# 保留來源、原值與參照供核對；不計入服務摘要，但參照仍以 RESTRICT 阻擋刪除，核對後轉為有效路徑並刪除本筆。
class AccessReview(Base):
    __tablename__ = "access_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[int]
    reason: Mapped[str] = mapped_column(String(32))
    original: Mapped[str] = mapped_column(Text)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"))
    nginx_site_id: Mapped[int | None] = mapped_column(
        ForeignKey("nginx_sites.id", ondelete="RESTRICT")
    )
    tunnel_id: Mapped[int | None] = mapped_column(ForeignKey("tunnels.id", ondelete="RESTRICT"))

    service: Mapped[Service | None] = relationship()
    nginx_site: Mapped[NginxSite | None] = relationship()
    tunnel: Mapped[Tunnel | None] = relationship()


# Nginx 站台與 Tunnel 共用的設定快照；每次內容改變新增一筆，created_at 即修改時間。
# owner 是多型參照（無外鍵），刪除站台或 Tunnel 時由程式一併刪除。
class ConfigSnapshot(Base):
    __tablename__ = "config_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(16))
    owner_id: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


# 設備附件的中繼資料；檔案以 UUID 名稱存於資料目錄，避免使用者檔名造成路徑穿越。
class Attachment(Base):
    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    stored_name: Mapped[str] = mapped_column(String(64), unique=True)
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(64))
    size: Mapped[int]
    description: Mapped[str | None] = mapped_column(String(255))
    uploaded_at: Mapped[datetime] = mapped_column(UTCDateTime)

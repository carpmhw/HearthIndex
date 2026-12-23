"""設備、網卡、IP 配置的 API 輸入輸出模型，以及由 ORM 組出輸出的轉換函數。"""

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

from app.icons import DeviceIcon
from app.models import Device, Interface, IpAssignment, ServicePort
from app.services import addressing, scanning
from app.services.devices import missing_items

DeviceStatus = Literal["active", "idle", "retired", "transferred"]
Confidence = Literal["confirmed", "estimated", "unknown"]
SerialNumberReason = Literal["unavailable", "none"]
DatePrecision = Literal["day", "month", "year", "unknown"]
PowerSupply = Literal["ups", "mains", "battery", "unknown"]
ConnectionType = Literal["wired", "2.4g", "5g", "6g"]
IpKind = Literal["dhcp_reservation", "static"]
PresenceState = Literal["online", "offline", "unknown"]


# 選填文字欄位：去除前後空白，空字串一律視為未填（存 NULL），避免「有填但是空白」的假資料。
def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


OptionalText = Annotated[
    Annotated[str, Field(max_length=128)] | None, BeforeValidator(_blank_to_none)
]
OptionalLongText = Annotated[
    Annotated[str, Field(max_length=10000)] | None, BeforeValidator(_blank_to_none)
]
# 位址類選填欄位（例如 Nginx upstream），長度與網址欄位一致
OptionalAddress = Annotated[
    Annotated[str, Field(max_length=255)] | None, BeforeValidator(_blank_to_none)
]


class Ref(BaseModel):
    id: int
    name: str


# 服務參照附帶所在主機；同名服務（例如兩台主機各一個 cAdvisor）靠主機區分
class ServiceRef(Ref):
    host: Ref


Transport = Literal["tcp", "udp", "unspecified"]
AppProtocol = Literal["http", "https", "ssh", "dns", "other", "unspecified"]


# 服務的一筆連接埠；服務頁、存取路徑與 Location 的目標埠共用同一個輸出形狀
class ServicePortOut(BaseModel):
    id: int
    purpose: str | None
    host_port: int | None
    container_port: int | None
    transport: Transport
    app_protocol: AppProtocol
    notes: str | None


def port_out(port: ServicePort) -> ServicePortOut:
    return ServicePortOut(
        id=port.id,
        purpose=port.purpose,
        host_port=port.host_port,
        container_port=port.container_port,
        transport=port.transport,
        app_protocol=port.app_protocol,
        notes=port.notes,
    )


class DeviceIn(BaseModel):
    name: Annotated[str, BeforeValidator(_blank_to_none), Field(min_length=1, max_length=128)]
    type_id: int
    installed_in_id: int | None = None
    power_supply: PowerSupply = "unknown"
    power_source_id: int | None = None
    model: OptionalText = None
    serial_number: OptionalText = None
    serial_number_reason: SerialNumberReason | None = None
    location: OptionalText = None
    status: DeviceStatus = "active"
    purchase_date: date | None = None
    purchase_date_precision: DatePrecision = "unknown"
    purchase_date_unavailable: bool = False
    purchase_source: OptionalText = None
    price: float | None = Field(default=None, ge=0)
    warranty_expires_on: date | None = None
    confidence: Confidence = "unknown"
    attributes: dict = {}
    notes: OptionalLongText = None
    # 另外指定的圖示；None 表示跟隨類型
    icon_override: DeviceIcon | None = None


class IpAssignmentIn(BaseModel):
    ip: str = Field(min_length=1, max_length=15)
    network_id: int | None = None
    kind: IpKind = "dhcp_reservation"
    notes: OptionalLongText = None


class IpAssignmentOut(BaseModel):
    id: int
    interface_id: int
    network_id: int
    network_name: str
    ip: str
    kind: IpKind
    observed_ip: str | None
    zone_name: str | None
    zone_warning: str | None
    anomaly: bool
    notes: str | None


class InterfaceIn(BaseModel):
    label: OptionalText = None
    mac: OptionalText = None
    connection_type: ConnectionType = "wired"
    connected_to_id: int | None = None
    port: OptionalText = None
    notes: OptionalLongText = None


class InterfaceOut(BaseModel):
    id: int
    device_id: int
    label: str | None
    mac: str | None
    is_private_mac: bool
    connection_type: ConnectionType
    connected_to: Ref | None
    port: str | None
    notes: str | None
    presence: PresenceState
    ip_assignments: list[IpAssignmentOut]


class DeviceOut(BaseModel):
    id: int
    name: str
    type_id: int
    type_name: str
    category_id: int
    category_name: str
    is_physical: bool
    installed_in: Ref | None
    power_supply: PowerSupply
    power_source: Ref | None
    model: str | None
    serial_number: str | None
    serial_number_reason: SerialNumberReason | None
    location: str | None
    status: DeviceStatus
    purchase_date: date | None
    purchase_date_precision: DatePrecision
    purchase_date_unavailable: bool
    purchase_source: str | None
    price: float | None
    warranty_expires_on: date | None
    confidence: Confidence
    attributes: dict
    last_seen_at: datetime | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
    interfaces: list[InterfaceOut]
    online_status: PresenceState
    missing: list[str]
    # icon 為實際顯示的圖示（指定圖示，否則類型圖示）；icon_override 為設備自己的設定
    icon: DeviceIcon
    icon_override: DeviceIcon | None


class DeviceRef(Ref):
    icon: DeviceIcon


class DeviceChild(DeviceRef):
    type_name: str
    attributes: dict


class RenewalRef(Ref):
    kind: str
    due_date: date


# 非實體設備的供電推導結果：host＝沿「安裝於」找到的第一台實體設備，附上它的供電方式與供電設備；
# provider＝上層全是非實體設備（例如雲端廠商），host 為最上層；none＝沒有安裝於。
class InheritedPower(BaseModel):
    kind: Literal["host", "provider", "none"]
    host: Ref | None
    power_supply: PowerSupply | None
    power_source: Ref | None


class DeviceDetailOut(DeviceOut):
    parent_chain: list[Ref]
    # 只有非實體設備有值；實體設備的供電看自己的 power_supply／power_source
    inherited_power: InheritedPower | None
    children: list[DeviceChild]
    powered_devices: list[DeviceRef]
    renewals: list[RenewalRef]


# 可為 None 的關聯設備轉成 {id, name}。
def _ref(device: Device | None) -> Ref | None:
    return Ref(id=device.id, name=device.name) if device else None


# IP 配置輸出：附帶所在分區與分區外提示，前端不必自行計算。
def ip_assignment_out(assignment: IpAssignment) -> IpAssignmentOut:
    zone = addressing.zone_containing(assignment.network, assignment.ip_int)
    return IpAssignmentOut(
        id=assignment.id,
        interface_id=assignment.interface_id,
        network_id=assignment.network_id,
        network_name=assignment.network.name,
        ip=assignment.ip,
        kind=assignment.kind,
        observed_ip=assignment.observed_ip,
        zone_name=zone.name if zone else None,
        zone_warning=addressing.zone_warning(assignment, assignment.interface.device),
        anomaly=assignment.observed_ip is not None and assignment.observed_ip != assignment.ip,
        notes=assignment.notes,
    )


# 網卡輸出：私人 MAC 由 MAC 推導，連接到的設備帶名稱；在線狀態依目前掃描網段判斷。
def interface_out(
    interface: Interface, connected_to: Device | None, scan_cidrs: list[str]
) -> InterfaceOut:
    return InterfaceOut(
        id=interface.id,
        device_id=interface.device_id,
        label=interface.label,
        mac=interface.mac,
        is_private_mac=interface.is_private_mac,
        connection_type=interface.connection_type,
        connected_to=_ref(connected_to),
        port=interface.port,
        notes=interface.notes,
        presence=scanning.interface_state(interface.presence, scan_cidrs),
        ip_assignments=[ip_assignment_out(a) for a in interface.ip_assignments],
    )


# 設備實際顯示的圖示：另外指定的優先，否則跟隨類型；清單、詳情與關聯圖共用同一規則。
def device_icon(device: Device) -> str:
    return device.icon or device.type.icon


# 設備輸出的共同欄位；find 用來依 id 解析關聯設備（清單用預載的 dict，單筆直接查資料庫）。
def device_fields(
    device: Device, find: Callable[[int], Device | None], scan_cidrs: list[str]
) -> dict:
    def lookup(device_id: int | None) -> Device | None:
        return find(device_id) if device_id else None

    interfaces = [
        interface_out(i, lookup(i.connected_to_id), scan_cidrs) for i in device.interfaces
    ]
    return {
        "id": device.id,
        "name": device.name,
        "type_id": device.type_id,
        "type_name": device.type.name,
        "category_id": device.type.category_id,
        "category_name": device.type.category.name,
        "is_physical": device.type.is_physical,
        "installed_in": _ref(lookup(device.installed_in_id)),
        "power_supply": device.power_supply,
        "power_source": _ref(lookup(device.power_source_id)),
        "model": device.model,
        "serial_number": device.serial_number,
        "serial_number_reason": device.serial_number_reason,
        "location": device.location,
        "status": device.status,
        "purchase_date": device.purchase_date,
        "purchase_date_precision": device.purchase_date_precision,
        "purchase_date_unavailable": device.purchase_date_unavailable,
        "purchase_source": device.purchase_source,
        "price": device.price,
        "warranty_expires_on": device.warranty_expires_on,
        "confidence": device.confidence,
        "attributes": device.attributes,
        "icon": device_icon(device),
        "icon_override": device.icon,
        "last_seen_at": device.last_seen_at,
        "notes": device.notes,
        "created_at": device.created_at,
        "updated_at": device.updated_at,
        "interfaces": interfaces,
        "online_status": scanning.device_state([i.presence for i in interfaces]),
        "missing": missing_items(device),
    }


# 批次操作以「ID＋建立時間」辨識設備：SQLite 會重用已刪除的 ID，只看 ID 可能改到另一台。
class BatchTarget(BaseModel):
    id: int
    created_at: datetime


# 供電的原值與新值含方式與供電設備；名稱只供顯示，套用時不比對，UPS 改名不算衝突。
class BatchPower(BaseModel):
    power_supply: PowerSupply
    power_source_id: int | None
    power_source_name: str | None = None


BatchValue = BatchPower | str | None


# 套用時另帶預覽看到的原值，用來發現預覽後的變動。
class BatchApplyTarget(BatchTarget):
    before: BatchValue


# 同一台重複出現時無法對應預覽結果，直接拒絕。
def _unique_targets[T: BatchTarget](targets: list[T]) -> list[T]:
    if len({t.id for t in targets}) != len(targets):
        raise ValueError("設備重複")
    return targets


class _DeviceBatch[T: BatchTarget](BaseModel):
    targets: Annotated[list[T], Field(min_length=1), AfterValidator(_unique_targets)]


# 設定位置；null 或空白表示清除。
class LocationBatch[T: BatchTarget](_DeviceBatch[T]):
    operation: Literal["location"]
    value: OptionalText


# 指定供電的 UPS，同時把供電方式設為 UPS；value 是 UPS 的設備 ID。
class UpsBatch[T: BatchTarget](_DeviceBatch[T]):
    operation: Literal["ups"]
    value: int


class StatusBatch[T: BatchTarget](_DeviceBatch[T]):
    operation: Literal["status"]
    value: DeviceStatus


class BatchRowError(BaseModel):
    code: str
    message: str


# 預覽的一列；設備不存在或已換成另一台時沒有名稱與原值。
class BatchRow(BaseModel):
    id: int
    name: str | None
    before: BatchValue
    after: BatchValue
    changed: bool
    errors: list[BatchRowError]


class BatchApplied(BaseModel):
    updated: int

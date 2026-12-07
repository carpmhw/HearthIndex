from typing import Literal, get_args

# 設備圖示代號：用本專案自己的語意名稱，與前端圖示庫解耦，換圖示庫不必改資料。
# 順序即前端選擇器的顯示順序；前端從 OpenAPI 列舉取得同一份清單。
DeviceIcon = Literal[
    "router",
    "switch",
    "access_point",
    "board",
    "rack",
    "nas",
    "server",
    "desktop",
    "hypervisor",
    "vm",
    "container",
    "hdd",
    "ssd",
    "memory",
    "ups",
    "cloud",
    "phone",
    "smart_home",
    "tv",
    "tablet",
    "laptop",
    "game",
    "speaker",
    "camera",
    "doorbell",
    "plug",
    "bulb",
    "sensor",
    "printer",
    "watch",
    "headphones",
    "streamer",
    "generic",
]

DEVICE_ICONS: tuple[str, ...] = get_args(DeviceIcon)

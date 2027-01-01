from dataclasses import dataclass
from datetime import datetime
from typing import Optional

_READ_STATUS_FINISHED = 2


@dataclass
class Book:
    """書籍實體類"""
    id: str
    title: str
    author: Optional[str] = None
    subtitle: Optional[str] = None
    publisher: Optional[str] = None
    isbn: Optional[str] = None
    description: Optional[str] = None
    percent_read: Optional[float] = None
    date_last_read: Optional[datetime] = None
    time_spent_reading: Optional[int] = None
    last_time_finished_reading: Optional[datetime] = None
    image_id: Optional[str] = None  # Kobo content.ImageId → Kobo 圖床書封
    read_status: Optional[int] = None  # Kobo content.ReadStatus：0 未讀／1 閱讀中／2 讀完
    has_finished_event: bool = False  # Kobo Event 表有「讀完」事件

    @property
    def is_finished(self) -> bool:
        """曾經讀完過。刻意不看 percent_read：重新打開讀完的書，Kobo 會從 1% 重新開始。"""
        return (
            self.read_status == _READ_STATUS_FINISHED
            or bool(self.last_time_finished_reading)
            or self.has_finished_event
        )

    def get_clean_title(self) -> str:
        """獲取不含副標題的清潔標題"""
        if ":" in self.title:
            return self.title.split(":")[0].strip()
        return self.title.strip()
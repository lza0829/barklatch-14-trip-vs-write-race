"""测试专用故障注入开关。

默认全关，生产路径无任何分支效果。联调夹具置 True 后，
对应操作在板级锁内、落库之后、事务提交之前抛错，验证整笔回滚。
"""
from __future__ import annotations

FAIL_AFTER_LOCK: dict[str, bool] = {
    "trip": False,
    "write": False,
    "recover": False,
}

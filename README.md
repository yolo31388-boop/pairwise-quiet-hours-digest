# pairwise-quiet-hours-digest

## 领域

应用开发

## 主题

免打扰时段与通知摘要

## 说明

时段按时区、堆积按摘要、清除按单条。

## 目录

- `desktop/__init__.py`
- `desktop/quiethours.py`：15 个待实现函数，当前全部抛出 `NotImplementedError`
- `tests/test_quiethours.py`：15 个参数化用例
- `conftest.py`：把仓库根目录加入 `sys.path`

## 运行

```bash
python -m pytest -q
```

初始状态：15 个用例全部失败。

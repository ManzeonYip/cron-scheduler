# 通用定时任务执行器

一个基于 Python 的通用定时任务执行程序，支持为每个脚本单独设置执行时间。

## 目录结构

```
cron-scheduler/
├── scheduler.py          # 主程序
├── config.yaml           # 配置文件
├── scripts/              # 脚本存放目录
│   ├── example_script.sh
│   └── example_script.yaml
├── logs/                 # 日志目录
└── README.md
```

## 快速开始

### 1. 安装依赖

```bash
pip install pyyaml schedule
```

### 2. 配置脚本

每个脚本需要一个对应的配置文件（`.yaml` 或 `.json`），放在 `scripts/` 目录下：

**YAML 格式 (example_script.yaml):**
```yaml
name: "示例脚本"
description: "这是一个示例脚本"
command: "bash scripts/example_script.sh"
schedule:
  type: "interval"        # interval | cron | once
  minutes: 30             # type=interval: 每30分钟执行
  # cron: "0 9 * * *"     # type=cron: Cron表达式
  # at: "2024-01-01 09:00" # type=once: 一次性执行
enabled: true
timeout: 3600             # 超时时间（秒），0表示无限制
retry: 0                  # 失败重试次数
```

**JSON 格式 (example_script.json):**
```json
{
  "name": "示例脚本",
  "description": "这是一个示例脚本",
  "command": "bash scripts/example_script.sh",
  "schedule": {
    "type": "interval",
    "minutes": 30
  },
  "enabled": true,
  "timeout": 3600,
  "retry": 0
}
```

### 3. 运行

```bash
python scheduler.py

# 后台运行
nohup python scheduler.py > scheduler.log 2>&1 &

# 带配置运行
python scheduler.py --config custom_config.yaml
```

## 配置项说明

| 配置项 | 类型 | 说明 |
|--------|------|------|
| name | string | 脚本名称（用于日志显示） |
| description | string | 脚本描述 |
| command | string | 执行命令 |
| schedule.type | string | 调度类型：`interval`(间隔) / `cron`(Cron表达式) / `once`(一次性) |
| schedule.minutes | int | 间隔分钟数（type=interval时） |
| schedule.cron | string | Cron表达式（type=cron时），格式：分 时 日 月 周 |
| schedule.at | string | 执行时间（type=once时），格式：YYYY-MM-DD HH:MM |
| enabled | bool | 是否启用 |
| timeout | int | 超时秒数，0=无限制 |
| retry | int | 失败重试次数 |

## Cron 表达式示例

- `0 9 * * *` - 每天9:00执行
- `*/15 * * * *` - 每15分钟执行
- `0 9 * * 1-5` - 工作日9:00执行
- `30 18 * * *` - 每天18:30执行

## 查看日志

```bash
# 实时查看日志
tail -f logs/scheduler.log

# 查看所有执行记录
cat logs/execution.log
```

## 管理脚本

- 启用脚本：将 `enabled` 设为 `true` 或创建符号链接
- 禁用脚本：将 `enabled` 设为 `false` 或删除配置文件
- 无需重启程序，配置文件变更会自动检测并生效

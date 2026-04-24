#!/bin/bash
# 示例脚本：每天早上9点执行备份任务
# 配置：每60分钟执行一次，实际使用时改为 cron: "0 9 * * *"

echo "[Backup] 开始备份任务 $(date)"
echo "[Backup] 模拟备份操作..."
sleep 2
echo "[Backup] 备份完成 $(date)"

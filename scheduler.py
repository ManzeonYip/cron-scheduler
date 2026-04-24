#!/usr/bin/env python3
"""
通用定时任务执行器
==================
支持为每个脚本单独设置执行时间（间隔、Cron、一次性）

使用方法:
    python scheduler.py                    # 使用默认配置
    python scheduler.py --config xxx.yaml  # 指定配置文件
"""

import os
import sys
import time
import subprocess
import signal
import argparse
import logging
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Any, Optional, List
import yaml
import threading
import re

# ============ 配置 ============
DEFAULT_CONFIG = {
    "scripts_dir": "scripts",
    "logs_dir": "logs",
    "poll_interval": 60,       # 扫描脚本配置的间隔（秒）
    "log_level": "INFO",
    "max_concurrent": 5,       # 最大并发执行数
}

# ============ 日志设置 ============
def setup_logging(logs_dir: str, log_level: str = "INFO"):
    """配置日志"""
    os.makedirs(logs_dir, exist_ok=True)
    
    log_file = os.path.join(logs_dir, "scheduler.log")
    exec_log_file = os.path.join(logs_dir, "execution.log")
    
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler()
        ]
    )
    
    # 执行记录日志（追加模式）
    exec_logger = logging.getLogger("execution")
    exec_logger.setLevel(logging.INFO)
    exec_handler = logging.FileHandler(exec_log_file, encoding="utf-8")
    exec_handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    exec_logger.addHandler(exec_handler)
    
    return logging.getLogger("scheduler")

# ============ 配置解析 ============
def load_script_config(config_path: Path) -> Optional[Dict[str, Any]]:
    """加载单个脚本配置"""
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            if config_path.suffix in [".yaml", ".yml"]:
                return yaml.safe_load(f)
            elif config_path.suffix == ".json":
                return json.load(f)
    except Exception as e:
        logging.warning(f"加载配置失败 {config_path}: {e}")
    return None

def parse_schedule(schedule: Dict[str, Any]) -> Dict[str, Any]:
    """解析调度配置，返回标准化的调度信息"""
    schedule_type = schedule.get("type", "interval")
    
    result = {
        "type": schedule_type,
        "raw": schedule
    }
    
    if schedule_type == "interval":
        minutes = schedule.get("minutes", 60)
        result["interval"] = timedelta(minutes=minutes)
        result["next_run"] = datetime.now() + result["interval"]
        
    elif schedule_type == "cron":
        cron_expr = schedule.get("cron", "")
        result["cron"] = cron_expr
        result["next_run"] = _parse_cron_next(cron_expr)
        
    elif schedule_type == "once":
        at_time = schedule.get("at", "")
        result["at"] = at_time
        try:
            result["next_run"] = datetime.strptime(at_time, "%Y-%m-%d %H:%M")
        except ValueError:
            logging.error(f"一次性任务时间格式错误: {at_time}, 期望格式: YYYY-MM-DD HH:MM")
            result["next_run"] = None
    
    return result

def _parse_cron_next(cron_expr: str) -> Optional[datetime]:
    """解析Cron表达式，计算下次执行时间（简化版）"""
    parts = cron_expr.split()
    if len(parts) != 5:
        logging.warning(f"Cron表达式格式错误: {cron_expr}")
        return None
    
    now = datetime.now()
    minute, hour, day, month, weekday = parts
    
    def get_next_value(curr: int, spec: str, max_val: int) -> Optional[int]:
        """计算下一个匹配的值"""
        if spec == "*":
            return curr
        if spec.startswith("*/"):
            step = int(spec[2:])
            return ((curr // step) + 1) * step if curr % step != 0 else curr
        if "," in spec:
            for v in map(int, spec.split(",")):
                if v >= curr:
                    return v
            return None
        if "-" in spec:
            start, end = map(map_int, spec.split("-"))
            if curr <= start:
                return start
            return None
        try:
            v = int(spec)
            return v if v >= curr else None
        except ValueError:
            return None
    
    # 简单实现：找下一个匹配的时间
    for delta in range(1440):  # 最多查找24小时内的
        check_time = now + timedelta(minutes=delta)
        
        m = get_next_value(check_time.minute, minute, 59)
        if m is None:
            continue
        h = get_next_value(check_time.hour, hour, 23)
        if h is None:
            continue
            
        # 检查日期/星期约束（简化）
        dom_match = day == "*" or str(check_time.day) == day
        dow_match = weekday == "*" or str(check_time.weekday()) in [str((int(w)-1)%7) for w in weekday.split(',')]
        
        if dom_match and dow_match:
            return check_time.replace(minute=m, second=0, microsecond=0)
    
    return now + timedelta(days=1)

# ============ 任务执行 ============
class TaskRunner:
    """任务执行器"""
    
    def __init__(self, logs_dir: str, max_concurrent: int = 5):
        self.logs_dir = logs_dir
        self.max_concurrent = max_concurrent
        self.running_tasks: Dict[str, subprocess.Popen] = {}
        self.lock = threading.Lock()
        self.exec_logger = logging.getLogger("execution")
    
    def run_script(self, script_config: Dict[str, Any]) -> bool:
        """执行脚本"""
        name = script_config.get("name", "unknown")
        command = script_config.get("command", "")
        timeout = script_config.get("timeout", 0)
        retry = script_config.get("retry", 0)
        
        if not command:
            logging.error(f"[{name}] 未设置执行命令")
            return False
        
        attempt = 0
        success = False
        
        while attempt <= retry and not success:
            attempt += 1
            if attempt > 1:
                logging.info(f"[{name}] 第 {attempt} 次重试...")
            
            try:
                logging.info(f"[{name}] 开始执行: {command}")
                self.exec_logger.info(f"[{name}] START {command}")
                
                start_time = time.time()
                result = subprocess.run(
                    command,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=timeout if timeout > 0 else None,
                    cwd=os.getcwd()
                )
                elapsed = time.time() - start_time
                
                if result.returncode == 0:
                    success = True
                    logging.info(f"[{name}] 执行成功 (耗时: {elapsed:.2f}s)")
                    self.exec_logger.info(f"[{name}] SUCCESS ({elapsed:.2f}s)")
                    if result.stdout:
                        for line in result.stdout.strip().split("\n")[-10:]:
                            logging.debug(f"  stdout: {line}")
                else:
                    logging.warning(f"[{name}] 执行失败 (返回码: {result.returncode})")
                    self.exec_logger.warning(f"[{name}] FAILED (code={result.returncode})")
                    if result.stderr:
                        for line in result.stderr.strip().split("\n")[-5:]:
                            logging.warning(f"  stderr: {line}")
                            
            except subprocess.TimeoutExpired:
                logging.error(f"[{name}] 执行超时 (超时: {timeout}s)")
                self.exec_logger.error(f"[{name}] TIMEOUT ({timeout}s)")
                
            except Exception as e:
                logging.error(f"[{name}] 执行异常: {e}")
                self.exec_logger.error(f"[{name}] ERROR {e}")
        
        if not success:
            self.exec_logger.error(f"[{name}] FAILED after {attempt} attempts")
            
        return success
    
    def run_async(self, script_config: Dict[str, Any]):
        """异步执行脚本"""
        with self.lock:
            name = script_config.get("name", "unknown")
            if len(self.running_tasks) >= self.max_concurrent:
                logging.warning(f"[{name}] 达到最大并发数 ({self.max_concurrent})，等待执行...")
                return False
            
            thread = threading.Thread(target=self._run_thread, args=(script_config,))
            thread.daemon = True
            thread.start()
            return True
    
    def _run_thread(self, script_config: Dict[str, Any]):
        """线程执行"""
        name = script_config.get("name", "unknown")
        self.running_tasks[name] = None
        try:
            self.run_script(script_config)
        finally:
            with self.lock:
                self.running_tasks.pop(name, None)

# ============ 调度器 ============
class CronScheduler:
    """定时任务调度器"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.scripts_dir = config.get("scripts_dir", "scripts")
        self.logs_dir = config.get("logs_dir", "logs")
        self.poll_interval = config.get("poll_interval", 60)
        self.max_concurrent = config.get("max_concurrent", 5)
        
        self.logger = setup_logging(self.logs_dir, config.get("log_level", "INFO"))
        self.runner = TaskRunner(self.logs_dir, self.max_concurrent)
        
        self.tasks: Dict[str, Dict[str, Any]] = {}
        self.last_modified: Dict[str, float] = {}
        self.running = True
        
        # 创建必要目录
        os.makedirs(self.scripts_dir, exist_ok=True)
        os.makedirs(self.logs_dir, exist_ok=True)
    
    def load_scripts(self):
        """加载所有脚本配置"""
        scripts_path = Path(self.scripts_dir)
        if not scripts_path.exists():
            self.logger.warning(f"脚本目录不存在: {self.scripts_dir}")
            return
        
        for config_file in scripts_path.glob("*.yaml"):
            self._load_single_script(config_file)
        for config_file in scripts_path.glob("*.json"):
            self._load_single_script(config_file)
    
    def _load_single_script(self, config_file: Path):
        """加载单个脚本配置"""
        try:
            mtime = config_file.stat().st_mtime
            if config_file.name in self.last_modified and self.last_modified[config_file.name] == mtime:
                return
            
            config = load_script_config(config_file)
            if not config:
                return
            
            name = config.get("name", config_file.stem)
            enabled = config.get("enabled", True)
            
            if not enabled:
                self.logger.info(f"跳过禁用的脚本: {name}")
                self.tasks.pop(config_file.name, None)
                return
            
            schedule = parse_schedule(config.get("schedule", {}))
            if schedule.get("next_run") is None and schedule["type"] != "interval":
                return
            
            task_info = {
                "name": name,
                "config": config,
                "schedule": schedule,
                "config_file": str(config_file)
            }
            
            self.tasks[config_file.name] = task_info
            self.last_modified[config_file.name] = mtime
            
            next_run = schedule.get("next_run")
            next_str = next_run.strftime("%Y-%m-%d %H:%M:%S") if next_run else "N/A"
            self.logger.info(f"加载任务: {name} | 下次执行: {next_str} | 类型: {schedule['type']}")
            
        except Exception as e:
            self.logger.error(f"加载脚本失败 {config_file}: {e}")
    
    def check_and_run(self):
        """检查并执行到期的任务"""
        now = datetime.now()
        
        for name, task in list(self.tasks.items()):
            schedule = task["schedule"]
            next_run = schedule.get("next_run")
            
            if next_run and now >= next_run:
                self.logger.info(f"触发任务: {task['name']}")
                
                # 异步执行
                self.runner.run_async(task["config"])
                
                # 计算下次执行时间
                if schedule["type"] == "once":
                    # 一次性任务执行后移除
                    self.logger.info(f"一次性任务完成，移除: {task['name']}")
                    self.tasks.pop(name)
                    self.last_modified.pop(task["config_file"], None)
                else:
                    # 更新下次执行时间
                    schedule["next_run"] = now + schedule.get("interval", timedelta(minutes=60))
                    next_str = schedule["next_run"].strftime("%Y-%m-%d %H:%M:%S")
                    self.logger.debug(f"任务 {task['name']} 下次执行: {next_str}")
    
    def run(self):
        """运行调度器"""
        self.logger.info("=" * 50)
        self.logger.info("定时任务调度器启动")
        self.logger.info(f"脚本目录: {self.scripts_dir}")
        self.logger.info(f"轮询间隔: {self.poll_interval}s")
        self.logger.info("=" * 50)
        
        # 设置信号处理
        def signal_handler(signum, frame):
            self.logger.info("收到退出信号，正在停止...")
            self.running = False
        
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        
        # 初始加载
        self.load_scripts()
        
        last_poll = 0
        
        # 主循环
        while self.running:
            now = time.time()
            
            # 定期扫描脚本目录
            if now - last_poll >= self.poll_interval:
                self.load_scripts()
                last_poll = now
            
            # 检查并执行任务
            self.check_and_run()
            
            # 短暂休眠避免CPU占用过高
            time.sleep(1)
        
        self.logger.info("调度器已停止")

# ============ 主程序 ============
def main():
    parser = argparse.ArgumentParser(description="通用定时任务执行器")
    parser.add_argument("--config", "-c", default="config.yaml", help="配置文件路径")
    parser.add_argument("--scripts-dir", "-s", help="脚本目录（覆盖配置）")
    parser.add_argument("--poll-interval", "-p", type=int, help="轮询间隔（秒，覆盖配置）")
    args = parser.parse_args()
    
    # 加载配置
    config = DEFAULT_CONFIG.copy()
    
    if os.path.exists(args.config):
        try:
            with open(args.config, "r", encoding="utf-8") as f:
                if args.config.endswith(".json"):
                    user_config = json.load(f)
                else:
                    user_config = yaml.safe_load(f) or {}
                config.update(user_config)
        except Exception as e:
            print(f"加载配置文件失败: {e}")
            sys.exit(1)
    
    # 命令行参数覆盖
    if args.scripts_dir:
        config["scripts_dir"] = args.scripts_dir
    if args.poll_interval:
        config["poll_interval"] = args.poll_interval
    
    # 启动调度器
    scheduler = CronScheduler(config)
    scheduler.run()

if __name__ == "__main__":
    main()

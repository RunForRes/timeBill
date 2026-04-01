"""timeBill 命令行入口。"""

import argparse
import logging
import signal
import sys
import time
from datetime import datetime, date, timedelta, timezone

from timebill.config import load_config, get_db_path
from timebill.db import init_db, get_events_since, get_events_for_date
from timebill.llm import create_client, PROVIDERS
from timebill.sync import check_aw_health, sync_events
from timebill.detector import categorize_app, should_trigger
from timebill.summarizer import summarize, template_fallback

logger = logging.getLogger("timebill")


def _get_aw_client():
    """创建 ActivityWatch 客户端。"""
    try:
        import aw_client
        return aw_client.ActivityWatchClient("timebill")
    except Exception as e:
        print(f"错误: 无法连接 ActivityWatch: {e}")
        print("请确保 ActivityWatch 已安装并正在运行。")
        print("下载地址: https://activitywatch.net/")
        sys.exit(1)


def cmd_summary(config, conn, llm):
    """显示最近 2 小时的活动摘要。"""
    since = (datetime.now() - timedelta(hours=2)).isoformat()
    events = get_events_since(conn, since, exclude_afk=True)

    if not events:
        print("最近 2 小时没有活动记录。")
        return

    for ev in events:
        ev["category"] = categorize_app(
            ev["app_name"], ev.get("window_title", ""), config, conn
        )

    result = summarize(events, llm=llm)
    print(result)


def cmd_timeline(config, conn, target_date: date | None = None):
    """显示一天的活动时间线。"""
    d = target_date or date.today()
    events = get_events_for_date(conn, d)

    if not events:
        print(f"{d.isoformat()} 没有活动记录。")
        return

    print(f"{d.isoformat()} 的时间线")
    print("=" * 50)

    for ev in events:
        if ev.get("is_afk"):
            continue
        start = ev["timestamp_start"][11:16]
        end = ev["timestamp_end"][11:16]
        app = ev["app_name"]
        cat = categorize_app(app, ev.get("window_title", ""), config, conn)
        duration_min = round(ev["duration_seconds"] / 60)
        print(f"  {start}-{end}  {app} ({cat}, {duration_min}min)")


def cmd_watch(config, conn, aw_client, llm):
    """启动轮询，检测休闲触发并推送摘要。Ctrl-C 退出。"""
    poll_interval = config.get("poll_interval_seconds", 12)
    last_notification_time = None
    daily_count = 0
    last_reset_date = date.today()

    provider = config.get("llm_provider", "ollama")
    print(f"正在监控休闲触发（每 {poll_interval} 秒轮询，LLM: {provider}）...")
    print("按 Ctrl-C 停止。\n")

    running = True

    def handle_sigint(sig, frame):
        nonlocal running
        running = False
        print("\n停止监控。")

    signal.signal(signal.SIGINT, handle_sigint)

    while running:
        try:
            if date.today() != last_reset_date:
                daily_count = 0
                last_reset_date = date.today()

            since = datetime.now(timezone.utc) - timedelta(minutes=5)
            sync_events(aw_client, conn, since=since, config=config)

            recent = get_events_since(
                conn,
                (datetime.now() - timedelta(seconds=poll_interval * 2)).isoformat(),
                exclude_afk=True,
            )

            if recent:
                latest = recent[-1]
                current_app = latest["app_name"]
                current_title = latest.get("window_title", "")

                if should_trigger(
                    conn, config,
                    last_notification_time, daily_count,
                    current_app, current_title,
                ):
                    summary_since = (datetime.now() - timedelta(hours=2)).isoformat()
                    summary_events = get_events_since(
                        conn, summary_since, exclude_afk=True
                    )
                    for ev in summary_events:
                        ev["category"] = categorize_app(
                            ev["app_name"], ev.get("window_title", ""), config, conn
                        )

                    result = summarize(summary_events, llm=llm)
                    print(f"\n{'='*50}")
                    print(f"[{datetime.now().strftime('%H:%M')}] 时间回顾!")
                    print(result)
                    print(f"{'='*50}\n")

                    last_notification_time = datetime.now()
                    daily_count += 1

        except Exception as e:
            logger.warning("监控循环错误: %s", e)

        time.sleep(poll_interval)


def main():
    parser = argparse.ArgumentParser(
        prog="timebill",
        description="被动时间追踪，智能 AI 回顾",
    )
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="显示调试日志")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("summary", help="显示最近 2 小时的活动摘要")

    timeline_parser = subparsers.add_parser("timeline", help="显示一天的活动时间线")
    timeline_parser.add_argument("--date", help="日期，格式 YYYY-MM-DD（默认今天）")

    subparsers.add_parser("watch", help="启动轮询监控（Ctrl-C 停止）")

    providers_str = ", ".join(PROVIDERS.keys())
    subparsers.add_parser("providers", help=f"显示支持的 LLM 提供商: {providers_str}")

    args = parser.parse_args()

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    if args.command is None:
        parser.print_help()
        sys.exit(0)

    if args.command == "providers":
        print("支持的 LLM 提供商:")
        print(f"{'提供商':<10} {'默认模型':<25} {'API Key 环境变量'}")
        print("-" * 60)
        for name, info in PROVIDERS.items():
            model = info["default_model"]
            env = info.get("env_key", "无需（本地）")
            print(f"  {name:<8} {model:<25} {env}")
        print(f"\n当前配置: ~/.timebill/config.json")
        print(f'设置方法: 修改 "llm_provider" 字段为上述提供商名称')
        sys.exit(0)

    config = load_config()
    db_path = get_db_path(config)
    conn = init_db(db_path)

    llm = create_client(config)
    if llm:
        logger.info("LLM: %s (%s)", llm.provider, llm.model)

    try:
        if args.command == "summary":
            aw_client = _get_aw_client()
            if not check_aw_health(aw_client):
                print("警告: ActivityWatch 未响应，使用缓存数据。")
            else:
                sync_events(aw_client, conn)
            cmd_summary(config, conn, llm)

        elif args.command == "timeline":
            target_date = None
            if args.date:
                target_date = date.fromisoformat(args.date)
            cmd_timeline(config, conn, target_date)

        elif args.command == "watch":
            aw_client = _get_aw_client()
            if not check_aw_health(aw_client):
                print("错误: ActivityWatch 未运行。")
                print("请先启动 ActivityWatch，然后运行 'timebill watch'。")
                sys.exit(1)
            cmd_watch(config, conn, aw_client, llm)
    finally:
        conn.close()


if __name__ == "__main__":
    main()

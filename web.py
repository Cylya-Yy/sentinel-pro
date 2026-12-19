"""哨兵 Sentinel · 网页版服务端（纯标准库，无需第三方依赖）。

启动：
    python web.py                 # 默认 http://127.0.0.1:8000
    python web.py --port 8080     # 指定端口

浏览器打开后，输入行业与数据源，即可在网页上完成行业情绪尽调。

接口：
    GET  /api/meta             -> 可用数据源、内置案例
    POST /api/analyze          -> {entity, source, recent_days} 运行流水线并返回报告
    POST /api/followup         -> {entity, source, recent_days, topic} 就该行业的具体话题继续分析情绪
    静态：/  /style.css  /app.js
"""
from __future__ import annotations

import argparse
import hmac
import ipaddress
import json
import os
import sys
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from main import _SOURCE_DESC  # noqa: E402  —— 复用命令行里的数据源说明
from src.collectors import SOURCES  # noqa: E402
from src.pipeline import DEFAULT_OUT, run, run_followup  # noqa: E402
from src.agent import run_investigation  # noqa: E402

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}

# 进程内缓存：key = "entity|source|recent_days"，value = 已分析帖子列表。
# 「进一步讨论」复用它，避免每次追问都重新采集+分析（all 源可能要数十秒）。
_ANALYZED_CACHE: dict[str, list] = {}
_RATE_LOCK = threading.Lock()
_RATE_EVENTS: dict[str, deque] = defaultdict(deque)
_RATE_WINDOW_SECONDS = 60
_RATE_MAX_REQUESTS = 20
_PUBLIC_RATE_WINDOW_SECONDS = 600
_PUBLIC_RATE_MAX_REQUESTS = 5
_MAX_BODY_BYTES = 64 * 1024
_ANALYZE_SLOTS = threading.BoundedSemaphore(3)

# 服务端配置：LLM 语义分析设置。本机读 config.json；密钥也可用环境变量
# SENTINEL_LLM_API_KEY 注入（避免明文写进文件）。
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def _public_demo_enabled() -> bool:
    return os.environ.get("SENTINEL_PUBLIC_DEMO", "").strip().lower() in ("1", "true", "yes", "on")


def _cache_key(entity: str, source: str, recent_days: int) -> str:
    return f"{entity}|{source}|{recent_days}"


def _load_config() -> dict:
    cfg: dict = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                cfg = json.load(fh) or {}
        except (ValueError, OSError):
            cfg = {}
    env_key = os.environ.get("SENTINEL_LLM_API_KEY")
    if env_key:
        llm = cfg.setdefault("llm", {})
        llm["api_key"] = env_key
        llm["enabled"] = True
    return cfg


def _save_llm_settings(llm: dict) -> None:
    cfg: dict = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                cfg = json.load(fh) or {}
        except (ValueError, OSError):
            cfg = {}
    current = cfg.get("llm") or {}
    for key in ("enabled", "base_url", "model", "api_key", "timeout"):
        if key in llm and llm[key] != "":
            current[key] = llm[key]
    if "enabled" in llm:
        current["enabled"] = bool(llm["enabled"])
    cfg["llm"] = current
    with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass
    _ANALYZED_CACHE.clear()  # 配置变更后丢弃旧的分析缓存


def _safe_llm_cfg(cfg: dict) -> dict:
    llm = (cfg or {}).get("llm") or {}
    return {
        "enabled": bool(llm.get("enabled")),
        "base_url": llm.get("base_url", ""),
        "model": llm.get("model", ""),
        "has_key": bool(llm.get("api_key")),
    }


def _meta() -> dict:
    # 不内置演示案例；数据源只在网页里暴露真实联网源（sample 是内置案例数据，故隐藏）
    sources = [s for s in SOURCES if s != "sample"]
    return {
        "industries": _INDUSTRIES,
        "topics": _TOPIC_PRESETS,
        "sources": [{"key": s, "desc": _SOURCE_DESC.get(s, "")} for s in sources
                    if s != "search" or bool((_load_config().get("search") or {}).get("endpoint"))],
        "default_source": "all",
        "public_demo": _public_demo_enabled(),
        "llm": _safe_llm_cfg(_load_config()),
    }


# ---------------------------------------------------------------------------
# 工具化输入：把自由文本尽量改为"选项"，降低使用门槛、强化工具属性。
# 行业与话题均提供预设可选。
# ---------------------------------------------------------------------------
_INDUSTRIES = [
    "新能源汽车", "锂电池", "光伏", "储能", "半导体", "人工智能", "算力",
    "消费电子", "机器人", "白酒", "医药", "创新药", "房地产", "银行",
    "证券", "互联网", "游戏", "军工", "家电", "食品饮料", "航运", "钢铁",
]
_TOPIC_PRESETS = [
    "政策支持 补贴", "补贴退坡", "产能过剩", "价格战 亏损", "技术突破 量产",
    "销量增长 出海", "业绩超预期", "评级下调 减持", "监管处罚 风险", "订单饱满",
]


class Handler(BaseHTTPRequestHandler):
    server_version = "SentinelWeb/1.0"

    def log_message(self, fmt: str, *args) -> None:  # 精简访问日志
        print("[web] " + (fmt % args))

    # ---------- 基础应答 ----------
    def _send(self, data: bytes, ctype: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, obj: dict, status: int = 200) -> None:
        self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", status)

    def _is_loopback(self) -> bool:
        try:
            return ipaddress.ip_address(self.client_address[0]).is_loopback
        except ValueError:
            return False

    def _authorized(self, scope: str) -> bool:
        env_name = "SENTINEL_ADMIN_TOKEN" if scope == "admin" else "SENTINEL_API_TOKEN"
        if scope == "api" and _public_demo_enabled():
            # Public showcase mode: visitors can use analysis without receiving a shared API secret.
            # Admin configuration remains protected by SENTINEL_ADMIN_TOKEN.
            return True
        expected = os.environ.get(env_name, "")
        if expected:
            supplied = self.headers.get("X-Admin-Token" if scope == "admin" else "X-API-Token", "")
            return hmac.compare_digest(supplied, expected)
        return self._is_loopback()

    def _rate_allowed(self) -> bool:
        now = time.monotonic()
        public_demo = _public_demo_enabled()
        # Render terminates public traffic at its proxy and appends the client address to X-Forwarded-For.
        # Use the right-most address so visitors do not all share the proxy's rate-limit bucket.
        forwarded = self.headers.get("X-Forwarded-For", "") if public_demo else ""
        key = (forwarded.split(",")[-1].strip() if forwarded else self.client_address[0])
        window = _PUBLIC_RATE_WINDOW_SECONDS if public_demo else _RATE_WINDOW_SECONDS
        maximum = _PUBLIC_RATE_MAX_REQUESTS if public_demo else _RATE_MAX_REQUESTS
        with _RATE_LOCK:
            events = _RATE_EVENTS[key]
            while events and now - events[0] > window:
                events.popleft()
            if len(events) >= maximum:
                return False
            events.append(now)
        return True

    def _read_json(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send_json({"error": "Content-Length 无效"}, 400)
            return None
        if length < 0 or length > _MAX_BODY_BYTES:
            self._send_json({"error": "请求体过大（上限 64KB）"}, 413)
            return None
        try:
            value = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            self._send_json({"error": "请求体不是合法 JSON"}, 400)
            return None
        if not isinstance(value, dict):
            self._send_json({"error": "请求体必须是 JSON 对象"}, 400)
            return None
        return value

    # ---------- 路由 ----------
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/health":
            return self._send_json({"ok": True, "service": "sentinel-pro"})
        if path == "/api/meta":
            return self._send_json(_meta())
        if path in _STATIC:
            name, ctype = _STATIC[path]
            fp = os.path.join(WEB_DIR, name)
            if not os.path.exists(fp):
                return self.send_error(404, "静态资源缺失")
            with open(fp, "rb") as fh:
                return self._send(fh.read(), ctype)
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        # LLM 设置仅限本机管理员或持有管理员令牌的用户。
        if path == "/api/config":
            if not self._authorized("admin"):
                return self._send_json({"error": "无权修改服务器配置；请使用管理员令牌，或在服务器本机访问。"}, 403)
            payload = self._read_json()
            if payload is None:
                return
            llm = payload.get("llm") or {}
            if not isinstance(llm, dict):
                return self._send_json({"error": "llm 字段必须是对象"}, 400)
            _save_llm_settings(llm)
            return self._send_json({"ok": True, "llm": _safe_llm_cfg(_load_config())})
        if path not in ("/api/analyze", "/api/followup", "/api/investigate"):
            return self.send_error(404)
        if not self._authorized("api"):
            return self._send_json({"error": "需要有效的 API 访问令牌。"}, 401)
        if not self._rate_allowed():
            return self._send_json({"error": "请求过于频繁，请稍后再试。"}, 429)
        payload = self._read_json()
        if payload is None:
            return
        if not _ANALYZE_SLOTS.acquire(blocking=False):
            return self._send_json({"error": "当前分析任务较多，请稍后重试。"}, 429)

        entity = str(payload.get("entity") or "").strip()
        source = str(payload.get("source") or "all").strip()
        try:
            recent_days = int(payload.get("recent_days", 30))
        except (TypeError, ValueError):
            recent_days = 30
        if not entity or len(entity) > 120:
            _ANALYZE_SLOTS.release()
            return self._send_json({"error": "请填写不超过120个字符的行业或公司名称"}, 400)
        if source not in SOURCES:
            _ANALYZE_SLOTS.release()
            return self._send_json({"error": f"未知数据源：{source}"}, 400)
        if source == "search" and not ((_load_config().get("search") or {}).get("endpoint")):
            _ANALYZE_SLOTS.release()
            return self._send_json({"error": "search 数据源尚未配置，请先在服务器 config.json 中配置 search.endpoint。"}, 400)
        if recent_days < 0 or recent_days > 3650:
            _ANALYZE_SLOTS.release()
            return self._send_json({"error": "时间范围必须在0至3650天之间"}, 400)

        # 进一步讨论：就某行业的具体话题继续做情绪分析
        topic = str(payload.get("topic") or "").strip()
        if len(topic) > 120:
            _ANALYZE_SLOTS.release()
            return self._send_json({"error": "话题长度不能超过120个字符"}, 400)
        cache_key = _cache_key(entity, source, recent_days)

        try:
            if path == "/api/investigate":
                analyzed = _ANALYZED_CACHE.get(cache_key)
                if not analyzed:
                    return self._send_json({"error": "请先完成一次整体分析，再启动自主调查。"}, 409)
                investigation = run_investigation(
                    entity, analyzed, source=source, config=_load_config(), recent_days=recent_days)
                return self._send_json({"investigation": investigation})
            if path == "/api/followup":
                if not topic:
                    return self._send_json({"error": "请输入要深入分析的事件或话题"}, 400)
                analyzed = _ANALYZED_CACHE.get(cache_key)
                if analyzed:
                    # 快速路径：复用上次已分析的帖子，只做话题过滤+重新聚合
                    llm = (_load_config().get("llm") or {})
                    engine = "llm" if (llm.get("enabled") and llm.get("api_key")) else "rule"
                    report, md_path, _json_path, matched, total = run_followup(
                        entity, topic, analyzed, source=source, recent_days=recent_days,
                        verbose=False, engine=engine)
                    with open(md_path, "r", encoding="utf-8") as fh:
                        markdown = fh.read()
                    return self._send_json({
                        "report": report.to_dict(),
                        "markdown": markdown,
                        "topic": topic,
                        "matched_count": matched,
                        "total_count": total,
                        "from_cache": True,
                    })
                # 兜底：没有缓存时走完整流程（仍可用，但较慢）
                run_kwargs = {"topic": topic, "label": f"{entity} · {topic}"}
            else:
                run_kwargs = {}

            report, md_path, _json_path, analyzed = run(
                entity, source, _load_config(), DEFAULT_OUT, verbose=False,
                recent_days=recent_days, return_analyzed=True, **run_kwargs)
            _ANALYZED_CACHE[cache_key] = analyzed
            with open(md_path, "r", encoding="utf-8") as fh:
                markdown = fh.read()
        except Exception as exc:  # noqa: BLE001 —— 面向前端的友好错误
            return self._send_json({"error": str(exc)}, 400)
        finally:
            _ANALYZE_SLOTS.release()

        return self._send_json({"report": report.to_dict(), "markdown": markdown,
                                "topic": topic, "from_cache": False})


def main() -> int:
    ap = argparse.ArgumentParser(description="哨兵 Sentinel · 网页版")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"), help="监听地址")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")),
                    help="监听端口")
    args = ap.parse_args()
    try:
        is_loopback = ipaddress.ip_address(args.host).is_loopback
    except ValueError:
        is_loopback = args.host.lower() == "localhost"
    if not is_loopback and (
        (not os.environ.get("SENTINEL_API_TOKEN") and not _public_demo_enabled())
        or not os.environ.get("SENTINEL_ADMIN_TOKEN")
    ):
        ap.error("公网监听必须设置 SENTINEL_API_TOKEN（公开演示模式除外）与 SENTINEL_ADMIN_TOKEN。")

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    print("=" * 56)
    print("  哨兵 Sentinel · 网页版已启动")
    print(f"  本机访问：http://{shown}:{args.port}")
    print(f"  监听地址：{args.host}:{args.port}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 56)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

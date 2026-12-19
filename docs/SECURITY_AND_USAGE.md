# Sentinel Pro：部署与安全说明

## 本地运行

默认仅监听本机回环地址：

```bash
python web.py
```

访问 `http://127.0.0.1:8000`。本机访问时无需 API 令牌；LLM 配置接口仅允许本机调用。

## 公网 / Docker 部署

公网监听必须同时配置两个独立令牌：

- `SENTINEL_API_TOKEN`：分析与自主调查接口的访问令牌。
- `SENTINEL_ADMIN_TOKEN`：修改服务器 LLM 配置的管理员令牌。

示例：

```bash
export SENTINEL_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SENTINEL_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker build -t sentinel-pro .
docker run --rm -p 8000:8000 \
  -e SENTINEL_API_TOKEN="$SENTINEL_API_TOKEN" \
  -e SENTINEL_ADMIN_TOKEN="$SENTINEL_ADMIN_TOKEN" \
  sentinel-pro
```

在网页中分别填写 API 访问令牌和管理员令牌。API 令牌用于分析/追问/自主调查；管理员令牌只用于保存 LLM 设置。请通过 HTTPS 反向代理对外提供服务，不要在公网明文传输令牌。

LLM 密钥优先通过 `SENTINEL_LLM_API_KEY` 环境变量注入。若使用本地配置文件，服务会尽力将 `config.json` 权限收紧为仅当前用户可读写。

## 数据解释边界

- 热搜热度指数只展示，不再作为点赞数参与情绪权重。
- 互动权重先在各平台内部转化为分位数，再用于跨平台聚合；不直接比较不同平台的原始点赞/评论数。
- 媒体报道、普通用户讨论、专业社区讨论和热搜趋势分开统计。
- 多源平台样本数不等于独立证据数；转载、重复内容会去重或提示。
- 股吧采集需要明确的上市公司/证券代码；行业名称不会自动映射到任意第一只股票。
- 证据充分度评分是启发式指标，不是统计置信区间。
- 自建基准集和内部留出集只用于版本回归，不构成真实生产语料准确率保证。

## 自主调查能力

“启动自主调查”会根据初次样本的高频议题和风险信号，生成最多三个核查主题，再选择本次主要来源平台进行定向采集，并分别展示正面与负面讨论作为支持/反证线索。该能力是有界的工具调用循环，不是无限自主研究；重要事实仍需核对公司公告、监管文件及原始数据。

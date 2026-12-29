# bisheng-reverse-proxy

把「毕昇（bisheng）」智能体工作台（Vite SPA + `/workspace/api/v1/*` 后端）反代到本地或自己的域名的几种现成方案：Python 单文件、nginx 模板 + Docker、Caddy。

> 仓库里的域名全部是占位符：`chat.example.edu.cn`（上游）与 `cas.example.edu.cn`（CAS）。部署时换成你自己的上游。

## 能不能反代：实测结论

能。探测到的结构决定了怎么反：

- 前端是 Vite 打包的 SPA，资源根路径 `/workspace/`，全用相对路径，`baseURL` 也是相对的 `/workspace`，**没有写死域名** → 整站可以原样透传。
- API 同源：`/workspace/api/v1/*`；未登录请求返回 `401`。
- 只有两处硬编码域名在 JS 里：
  - 登出：`https://<上游>/cas-check`
  - 401 后：`location.origin + '/cas-check'`（用当前 origin）

三个必踩的坑：

| 坑 | 现象 | 处理 |
|---|---|---|
| Host 头 | 上游按 Host 路由，Host 不匹配时服务端直接断连（curl: (56)） | `Host` 与 TLS SNI 都保持上游域名 |
| CAS 登录 | `service` 参数绑定上游域名，反代到别的域名后登录态对不上 | 保留原域名访问（本地 hosts + 自签证书），或改写 JS 里的域名并确认 CAS 白名单 |
| iframe | 响应带 `X-Frame-Options: SAMEORIGIN` | 反代层剥掉该头 |

另外对话是流式的，必须关代理缓冲、放大超时。

## 文件

```
bisheng-reverse-proxy/
├── proxy.py                         # Python 单文件反代（仅标准库）
├── docker-compose.yml               # nginx 模板方式
├── .env.example
├── nginx/templates/bisheng.conf.template
├── caddy/Caddyfile
├── scripts/verify.sh
└── README.md
```

## 方式 A：Python 单文件（零依赖）

```bash
python proxy.py --upstream chat.example.edu.cn --port 8787
```

带域名改写（把响应文本里的上游域名换成对外域名）：

```bash
python proxy.py --upstream chat.example.edu.cn --port 8787 \
    --public-host 127.0.0.1:8787 --rewrite
```

Windows PowerShell 把 `\` 换成 `` ` `` 或写成一行即可。

说明：

- 支持 GET/POST/PUT/PATCH/DELETE/OPTIONS/HEAD，chunked 流式转发（SSE 可用）。
- **不支持 WebSocket**，需要 WS 请用 nginx / caddy 版。
- `--rewrite` 只改 `text/*`、`application/json`、`application/javascript`、`application/xml`、`application/x-www-form-urlencoded` 这几类响应。

## 方式 B：nginx 模板 + Docker

```bash
cp .env.example .env        # 编辑 UPSTREAM_HOST
docker compose up -d
```

nginx 官方镜像会把 `nginx/templates/bisheng.conf.template` 用 envsubst 渲染成 `/etc/nginx/conf.d/bisheng.conf`。

要启用 sub_filter 域名改写：取消模板里那三行注释，并在 `.env` 里设置 `PUBLIC_HOST`。

## 方式 C：Caddy

```bash
UPSTREAM_HOST=chat.example.edu.cn LISTEN_ADDR=:8080 caddy run --config caddy/Caddyfile
```

## 自检

```bash
BASE=http://127.0.0.1:8787 ./scripts/verify.sh
```

期望：

| 项 | 期望 |
|---|---|
| `GET /workspace/` | 200 |
| `GET /workspace/api/v1/user/info` | 401 |
| `GET /workspace/assets/index.*.js` | 200 |
| `X-Frame-Options` | 无 |

## 脱敏说明

- 所有域名使用 `example.edu.cn` 占位；仓库内不含真实上游域名、会话 ID、账号、token。
- `.env` 在 `.gitignore` 里，不进仓库。

## 已知限制

- 登录态：CAS 的 `service` 需要与注册域名一致；跨域名反代时要么走原域名，要么依赖 CAS 白名单放宽。
- 上游更新后资源 hash 变化，`scripts/verify.sh` 里写死的 JS 文件名可能失效，改成 `index.*.js` 了事。
- Python 版单线程处理长连接（ThreadingHTTPServer），高并发场景请用 nginx/caddy。

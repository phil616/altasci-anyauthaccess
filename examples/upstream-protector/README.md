# upstream-protector

把一次 AnyAuth 手机审批换成一个站点的短期访问权限。每个实例绑定一个指定用户。任何能访问站点的人都可以提出申请，只有被绑定用户的设备能批准。**批准会放行发起请求的浏览器或 API 客户端**，务必核对站点、凭据类型、时长和六位匹配码。没有亲自发起的请求请拒绝。

```text
浏览器 / API → Nginx :443 → upstream-protector 127.0.0.1:8081 → Web 127.0.0.1:8080
                                  ↓ HTTPS
                              AnyAuth API ← Android
```

## 运行

在 AnyAuth Web 中给用户绑定 Android。在「接入应用」创建专用应用，只允许目标用户和 `session.login`，按需指定最低等级，保存 Client ID 与一次性显示的 Client Token。CLI 用现有的 `GET /api/v1/client` 完成绑定，校验应用 ID、API 地址、用户权限和公钥指纹，将用户名解析为固定主体 UUID。普通应用 Token 无权创建新应用。详见[接入指南](../../docs/integration.md)。

用 Go 1.24+ 构建。程序和登录页面都在 [main.go](main.go)，运行时只需二进制、配置及可选的私有 CA。

```bash
cd examples/upstream-protector
CGO_ENABLED=0 go build -trimpath -o upstream-protector .
./upstream-protector cli \
  --api https://anyauth-api.example.com \
  --client-id '<Web 上显示的应用 UUID>' --user alice
./upstream-protector serve
```

根据提示输入 Client Token，也可从标准输入读取一行。默认原子写入当前目录的 `protector.json`（0600，含明文 Token，重复运行会替换）。两种模式都支持 `--config`。首次发现和换钥时请通过可信渠道核对 API 地址。API 必须使用 HTTPS，私有 CA 可加 `--ca /etc/upstream-protector/ca.pem`，服务进程需要能读取此文件。

本地确保业务服务已在 127.0.0.1:8080 运行。例如另开终端，在空目录中运行 `python3 -m http.server 8080 --bind 127.0.0.1`。打开 http://127.0.0.1:8081/ ，点击「申请访问」，将 AnyAuth Android 切到前台，核对后批准。页面每五秒轮询，成功后刷新原 URL。拒绝或超时后需重新申请。仅未认证的 HTML GET 展示登录页，API 及写请求返回 401，保护器不保存或自动重放请求体。

| 参数 | 默认值和作用 |
| --- | --- |
| cli --site | `http://127.0.0.1:8081`，浏览器实际访问的 origin，不带路径或末尾斜杠 |
| cli --upstream | `http://127.0.0.1:8080`，业务服务 origin，HTTP 仅限回环地址 |
| cli --port | 8081，只监听 127.0.0.1，修改时同时调整 site 或 Nginx |
| cli --level | 应用最低等级，可指定 confirm、password 或 bio |
| cli --ttl | 凭据有效期 900 秒，可选 1–86400 秒 |
| serve --idle-conns | 上游最多保留 128 个空闲连接，活动连接数没有此限制 |

## systemd 与 Nginx

以 app.example.com 为例，替换域名、证书路径、应用和用户名。在构建目录执行以下命令。服务使用 systemd 的动态用户和只读凭据目录，需支持 LoadCredential 和 %d。采用私有 CA 时将证书放到服务可读的路径，避免放在用户主目录。

```bash
sudo install -m 0755 upstream-protector /usr/local/bin/
sudo /usr/local/bin/upstream-protector cli \
  --config /etc/upstream-protector/protector.json \
  --api https://anyauth-api.example.com \
  --client-id '<应用 UUID>' --user alice --site https://app.example.com
sudo install -m 0644 upstream-protector.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now upstream-protector
sudo journalctl -u upstream-protector -f
```

将 [nginx.conf](nginx.conf) 中的域名和 TLS 文件改好，放入 Nginx 的 http 块包含的配置目录，执行 `sudo nginx -t && sudo systemctl reload nginx`。所有路径都转给 8081，包括 `/_cgi_auth`。不要在前面缓存受保护内容、拦截 401、开启跨域管理接口或额外暴露 8080。只绑定回环仍允许同机进程直连，若同机存在不可信用户，请另做网络隔离。外网部署请在 Nginx 对申请入口按来源限流。

[systemd 单元](upstream-protector.service) 在异常退出后自动重启。Go 按请求并发处理，共用上游连接池，流式转发，审批期间不持锁等待网络。SIGTERM 时最多等待 30 秒让普通 HTTP 请求结束。已升级的 WebSocket 只在握手时检查凭据，重启会断开。容量受上游、文件描述符、Nginx 和主机资源限制。

## API 访问

以下示例需要 Bash、curl 和 jq。Origin 应与配置一致。保护器会验签并检查请求、主体、动作、级别、随机挑战和站点参数，消费并验证一次性 Grant 后才签发本站 JWT。不要把应用 Token 或 Grant 传给保护器的访问接口。

```bash
site=https://app.example.com
auth_post() {
  curl -fsS -X POST -H "Origin: $site" -H "X-AnyAuth: $2" "$site/_cgi_auth/$1"
}
request=$(auth_post start bearer) || exit 1
jq -r .code <<<"$request"
handle=$(jq -er .handle <<<"$request") || exit 1
# 打开手机核对匹配码，批准后返回短期 JWT
while sleep 5; do
  result=$(auth_post poll "$handle") || exit 1
  if [ -n "$result" ]; then
    token=$(jq -er .access_token <<<"$result") || exit 1
    break
  fi
done
curl -H "Authorization: Bearer $token" "$site/"
unset request handle result token
```

- 管理端点仅接受同源 POST。start 的 X-AnyAuth 值为 cookie 或 bearer。poll 使用随机领取句柄，只交给发起方，须像密码一样保密。202 表示等待，200 表示领取成功，403 表示未获批准，410 表示已使用、过期或不存在，502 表示服务或校验失败。单实例每五秒允许一次新申请，最多保留八个待处理申请。
- HTTPS 登录 Cookie 使用 `__Host-anyauth_access`、Secure、HttpOnly 和 SameSite=Lax。本地 HTTP 仅供开发，浏览器 Cookie 不按端口隔离。发送同源 POST 到 `/_cgi_auth/logout` 并设置 `X-AnyAuth: cookie` 可清除浏览器 Cookie。持有副本的人仍可使用至过期。
- Bearer 优先于 Cookie，两种凭据不能互换。保护器移除自身 Cookie、Bearer 和伪造的认证头，保留业务 Cookie，固定公网 Host 与协议，禁止缓存响应。此例占用 Authorization Bearer 和 `/_cgi_auth` 路径，业务服务仍须自行处理业务权限和 CSRF。
- 单实例在内存保存待审批记录和随机 JWT 密钥，每次访问本地验签。AnyAuth 权限或设备撤销不会即时撤销已签发凭据。紧急失效可重启服务，所有凭据和待领取记录同时失效。轮换应用 Token 或签名公钥后重新运行 cli，再执行 `sudo systemctl restart upstream-protector`。

## 测试

从仓库根目录运行 `uv run --env-file .env pytest -q tests/integration/test_upstream_protector.py`。需要项目测试 PostgreSQL、Go、OpenSSL 及 Playwright Chromium。测试启动编译后的 Go 程序，通过临时 HTTPS 转接到真实 AnyAuth 测试实例，以测试设备密钥签署决定。

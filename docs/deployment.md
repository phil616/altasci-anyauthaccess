# 部署与运维

先阅读 [配置](configuration.md)，准备 PostgreSQL、前端域名 `anyauth.example.com` 和后端域名 `anyauth-api.example.com`，两个域名均配置 HTTPS。Docker 镜像只运行后端 API，前端是独立静态组件，不需要 Docker 或常驻 Node 服务。根目录 `compose.yaml` 仅用于开发。

| 地址 | 部署内容 |
| --- | --- |
| `https://anyauth.example.com` | 独立前端 `web/console/dist/`，提供 SPA 路由回退 |
| `https://anyauth-api.example.com` | 反代后端容器，提供 `/web/api/`、`/api/v1/` 和健康接口 |

## 前端静态部署

```bash
npm --prefix web/console ci --ignore-scripts
cp web/console/.env.example web/console/.env
# 确认 .env 中 VITE_API_BASE_URL=https://anyauth-api.example.com
npm --prefix web/console run build
```

将 `web/console/dist/` 下的全部文件部署到静态站点根目录。Nginx 示例见 [frontend.nginx.conf](../deploy/frontend.nginx.conf)，示例根目录为 `/srv/anyauth-console`；配置证书路径后启用。其他静态托管平台也需要将 `/devices`、`/security` 等前端路由回退到 `index.html`，而不是返回 404。

前端不反代 API；浏览器直接请求后端域名。静态托管需要设置 CSP，`connect-src` 仅允许后端 API 地址；示例同时提供 HTTPS 重定向、HSTS、禁止嵌入和 MIME 嗅探等响应头。MUI/Emotion 在浏览器生成样式，因此静态前端允许内联样式，脚本仍只允许本站。修改 `.env` 后需重新构建；自定义 API 域名时同步更新 CSP 的 `connect-src`。

## Docker 启动

在服务器设置环境变量。数据库 URL 用隐藏输入，不写入命令历史：

```bash
export APP_ENV=production
export PUBLIC_URL=https://anyauth-api.example.com
export ALLOWED_HOSTS='["anyauth-api.example.com"]'
export WEB_ORIGINS='["https://anyauth.example.com"]'
export SERVER_ISSUER=anyauth
read -rsp 'DATABASE_URL: ' DATABASE_URL
printf '\n'
export DATABASE_URL
```

首次部署创建专用密钥目录，初始化后持久保存密钥，不在重启时重新生成身份。以 root 执行：

```bash
docker build -t anyauth:1.0.0 .
install -d -o 10001 -g 10001 -m 700 /opt/anyauth/keys
docker run --rm \
  -e APP_ENV -e DATABASE_URL -e PUBLIC_URL -e ALLOWED_HOSTS -e WEB_ORIGINS -e SERVER_ISSUER \
  --mount type=bind,src=/opt/anyauth/keys,dst=/app/var/keys \
  anyauth:1.0.0 anyauth keys-init
```

启动服务并将反向代理转发到本机 5011。容器访问宿主数据库时，URL 可使用 `host.docker.internal`；该主机名不代表容器自身。

```bash
docker run -d --name anyauth --restart unless-stopped \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  --cap-drop ALL --security-opt no-new-privileges:true \
  --add-host=host.docker.internal:host-gateway \
  -p 127.0.0.1:5011:8000 \
  -e APP_ENV -e DATABASE_URL -e PUBLIC_URL -e ALLOWED_HOSTS -e WEB_ORIGINS -e SERVER_ISSUER \
  --mount type=bind,src=/opt/anyauth/keys,dst=/app/var/keys,readonly \
  anyauth:1.0.0
```

启动会自动迁移数据库。首次创建管理员，然后打开前端 `https://anyauth.example.com` 登录：

```bash
docker exec -it anyauth anyauth subject-create --username owner --display-name 管理员
docker exec -it anyauth anyauth web-account-create --subject owner --role admin
docker exec anyauth anyauth check
docker inspect --format '{{json .State.Health}}' anyauth
docker logs --tail 80 anyauth
```

没有默认账户。业务用户、设备绑定、应用接入由 Web 管理，详见 [Web 控制台](web-console.md)。容器迁移与开户均复用同一个 `DATABASE_URL`；需要独立迁移账户的组织可自行运行迁移命令，见 [迁移说明](database-migrations.md)。

## 可选：包含数据库与 TLS 网关的 Compose

`deploy/compose.production.yaml` 提供后端及其 PostgreSQL、TLS 网关基础设施，不包含前端。已有数据库和反代时不需要它。设置 `PUBLIC_DOMAIN=anyauth-api.example.com`、`WEB_DOMAIN=anyauth.example.com`、`POSTGRES_PASSWORD`、`DATABASE_URL` 和 `SECRETS_DIR`，再执行：

```bash
docker compose -f deploy/compose.production.yaml up -d --build --wait
docker compose -f deploy/compose.production.yaml exec api anyauth subject-create --username owner
docker compose -f deploy/compose.production.yaml exec api anyauth web-account-create --subject owner --role admin
```

此示例创建 `anyauth_owner` 数据库用户和 `anyauth` 数据库，并使用 `postgres_data` 卷持久保存数据。`DATABASE_URL` 应连接 `postgres:5432/anyauth`，密码与 `POSTGRES_PASSWORD` 一致。改变初始化密码不会自动修改已有数据库账户密码。

`SECRETS_DIR` 只包含 `server-private.pem`、`server-public.pem`、`verification-keys/`、真实 `tls.crt` 与 `tls.key`；不存数据库连接或密码。密钥、TLS 私钥仅由容器 UID 10001 读取。首次可先用前述 keys-init 命令准备密钥，在该目录创建空的 `verification-keys/` 并提供匹配域名的证书。默认私网 `10.231.83.0/24`，有冲突时同时修改 `ANYAUTH_SUBNET` 和 `ANYAUTH_GATEWAY_IP`。

## 更新、备份与维护

升级前备份 PostgreSQL 与服务端签名密钥。使用现有数据库工具创建 dump，并在隔离实例中验证恢复；只生成备份文件不等于恢复验收。升级时保留原数据库、密钥和 issuer，替换镜像并检查健康状态。镜像回退不回退数据库，不使用 `down -v` 删除生产卷。

设备丢失、重新安装或凭据轮换结果丢失时，在 Web 撤销旧设备并重新绑定；清理手机本机数据不等于服务端撤销。定期执行 `anyauth maintenance`、监控健康状态与 5xx/429、数据库容量和 TLS 证书有效期。审计导出是分页查询工具，不替代全量数据库备份。

仓库中的 CNB 部署模板 `.cnb.yml.disable` 当前未启用；如以后启用，只发布后端镜像。远端需预先配置 `/opt/altasci-aaa/backend.env`，其中至少包含既有数据库的 `DATABASE_URL`，文件权限为 600。前端独立发布到静态托管。流水线配置见 [发布说明](release.md)，本地改造不代表已执行线上部署。

## 首次部署验证

1. 准备 PostgreSQL 数据库和登录账户，初始化服务端签名密钥，设置稳定的 `SERVER_ISSUER`。
2. 为 `anyauth-api.example.com` 配置证书和反代，注入 `PUBLIC_URL`、`ALLOWED_HOSTS`、`WEB_ORIGINS` 后启动后端。空 schema 会自动初始化到 `initial`，重复启动不会重建表或覆盖数据。
3. 确认 `/healthz/ready` 正常，再通过容器 CLI 明确创建管理员主体及 Web 账户。系统不生成默认账户或密码。
4. 独立构建并发布前端到 `anyauth.example.com`，确认 `.env` 中的 API BaseURL 使用后端域名。后端根路径和 `/assets/` 不提供管理页面。
5. 登录平台创建接入应用，在 Android 中导入绑定二维码。SDK、Node 示例的 `ANYAUTH_URL`、绑定文档和可信公钥清单均使用后端 API origin，不使用前端域名。

验证浏览器登录、刷新恢复会话、改密、退出、设备绑定和业务审批。来源不匹配时核对 `WEB_ORIGINS`；浏览器无法携带 Cookie 时检查两个域名的 HTTPS、同站点关系和主机名是否一致，开发环境不要混用 localhost 与 127.0.0.1。

## 许可证与部署源码

部署前阅读 [许可说明](licensing.md)。修改版应通过界面中的源码入口，向网络用户免费提供与运行版本对应的完整源码；构建 Web 控制台时可用 `VITE_SOURCE_URL` 指向该版本的源码归档。发布 APK、Python 包或容器时同时保留适用的许可证、版权与第三方声明。

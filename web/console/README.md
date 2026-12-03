# AnyAuth 独立管理平台

React + TypeScript + MUI，使用 React Query 管理服务数据、React Router 管理导航。前端独立构建和托管，不进入后端 Docker 镜像或 Python wheel，也不需要前端 Docker。组件、图标本地打包，无外部 CDN；品牌资源见 [说明](../../assets/README.md)。

## 配置和构建

```bash
npm --prefix web/console ci --ignore-scripts
cp web/console/.env.example web/console/.env
# 设置 VITE_API_BASE_URL=https://anyauth-api.example.com
npm --prefix web/console run build
```

构建产物为 `web/console/dist/`，将其中全部文件发布到 `https://anyauth.example.com` 的静态站点根目录。后端位于 `https://anyauth-api.example.com`；`VITE_API_BASE_URL` 只填写 origin，不包含 `/web/api`，修改后重新构建。进程环境变量优先于 `.env`。未配置时生产构建使用上述 API 地址。

后端设置 `PUBLIC_URL=https://anyauth-api.example.com`、`ALLOWED_HOSTS='["anyauth-api.example.com"]'`、`WEB_ORIGINS='["https://anyauth.example.com"]'`。前端使用 `credentials: include`，Cookie 只属于 API 主机，保留 Secure、HttpOnly、SameSite=Strict，不设置父域 Domain。前后端须使用同一站点的 HTTPS 子域名。

## 静态托管

使用现有 Nginx、CDN 或静态站点服务，示例为 [frontend.nginx.conf](../../deploy/frontend.nginx.conf)。前端路由须回退到 `index.html`；后端不再提供页面和 `/assets/`。静态服务需要设置安全响应头，CSP 的 `connect-src` 允许指定 API，脚本只允许本站；MUI/Emotion 动态样式需要允许内联样式。使用其他 API 域名时同时更新 CSP。

## 本地开发

在后端启动 API 后执行：

```bash
# .env 中如已设置生产地址，先将其改为以下开发地址
# VITE_API_BASE_URL=http://127.0.0.1:8000
npm --prefix web/console run dev
```

开发地址为 `http://127.0.0.1:5173`，未配置 BaseURL 时默认直连 `http://127.0.0.1:8000`，不通过 Vite 代理。后端的 `WEB_ORIGINS` 应包含实际前端 origin。统一使用 127.0.0.1 或 localhost，不要混用主机名。

`src/api.ts` 统一处理 API BaseURL、CSRF 和会话过期；认证资料不写入 localStorage/sessionStorage。Token 与注册二维码仅暂存在对应弹窗。所有授权、密码验证和角色隔离仍由后端执行；Android 和业务 SDK 的 URL 始终使用后端 API 地址。

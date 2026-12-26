# 接入示例

[node-web-client](node-web-client/README.md) 连接真实 AnyAuth，通过 Android 认证后消费并验证授权，以 SQLite 事务删除笔记。服务端不包含此示例。

[upstream-protector](upstream-protector/README.md) 是单文件 Go 反向代理，支持 Web 应用绑定、手机审批、Cookie 和 Bearer JWT，附 systemd 与 Nginx 配置。

通用说明见 [接入指南](../docs/integration.md)，协议见 [HTTP/JWS](../docs/protocol.md)。

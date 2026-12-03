import { createApp } from "./app.js";
import { ConfigurationError, loadConfig, resolveConfig } from "./config.js";

try {
  const config = await resolveConfig(loadConfig());
  const { app, store } = await createApp(config);
  const server = app.listen(config.port, config.host, () => {
    console.log(`AnyAuth Node Web 客户端已启动：${config.publicOrigin}`);
  });
  server.on("error", (error) => {
    console.error(`启动失败：${error.code || "LISTEN_FAILED"}`);
    store.close();
    process.exitCode = 1;
  });
  let closing = false;
  function close() {
    if (closing) return;
    closing = true;
    server.close(() => {
      store.close();
      process.exit(0);
    });
    setTimeout(() => process.exit(1), 15000).unref();
  }
  process.on("SIGTERM", close);
  process.on("SIGINT", close);
} catch (error) {
  console.error(
    error instanceof ConfigurationError
      ? `启动失败：${error.message}`
      : "启动失败：请核对 Node 版本、凭据/公钥文件、目标用户、访问密码、PUBLIC_ORIGIN 与数据目录。",
  );
  process.exitCode = 1;
}
